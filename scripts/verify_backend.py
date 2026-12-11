"""Read-only real-LG /api/v1 and dual-WebSocket integration verification."""
import argparse
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--url', default='http://127.0.0.1:8000')
args = parser.parse_args()
report = {'verified_at': datetime.now(timezone.utc).isoformat(), 'physical_controls_sent': False, 'http': {}}


def request(device, action, params=None):
    return {'type': 'command.execute', 'request_id': str(uuid4()),
            'payload': {'device_id': device, 'action': action, 'params': params or {}}}


async def run():
    async with httpx.AsyncClient(base_url=args.url, timeout=190) as client:
        for _ in range(180):
            try:
                r = await client.get('/health')
                r.raise_for_status()
                break
            except httpx.ConnectError:
                await asyncio.sleep(1)
        paths = ['/state', '/connection', '/devices', '/devices/shoecare/status', '/devices/winecellar/status',
                 '/devices/shoecare/settings', '/devices/winecellar/settings', '/devices/shoecare/firmware',
                 '/devices/winecellar/firmware', '/devices/shoecare/history', '/devices/shoecare/energy',
                 '/devices/winecellar/energy', '/devices/winecellar/door-history', '/devices/winecellar/light-schedules',
                 '/devices/winecellar/wines', '/diagnostics/devices', '/diagnostics/devices/shoecare/snapshot',
                 '/diagnostics/devices/winecellar/snapshot', '/diagnostics/devices/shoecare/model', '/diagnostics/devices/winecellar/model']
        for path in paths:
            r = await client.get('/api/v1' + path)
            report['http'][path] = r.status_code
            print(path, r.status_code, flush=True)
            r.raise_for_status()
        r = await client.get('/shoecare/status')
        assert r.status_code == 401
        report['legacy_auth_retained'] = True
        r = await client.post('/api/v1/commands', json=request('winecellar', 'light.set', {'brightness_percent': 35}))
        assert r.status_code == 422
        report['invalid_control_rejected'] = True

        ws_url = args.url.replace('http://', 'ws://').replace('https://', 'wss://') + '/api/v1/ws'
        async with connect(ws_url) as dashboard, connect(ws_url) as control:
            first, second = await asyncio.gather(dashboard.recv(), control.recv())
            assert json.loads(first)['type'] == json.loads(second)['type'] == 'state.snapshot'
            command = request(None, 'state.refresh')
            await control.send(json.dumps(command))

            async def observe(ws):
                while True:
                    event = json.loads(await asyncio.wait_for(ws.recv(), timeout=190))
                    if event['type'] == 'heartbeat':
                        await ws.send(json.dumps({'type': 'heartbeat.ack'}))
                    if event['type'] == 'command.result' and event['request_id'] == command['request_id'] and event['payload']['status'] not in ('queued', 'executing'):
                        return event
            left, right = await asyncio.gather(observe(dashboard), observe(control))
            assert left['event_id'] == right['event_id'] and left['payload']['status'] == 'confirmed'
            report['dual_screen_broadcast'] = True
            await control.send(json.dumps(command))
            duplicate = await observe(control)
            assert duplicate['payload']['finished_at'] == left['payload']['finished_at']
            report['duplicate_result_reused'] = True
        async with connect(ws_url) as reconnected:
            snapshot = json.loads(await reconnected.recv())
            assert snapshot['type'] == 'state.snapshot'
            report['reconnect_snapshot'] = True
            report['devices'] = [{k: d.get(k) for k in ('id', 'model', 'online', 'stale', 'observed_at', 'source_updated_at')}
                                 for d in snapshot['payload']['devices']]
        for device in ('shoecare', 'winecellar'):
            cmd = request(device, 'model.refresh')
            r = await client.post('/api/v1/commands', json=cmd)
            r.raise_for_status()
            deadline = time.monotonic() + 190
            while time.monotonic() < deadline:
                r = await client.get('/api/v1/commands/' + cmd['request_id'])
                result = r.json()['data']
                if result['status'] not in ('queued', 'executing'):
                    report[device + '_model_check'] = {'status': result['status'], 'error': result['error']}
                    assert result['status'] == 'confirmed', result
                    break
                await asyncio.sleep(.5)
            else:
                raise RuntimeError('model check timed out')
        schema = (await client.get('/openapi.json')).json()
        report['api_version'] = schema['info']['version']
        report['v1_http_paths'] = len([p for p in schema['paths'] if p.startswith('/api/v1')])
    (ROOT / 'reports/backend-live.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False), flush=True)


asyncio.run(run())
