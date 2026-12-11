"""Single event-loop coordinator on top of the existing Playwright owner worker."""
import asyncio
import copy
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .journal import Journal
from .ui_state import DEFAULT_UI, apply_patch
from .schema import DomainError, capabilities, parse_command
from .state import normalize, now, redact, resource_view, schedules, wines

log = logging.getLogger('backend')


def upstream_error(exc):
    if isinstance(exc, DomainError):
        return exc
    code = getattr(exc, 'code', '')
    mapped = {'LOGIN_REQUIRED': 'LOGIN_REQUIRED', 'BUSY': 'BUSY', 'COMMAND_UNCERTAIN': 'COMMAND_UNCERTAIN',
              'RESULT_PENDING': 'COMMAND_UNCERTAIN', 'LG_COMMAND_REJECTED': 'LG_REJECTED',
              'DEVICE_COMMAND_REJECTED': 'LG_REJECTED', 'INVALID_WINE_VALUE': 'INVALID_ARGUMENT',
              'WINECELLAR_NOT_CONFIGURED': 'INVALID_STATE', 'REQUEST_EXPIRED': 'REQUEST_EXPIRED', 'MODEL_CHANGED': 'MODEL_CHANGED'}
    public = mapped.get(code, 'UPSTREAM_UNAVAILABLE')
    status = 409 if public == 'MODEL_CHANGED' else (429 if public == 'BUSY' else (422 if public == 'INVALID_ARGUMENT' else (503 if public in ('LOGIN_REQUIRED', 'UPSTREAM_UNAVAILABLE') else 502)))
    # Never return arbitrary Playwright errors, URLs or authentication headers.
    return DomainError(public, {'LOGIN_REQUIRED': 'LG 로그인을 복구해야 합니다.', 'LG_REJECTED': 'LG 기기가 명령을 거부했습니다.',
        'COMMAND_UNCERTAIN': '명령 결과가 불명확합니다. 상태 확인 전 다시 보내지 마세요.'}.get(public, 'LG 요청을 완료하지 못했습니다.'), status)


class Backend:
    def __init__(self, worker, settings, journal_path=None, poll_interval=5, confirm_timeout=25, confirm_interval=1):
        self.worker, self.settings = worker, settings
        self.server_id = str(uuid4())
        self.revision = 0
        self.journal = Journal(journal_path or os.environ.get('BACKEND_DB_PATH') or Path(__file__).resolve().parents[1] / 'data/backend.sqlite3')
        self.ui_values = self.journal.ui_state() or copy.deepcopy(DEFAULT_UI)
        self.ui_revision = 0
        self.io_lock = asyncio.Lock()
        self.queue = asyncio.Queue(maxsize=32)
        self.poll_interval, self.confirm_timeout, self.confirm_interval = poll_interval, confirm_timeout, confirm_interval
        self.devices = {}
        self.raw = {}
        self.resources = {}
        self.resource_versions = {}
        self.resource_times = {}
        self.query_cache = {}
        self.subscribers = set()
        self.tasks = []
        self.closing = False
        self.configured = ['shoecare'] + (['winecellar'] if settings.winecellar_device_id else [])
        self.connection_last = None
        for device in self.configured:
            self.devices[device] = {'id': device, 'name': '슈케어' if device == 'shoecare' else '와인셀러',
                'model': None, 'online': None, 'observed_at': None, 'source_updated_at': None,
                'stale': True, 'last_error': None, 'revision': 0, 'state': {}, 'settings': {}}

    async def start(self):
        self.tasks = [asyncio.create_task(self.command_loop(), name='backend-commands')]
        if self.poll_interval:
            self.tasks.append(asyncio.create_task(self.poll_loop(), name='backend-poll'))

    async def close(self):
        self.closing = True
        if len(self.tasks) > 1:
            self.tasks[1].cancel()
            await asyncio.gather(self.tasks[1], return_exceptions=True)
        # Cancel queued operations; an executing physical command is allowed to finish.
        while not self.queue.empty():
            command = self.queue.get_nowait()
            result = self.journal.get(command.request_id)
            result.update(status='failed', error=DomainError('SHUTTING_DOWN', '서버가 종료 중입니다.', 503).public())
            self.journal.put(result)
            self.queue.task_done()
        if self.tasks:
            await self.queue.put(None)
            await self.tasks[0]
        for subscriber in self.subscribers:
            if not subscriber.full():
                subscriber.put_nowait(None)
        self.journal.close()

    async def call(self, command, *args, timeout=None):
        try:
            future = self.worker.submit(command, *args)
            wrapped = asyncio.wrap_future(future)
            wrapped.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
            try:
                return await asyncio.wait_for(asyncio.shield(wrapped), timeout or self.settings.request_timeout)
            except asyncio.TimeoutError:
                cancelled = future.cancel()
                raise DomainError('REQUEST_EXPIRED' if cancelled else 'COMMAND_UNCERTAIN',
                    'LG 요청 시간이 초과됐습니다. 상태를 확인하세요.', 504) from None
            except asyncio.CancelledError:
                future.cancel()  # only cancels work not yet dispatched to the owner thread
                raise
        except Exception as exc:
            raise upstream_error(exc) from None

    def event(self, kind, payload, request_id=None):
        self.revision += 1
        return {'type': kind, 'server_id': self.server_id, 'event_id': str(uuid4()), 'revision': self.revision,
                'sent_at': now(), 'request_id': request_id, 'payload': copy.deepcopy(payload)}

    def publish(self, kind, payload, request_id=None):
        event = self.event(kind, payload, request_id)
        for queue in list(self.subscribers):
            if queue.full():
                # A slow screen receives a fresh snapshot instead of unbounded queued state.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(self.event('state.snapshot', self.snapshot()))
                continue
            if not queue.full():
                queue.put_nowait(event)
        return event

    def subscribe(self):
        queue = asyncio.Queue(maxsize=64)
        self.subscribers.add(queue)
        queue.put_nowait(self.event('state.snapshot', self.snapshot()))
        return queue

    def connection(self):
        state = self.worker.snapshot()
        return {k: state.get(k) for k in ('state', 'headless', 'last_error', 'checked_at', 'pending')}

    def notify_connection(self):
        state = self.connection()
        if state != self.connection_last:
            self.connection_last = state
            self.publish('connection.state', state)

    def get_device(self, device):
        if device not in self.devices:
            raise DomainError('NOT_FOUND', '설정되지 않은 기기입니다.', 404)
        result = copy.deepcopy(self.devices[device])
        observed = result.get('observed_at')
        if not observed or time.time() - datetime.fromisoformat(observed).timestamp() > 30:
            result['stale'] = True
        result['pending_commands'] = [v['request_id'] for v in self.journal.pending() if v['device_id'] == device]
        return result

    def snapshot(self):
        recent = self.journal.recent()
        known = {value['request_id'] for value in recent}
        for key, request_id in self.ui_values.items():
            if key.endswith(('requestId', 'deleteId')) and isinstance(request_id, str) and request_id not in known:
                value = self.journal.get(request_id) or {'request_id': request_id, 'device_id': None, 'status': 'uncertain',
                    'error': {'code': 'COMMAND_UNCERTAIN', 'message': '이전 요청 결과를 확인해야 합니다.'}}
                recent.append(value)
                known.add(request_id)
        return {'connection': self.connection(), 'devices': [self.get_device(k) for k in self.devices],
                'pending_commands': self.journal.pending(), 'recent_commands': recent,
                'resource_versions': copy.deepcopy(self.resource_versions), 'ui_state': self.ui_snapshot()}

    def ui_snapshot(self):
        return {'values': copy.deepcopy(self.ui_values), 'ui_revision': self.ui_revision}

    def update_ui(self, message):
        values = apply_patch(self.ui_values, message)
        self.journal.put_ui_state(values)
        self.ui_values = values
        self.ui_revision += 1
        self.publish('ui.state', {**self.ui_snapshot(), 'client_id': message['client_id'], 'mutation_id': message['mutation_id']})

    def device_list(self):
        return [{**{k: self.devices[d][k] for k in ('id', 'name', 'model')}, 'capabilities': capabilities(d)} for d in self.devices]

    def envelope(self, data):
        return {'data': copy.deepcopy(data), 'meta': {'server_id': self.server_id, 'revision': self.revision}}

    def changed(self, device, resource):
        self.resource_times.pop((device, resource), None)
        for query in list(self.query_cache):
            if query[:2] == (device, resource):
                self.query_cache.pop(query)
        key = f'{device or "shared"}:{resource}'
        self.resource_versions[key] = self.resource_versions.get(key, 0) + 1
        self.publish('resource.changed', {'device_id': device, 'resource': resource, 'version': self.resource_versions[key]})

    async def refresh_device(self, device):
        if device not in self.devices:
            raise DomainError('NOT_FOUND', '설정되지 않은 기기입니다.', 404)
        try:
            raw = await self.call('status_raw') if device == 'shoecare' else await self.call('wine_read', 'status_raw')
            expected_model = 'SHS221KRB00' if device == 'shoecare' else '2REW2KRNV3__2'
            if raw.get('result', {}).get('modelName') != expected_model:
                raise DomainError('MODEL_CHANGED', '설정된 기기가 검증된 모델과 다릅니다.', 409)
            notification = None
            if device == 'winecellar':
                key = ('winecellar', 'notifications')
                if time.monotonic() - self.resource_times.get(key, -1000) > 30:
                    await self.fetch('winecellar', 'notifications')
                rows = self.resources.get(key, [])
                target = next((r for r in rows if r.get('deviceId') == self.settings.winecellar_device_id), {})
                group = next((r for r in target.get('rejectList', []) if r.get('groupCode') == '10501'), {})
                notification = {'N': True, 'Y': False}.get(group.get('rejectYn'))
            previous_operation = self.devices[device]['state'].get('operation')
            normalized = normalize(device, raw, notification)
            self.raw[device] = raw
            self.devices[device] = normalized
            self.devices[device]['revision'] = self.revision + 1
            event = self.publish('device.state', self.get_device(device))
            self.devices[device]['revision'] = event['revision']
            # Event must carry its own state revision as well.
            event['payload']['revision'] = event['revision']
            if device == 'shoecare' and previous_operation is not None and previous_operation != normalized['state'].get('operation'):
                self.changed(device, 'history')
                self.changed(device, 'energy')
            self.notify_connection()
            return self.get_device(device)
        except Exception as exc:
            error = upstream_error(exc)
            self.devices[device].update(stale=True, last_error=error.public())
            self.devices[device]['revision'] = self.revision + 1
            event = self.publish('device.state', self.get_device(device))
            self.devices[device]['revision'] = event['revision']
            event['payload']['revision'] = event['revision']
            self.notify_connection()
            raise error from None

    async def fetch(self, device, resource, params=None):
        if device is not None and device not in self.devices:
            raise DomainError('NOT_FOUND', '설정되지 않은 기기입니다.', 404)
        if resource == 'devices':
            raw = await self.call('discover')
            data = [{k: v.get(k) for k in ('deviceType', 'alias', 'modelName')} for v in raw.get('devices', [])]
        elif resource == 'model':
            if device == 'winecellar':
                data = await self.call('wine_read', 'model')
            else:
                path = Path(__file__).resolve().parents[1] / 'resources/models/shoecare.json'
                data = json.loads(path.read_text())
            data = redact(data)
        elif device == 'winecellar':
            method = {'light_schedules': 'light_schedule', 'door_history': 'door_history'}.get(resource, resource)
            raw = await self.call('wine_read', method, *([params] if params is not None else []))
            data = raw.get('result', raw)
        elif resource in ('history', 'energy', 'firmware'):
            kind = {'history': 'used-history', 'energy': 'energy-history', 'firmware': 'firmware'}[resource]
            raw = await self.call('history', kind, params or {})
            data = raw.get('result', raw)
        else:
            raise DomainError('NOT_FOUND', '이 기기에서 제공하지 않는 조회입니다.', 404)
        key = (device, resource)
        if params is not None:
            return data
        if self.resources.get(key) != data:
            self.changed(device, resource)
        self.resources[key] = copy.deepcopy(data)
        self.resource_times[key] = time.monotonic()
        return data

    async def resource(self, device, resource, params=None):
        if device is not None:
            self.get_device(device)
        async with self.io_lock:
            key = (device, resource)
            ttl = 60 if resource in ('firmware', 'model', 'devices') else 5
            if params is None and time.monotonic() - self.resource_times.get(key, -1000) < ttl:
                data = copy.deepcopy(self.resources[key])
            elif params is not None:
                query = (*key, json.dumps(params, sort_keys=True))
                cached = self.query_cache.get(query)
                if cached and time.monotonic() - cached[0] < ttl:
                    data = copy.deepcopy(cached[1])
                else:
                    data = await self.fetch(device, resource, params)
                    self.query_cache[query] = (time.monotonic(), copy.deepcopy(data))
                    if len(self.query_cache) > 64:
                        self.query_cache.pop(next(iter(self.query_cache)))
            else:
                data = await self.fetch(device, resource, params)
        if resource == 'light_schedules':
            return schedules(data)
        if resource == 'wines':
            return wines(data)
        return resource_view(device, resource, data)

    async def poll_loop(self):
        while not self.closing:
            try:
                if self.queue.empty() and not self.io_lock.locked():
                    for device in self.devices:
                        if not self.queue.empty():
                            break
                        async with self.io_lock:
                            try:
                                await self.refresh_device(device)
                            except DomainError:
                                pass
                active = self.devices['shoecare']['state'].get('operation') == 'running'
                await asyncio.sleep(min(2, self.poll_interval) if active else self.poll_interval)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception('backend poll failed')
                await asyncio.sleep(self.poll_interval)

    def accept(self, data, *, with_created=False):
        command = parse_command(data)
        device = command.payload.device_id
        if device is not None:
            self.get_device(device)
        existing = self.journal.get(command.request_id)
        if self.closing:
            raise DomainError('SHUTTING_DOWN', '서버가 종료 중입니다.', 503)
        if not existing and self.queue.full():
            raise DomainError('BUSY', '명령 대기열이 가득 찼습니다.', 429)
        result, created = self.journal.insert(command)
        if created:
            self.queue.put_nowait(command)
            self.publish('command.result', result, command.request_id)
        return (result, created) if with_created else result

    async def command_loop(self):
        from .actions import Context, execute_action
        while True:
            command = await self.queue.get()
            if command is None:
                self.queue.task_done()
                break
            result = self.journal.get(command.request_id)
            ctx = Context(self, command, result)
            try:
                if time.time() - datetime.fromisoformat(result['created_at']).timestamp() > self.settings.request_timeout:
                    raise DomainError('REQUEST_EXPIRED', '대기 중 명령이 만료됐습니다.', 504)
                result.update(status='executing')
                self.journal.put(result)
                self.publish('command.result', result, command.request_id)
                async with self.io_lock:
                    await execute_action(ctx)
                result.update(status='confirmed', applied=ctx.applied, effects=ctx.effects, steps=ctx.steps, error=None)
            except Exception as exc:
                error = upstream_error(exc)
                uncertain = error.code == 'COMMAND_UNCERTAIN' or ctx.awaiting_confirmation
                if not uncertain and ctx.steps:
                    error = DomainError('PARTIAL_APPLY', '일부 단계만 적용됐습니다. 최신 상태를 확인하세요.', 502,
                                        {'cause': error.public()})
                result.update(status='uncertain' if uncertain else 'failed', applied=ctx.applied,
                              effects=ctx.effects, steps=ctx.steps, error=error.public())
            finally:
                result['finished_at'] = now()
                self.journal.put(result)
                self.publish('command.result', result, command.request_id)
                self.notify_connection()
                self.queue.task_done()
