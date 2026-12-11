"""Probe UI-only WebSocket mirroring; never send command.execute or change visible UI."""
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import websockets

ROOT = Path(__file__).resolve().parents[1]


async def receive(socket, kind, mutation_id=None):
    async def wait():
        while True:
            event = json.loads(await socket.recv())
            if event['type'] == 'heartbeat':
                await socket.send(json.dumps({'type': 'heartbeat.ack'}))
            if event['type'] == kind and (mutation_id is None or event['payload'].get('mutation_id') == mutation_id):
                return event
    return await asyncio.wait_for(wait(), timeout=10)


async def run():
    url = 'ws://127.0.0.1:8000/api/v1/ws'
    client_id, mutation_id = str(uuid4()), str(uuid4())
    prefix = 'control.probe.' + uuid4().hex + '.'
    key = prefix + 'value'
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'physical_controls_sent': False}
    async with websockets.connect(url) as first, websockets.connect(url) as second:
        await receive(first, 'state.snapshot'); await receive(second, 'state.snapshot')
        try:
            await first.send(json.dumps({'type': 'ui.patch', 'client_id': client_id, 'mutation_id': mutation_id, 'changes': {key: mutation_id}}))
            one = await receive(first, 'ui.state', mutation_id)
            two = await receive(second, 'ui.state', mutation_id)
            assert one['payload']['values'][key] == two['payload']['values'][key] == mutation_id
            report['bidirectional_relay'] = True
            async with websockets.connect(url) as late:
                snapshot = await receive(late, 'state.snapshot')
                assert snapshot['payload']['ui_state']['values'][key] == mutation_id
            report['late_join_restores_ui'] = True
        finally:
            cleanup = str(uuid4())
            await second.send(json.dumps({'type': 'ui.patch', 'client_id': client_id, 'mutation_id': cleanup, 'changes': {}, 'remove_prefixes': [prefix]}))
            # Exact-value keys are removed by a unique per-probe namespace.
            result = await receive(first, 'ui.state', cleanup)
            await receive(second, 'ui.state', cleanup)
            report['probe_cleaned_up'] = key not in result['payload']['values']
    assert report['probe_cleaned_up']
    (ROOT / 'reports/screen-mirroring-live.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    asyncio.run(run())
