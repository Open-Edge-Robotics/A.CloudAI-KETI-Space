"""Unauthenticated LAN API; legacy LG adapter routes retain their API key."""
import asyncio
import json
import time
import anyio
from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo
from typing import Literal
from pydantic import BaseModel, ConfigDict

from fastapi import Query, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse, StreamingResponse

from .robot import install_robot_routes
from .schema import Command, DomainError
from .state import redact


class ConciergeRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    room: Literal['107'] = '107'
    kind: Literal['water', 'towel', 'help']


def install_routes(app):
    concierge_subscribers = set()

    def notify_concierge():
        for queue in concierge_subscribers:
            if not queue.full():
                queue.put_nowait(True)

    @app.websocket('/api/v1/concierge/ws')
    async def concierge_websocket(ws: WebSocket):
        await ws.accept()
        queue = asyncio.Queue(maxsize=1)
        concierge_subscribers.add(queue)
        queue.put_nowait(True)
        last_received = time.monotonic()

        async def send_updates():
            while True:
                if time.monotonic() - last_received > 45:
                    await ws.close(code=1001, reason='heartbeat timeout')
                    return
                try:
                    await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    await ws.send_json({'type': 'heartbeat'})
                else:
                    await ws.send_json({'type': 'concierge.requests',
                                        'data': ws.app.state.backend.journal.concierge_list()})

        async def receive_acknowledgements():
            nonlocal last_received
            while True:
                message = await ws.receive()
                if message['type'] == 'websocket.disconnect':
                    return
                if message.get('text') != 'ping':
                    await ws.close(code=1008, reason='unsupported message')
                    return
                last_received = time.monotonic()

        sender = asyncio.create_task(send_updates())
        receiver = asyncio.create_task(receive_acknowledgements())
        try:
            await asyncio.wait([sender, receiver], return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            pass
        finally:
            concierge_subscribers.discard(queue)
            sender.cancel()
            receiver.cancel()
            with anyio.CancelScope(shield=True):
                await asyncio.gather(sender, receiver, return_exceptions=True)

    @app.get('/api/v1/concierge/events', tags=['Concierge'])
    async def concierge_events(request: Request):
        queue = asyncio.Queue(maxsize=1)
        concierge_subscribers.add(queue)

        async def events():
            try:
                while True:
                    items = request.app.state.backend.journal.concierge_list()
                    yield 'data: ' + json.dumps(items, ensure_ascii=False) + '\n\n'
                    try:
                        await asyncio.wait_for(queue.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ': keepalive\n\n'
            finally:
                concierge_subscribers.discard(queue)
        return StreamingResponse(events(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})
    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse(status_code=exc.status, content={'error': exc.public()})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        if not request.url.path.startswith('/api/v1/'):
            return await request_validation_exception_handler(request, exc)
        error = DomainError('INVALID_ARGUMENT', '요청 형식이나 허용 값을 확인하세요.', details={
            'fields': [list(e['loc']) for e in exc.errors()]})
        return JSONResponse(status_code=422, content={'error': error.public()})

    def backend(request):
        return request.app.state.backend

    @app.get('/api/v1/concierge/requests', tags=['Concierge'])
    async def concierge_requests(request: Request):
        return {'data': backend(request).journal.concierge_list()}

    @app.post('/api/v1/concierge/requests', tags=['Concierge'])
    async def concierge_create(request: Request, body: ConciergeRequest):
        result = backend(request).journal.concierge_create(str(body.id), body.room, body.kind)
        notify_concierge()
        return {'data': result}

    @app.post('/api/v1/concierge/requests/{request_id}/acknowledge', tags=['Concierge'])
    async def concierge_acknowledge(request: Request, request_id: UUID):
        result = backend(request).journal.concierge_acknowledge(str(request_id))
        notify_concierge()
        return {'data': result}

    @app.get('/api/v1/state', tags=['Backend'])
    async def state(request: Request):
        b = backend(request)
        return b.envelope(b.snapshot())

    @app.get('/api/v1/devices', tags=['Backend'])
    async def devices(request: Request):
        b = backend(request)
        return b.envelope(b.device_list())

    @app.get('/api/v1/connection', tags=['Backend'])
    async def connection(request: Request):
        b = backend(request)
        return b.envelope(b.connection())

    @app.get('/api/v1/devices/{device}/status', tags=['Backend'])
    async def status(request: Request, device: str):
        b = backend(request)
        return b.envelope(b.get_device(device))

    @app.get('/api/v1/devices/{device}/settings', tags=['Backend'])
    async def settings(request: Request, device: str):
        b = backend(request)
        d = b.get_device(device)
        return b.envelope({'settings': d['settings'], 'stale': d['stale'], 'observed_at': d['observed_at']})

    @app.get('/api/v1/devices/{device}/firmware', tags=['Backend'])
    async def firmware(request: Request, device: str):
        b = backend(request)
        return b.envelope(await b.resource(device, 'firmware'))

    @app.get('/api/v1/devices/shoecare/history', tags=['Backend'])
    async def history(request: Request, count: int = Query(default=10, ge=1, le=100), since: datetime | None = None):
        if since is not None and since.utcoffset() is None:
            raise DomainError('INVALID_ARGUMENT', 'since에는 UTC 오프셋이 필요합니다.')
        b = backend(request)
        params = {'count': count}
        if since is not None:
            params['since'] = int(since.timestamp() * 1000)
        return b.envelope(await b.resource('shoecare', 'history', params))

    def dates(start_date, end_date, period):
        if period not in ('hour', 'day', 'month'):
            raise DomainError('INVALID_ARGUMENT', 'period는 hour/day/month 중 하나입니다.')
        today = datetime.now(ZoneInfo('Asia/Seoul')).date()
        start, end = start_date or today.replace(day=1), end_date or today
        if start > end:
            raise DomainError('INVALID_ARGUMENT', '시작일은 종료일보다 늦을 수 없습니다.')
        return {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'period': period}

    @app.get('/api/v1/devices/{device}/energy', tags=['Backend'])
    async def energy(request: Request, device: str, start_date: date | None = None,
                     end_date: date | None = None, period: str = 'month'):
        b = backend(request)
        return b.envelope(await b.resource(device, 'energy', dates(start_date, end_date, period)))

    @app.get('/api/v1/devices/winecellar/door-history', tags=['Backend'])
    async def door_history(request: Request, start_date: date | None = None,
                           end_date: date | None = None, period: str = 'month'):
        b = backend(request)
        return b.envelope(await b.resource('winecellar', 'door_history', dates(start_date, end_date, period)))

    @app.get('/api/v1/devices/winecellar/light-schedules', tags=['Backend'])
    async def light_schedules(request: Request):
        b = backend(request)
        return b.envelope(await b.resource('winecellar', 'light_schedules'))

    @app.get('/api/v1/devices/winecellar/wines', tags=['Backend'])
    async def wines(request: Request):
        b = backend(request)
        return b.envelope(await b.resource('winecellar', 'wines'))

    @app.get('/api/v1/commands/{request_id}', tags=['Backend'])
    async def command(request: Request, request_id: str):
        b = backend(request)
        try:
            request_id = str(UUID(request_id))
        except ValueError:
            raise DomainError('INVALID_ARGUMENT', '요청 ID는 UUID여야 합니다.') from None
        result = b.journal.get(request_id)
        if result is None:
            raise DomainError('NOT_FOUND', '명령 기록이 없습니다.', 404)
        return b.envelope(result)

    @app.post('/api/v1/commands', tags=['Backend'], status_code=202)
    async def submit_command(request: Request, body: Command):
        b = backend(request)
        result = b.accept(body.model_dump())
        return b.envelope(result)

    @app.get('/api/v1/diagnostics/devices', tags=['Backend diagnostics'])
    async def discover(request: Request):
        b = backend(request)
        return b.envelope(await b.resource(None, 'devices'))

    @app.get('/api/v1/diagnostics/devices/{device}/snapshot', tags=['Backend diagnostics'])
    async def snapshot(request: Request, device: str):
        b = backend(request)
        b.get_device(device)
        if device not in b.raw:
            async with b.io_lock:
                await b.refresh_device(device)
        return b.envelope(redact(b.raw[device]['result']['snapshot']))

    @app.get('/api/v1/diagnostics/devices/{device}/model', tags=['Backend diagnostics'])
    async def model(request: Request, device: str):
        b = backend(request)
        return b.envelope(await b.resource(device, 'model'))

    @app.websocket('/api/v1/ws')
    async def websocket(ws: WebSocket):
        await ws.accept()
        b = ws.app.state.backend
        queue = b.subscribe()
        last_received = time.monotonic()

        async def send():
            while True:
                if time.monotonic() - last_received > 45:
                    await ws.close(code=1001, reason='heartbeat timeout')
                    return
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    message = b.event('heartbeat', {'server_time': datetime.now(ZoneInfo('UTC')).isoformat()})
                if message is None:
                    await ws.close(code=1001)
                    return
                await ws.send_json(message)

        async def receive():
            nonlocal last_received
            while True:
                text = await ws.receive_text()
                last_received = time.monotonic()
                data = None
                try:
                    if len(text) > 65536:
                        raise DomainError('INVALID_ARGUMENT', '메시지가 너무 큽니다.')
                    try:
                        data = json.loads(text)
                    except ValueError:
                        raise DomainError('INVALID_ARGUMENT', 'JSON 메시지가 필요합니다.') from None
                    if isinstance(data, dict) and data.get('type') == 'heartbeat.ack':
                        continue
                    if isinstance(data, dict) and data.get('type') == 'ui.patch':
                        b.update_ui(data)
                        continue
                    result, created = b.accept(data, with_created=True)
                    # Sender gets the latest result on duplicates too; never dispatch again.
                    if not created:
                        if queue.full():
                            queue.get_nowait()
                        queue.put_nowait(b.event('command.result', result, result['request_id']))
                except DomainError as exc:
                    request_id = data.get('request_id') if isinstance(locals().get('data'), dict) else None
                    try:
                        request_id = str(UUID(request_id)) if isinstance(request_id, str) else None
                    except ValueError:
                        request_id = None
                    kind = 'command.result' if request_id else 'error'
                    payload = {'request_id': request_id, 'status': 'failed', 'error': exc.public()}
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(b.event(kind, payload, request_id))

        sender = asyncio.create_task(send())
        receiver = asyncio.create_task(receive())
        try:
            await asyncio.wait([sender, receiver], return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            pass
        finally:
            b.subscribers.discard(queue)
            sender.cancel()
            receiver.cancel()
            with anyio.CancelScope(shield=True):
                await asyncio.gather(sender, receiver, return_exceptions=True)

    install_robot_routes(app)
