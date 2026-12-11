import asyncio
import copy
import json
import time
from concurrent.futures import Future
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.journal import Journal
from backend.runtime import Backend
from backend.schema import DomainError, parse_command
from backend.state import normalize, redact
from backend.server import ServiceError, Settings, create_app
from backend.devices.winecellar import MODEL


class FakeWorker:
    def __init__(self, settings):
        self.calls = []
        self.settings = settings
        self.shoe = json.loads((Path(__file__).parents[1] / 'tests/fixtures/shoecare-baseline.json').read_text())['shoeStyler']
        self.shoe.update(currentState='INITIAL', courseTop='DRY_TIME', courseBottom='NONE', door='OPEN')
        self.wine = dict(room1Temp=1, tempUnit='CELSIUS', room1Status='GOOD', atLeastOneDoorOpen='CLOSE',
            lightStatusV2=0, lightSchedule='OFF', displayLock='UNLOCK', buzzerSoundOnOff='ON', doorAlarmSound='DEFAULT', doorOpenAlarmTime=120)
        self.schedule = {'mode': 'OFF', 'brightness': '30', 'item': []}
        self.wines = []
        self.reject = 'N'
        self.index = 0
        self.uncertain = False
        self.reject_key = None

    def snapshot(self):
        return {'state': 'READY', 'headless': True, 'pending': 0, 'last_error': None, 'checked_at': None,
                'device_id': 'private-id'}

    def submit(self, cmd, *args):
        self.calls.append((cmd, copy.deepcopy(args)))
        f = Future()
        try:
            f.set_result(copy.deepcopy(self.invoke(cmd, args)))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def invoke(self, cmd, args):
        if cmd in ('connect', 'reconnect'):
            return {'connected': True}
        if cmd == 'status_raw':
            return {'resultCode': '0000', 'result': {'modelName': 'SHS221KRB00', 'ssid': 'secret-ssid', 'userNo': 'private-user',
                'snapshot': {'online': True, 'timestamp': time.time() * 1000, 'shoeStyler': self.shoe}}}
        if cmd == 'discover':
            return {'devices': [{'deviceId': 'private-id', 'modelName': 'SHS221KRB00', 'alias': '슈케어', 'deviceType': 205}],
                    'modelJsonUrl': 'https://private.example/?hdnts=secret'}
        if cmd == 'refresh_model':
            return {'updated': True}
        if cmd == 'history':
            return {'resultCode': '0000', 'result': {'item': []}}
        if cmd == 'set_power':
            self.shoe['currentState'] = 'INITIAL' if args[0] else 'POWEROFF'
        elif cmd == 'set_course_list':
            self.shoe['panelCrsList'] = [{'courseType': 'course', 'courseValue': v} for v in args[0]]
        elif cmd == 'control_raw':
            key, value = args
            if key == self.reject_key:
                raise ServiceError('DEVICE_COMMAND_REJECTED', 'rejected', 502)
            if key == 'command':
                self.shoe['currentState'] = {'START': 'RUNNING', 'PAUSE': 'PAUSE', 'RESUME': 'RUNNING'}[value]
                if value == 'START':
                    for suffix in ('Top', 'Bottom'):
                        self.shoe['flagStop' + suffix] = 'OFF'
                        self.shoe['process' + suffix] = 'DRY' if self.shoe['course' + suffix] != 'NONE' else 'NONE'
            elif key.startswith('flagStop'):
                suffix = 'Top' if key.endswith('Top') else 'Bottom'
                self.shoe[key] = value
                self.shoe['process' + suffix] = 'END'
                if all(self.shoe['course' + k] == 'NONE' or self.shoe['process' + k] == 'END' for k in ('Top', 'Bottom')):
                    self.shoe.update(currentState='INITIAL', reservation='OFF', reserveTime=0)
            else:
                self.shoe[key] = value
                if key == 'reserveTime':
                    self.shoe['reservation'] = 'ON' if int(value) else 'OFF'
                    self.shoe[key] = int(value) + (30 if int(value) else 0)
        elif cmd == 'wine_read':
            action, *params = args
            if action == 'status_raw':
                return {'resultCode': '0000', 'result': {'modelName': '2REW2KRNV3__2', 'snapshot': {'online': True, 'timestamp': time.time()*1000, 'wnState': self.wine}}}
            if action == 'model':
                return MODEL
            data = {'light_schedule': self.schedule, 'wines': {'item': self.wines},
                    'notifications': [{'deviceId': 'wine-device', 'rejectList': [{'groupCode': '10501', 'rejectYn': self.reject}]}]}.get(action, {'item': []})
            return {'resultCode': '0000', 'result': data}
        elif cmd == 'wine_write':
            action, *params = args
            data = params[0]
            if action == 'temperature':
                self.wine['room1Temp'] = 19 - data
            elif action == 'control':
                if 'lightStatusV2' in data:
                    value = data['lightStatusV2']
                    self.schedule['mode'] = 'ALWAYS_ON' if value else 'OFF'
                    if value:
                        self.schedule['brightness'] = str(value)
                    self.wine.update(lightStatusV2=value, lightSchedule=self.schedule['mode'])
                else:
                    self.wine.update(data)
            elif action == 'set_notifications':
                self.reject = 'N' if data else 'Y'
            elif action == 'set_light_schedule':
                self.schedule.update(mode=data['mode'], brightness=data['brightness'])
                for value in data.get('item', []):
                    existing = next((v for v in self.schedule['item'] if v['scheduleId'] == value.get('scheduleId')), None)
                    if existing:
                        existing.update(value)
                    else:
                        self.index += 1
                        self.schedule['item'].append(dict(value, scheduleId=str(self.index)))
                self.wine.update(lightSchedule=data['mode'], lightStatusV2=int(data['brightness']) if data['mode'] == 'ALWAYS_ON' else 0)
            elif action == 'delete_light_schedule':
                ids = {v['scheduleId'] for v in data}
                self.schedule['item'] = [v for v in self.schedule['item'] if v['scheduleId'] not in ids]
                self.schedule['mode'] = 'CUSTOM'
                self.wine.update(lightSchedule='CUSTOM', lightStatusV2=0)
            elif action == 'save_wines':
                item = next((v for v in self.wines if v['wineId'] == data.get('wineId')), None)
                if item:
                    item.update(data)
                else:
                    self.index += 1
                    self.wines.append(dict(data, wineId=str(self.index)))
            elif action == 'delete_wines':
                ids = {v['wineId'] for v in data['item']}
                self.wines = [v for v in self.wines if v['wineId'] not in ids]
        if self.uncertain and cmd in ('control_raw', 'set_power', 'set_course_list', 'wine_write'):
            self.uncertain = False
            raise ServiceError('COMMAND_UNCERTAIN', 'response lost', 502)
        return {'status': 200, 'body': {'resultCode': '0000'}}

    async def close(self):
        pass


@pytest.fixture
def setup_backend(tmp_path):
    workers = []

    def factory(settings):
        worker = FakeWorker(settings)
        workers.append(worker)
        return worker

    class InitializedBackend(Backend):
        async def start(self):
            await super().start()
            for device in self.devices:
                await self.refresh_device(device)

    app = create_app(Settings(device_id='shoe-device', winecellar_device_id='wine-device', api_key='secret'), factory,
        backend_factory=lambda w, s: InitializedBackend(w, s, tmp_path / 'journal.db', poll_interval=0, confirm_timeout=.05, confirm_interval=.005))
    with TestClient(app) as client:
        yield client, workers[0], app


def message(device, action, params=None, request_id=None):
    return {'type': 'command.execute', 'request_id': request_id or str(uuid4()),
            'payload': {'device_id': device, 'action': action, 'params': params or {}}}


def execute(client, device, action, params=None, request_id=None):
    data = message(device, action, params, request_id)
    response = client.post('/api/v1/commands', json=data)
    assert response.status_code == 202, response.text
    for _ in range(200):
        result = client.get('/api/v1/commands/' + data['request_id']).json()['data']
        if result['status'] not in ('queued', 'executing'):
            return result
        time.sleep(.005)
    raise AssertionError('command did not finish')


def confirmed(client, device, action, params=None):
    result = execute(client, device, action, params)
    assert result['status'] == 'confirmed', result
    return result


@pytest.mark.parametrize('path', ['/state', '/connection', '/devices', '/devices/shoecare/status', '/devices/winecellar/settings',
    '/devices/shoecare/firmware', '/devices/winecellar/firmware', '/devices/shoecare/history', '/devices/shoecare/energy',
    '/devices/winecellar/energy', '/devices/winecellar/door-history', '/devices/winecellar/light-schedules',
    '/devices/winecellar/wines', '/diagnostics/devices', '/diagnostics/devices/shoecare/snapshot',
    '/diagnostics/devices/shoecare/model', '/diagnostics/devices/winecellar/model'])
def test_read_routes_no_frontend_auth(setup_backend, path):
    client, worker, _ = setup_backend
    response = client.get('/api/v1' + path)
    assert response.status_code == 200, response.text
    assert 'meta' in response.json()
    assert 'secret-ssid' not in response.text and 'private-user' not in response.text and 'hdnts=' not in response.text
    assert client.get('/shoecare/status').status_code == 401


def test_shoe_actions_and_stop_order(setup_backend):
    client, w, _ = setup_backend
    confirmed(client, 'shoecare', 'power.set', {'on': False})
    result = execute(client, 'shoecare', 'operation.start')
    assert result['status'] == 'failed' and result['error']['code'] == 'POWER_REQUIRED'
    confirmed(client, 'shoecare', 'power.set', {'on': True})
    confirmed(client, 'shoecare', 'dual_care.set', {'enabled': True})
    confirmed(client, 'shoecare', 'course.set', {'compartment': 'upper', 'course': 'timed_dry', 'dry_minutes': 40})
    confirmed(client, 'shoecare', 'course.set', {'compartment': 'lower', 'course': 'speed'})
    confirmed(client, 'shoecare', 'keeping.set', {'enabled': True})
    result = confirmed(client, 'shoecare', 'reservation.set', {'minutes': 120})
    assert result['applied']['reservation.reported_minutes'] == 150
    confirmed(client, 'shoecare', 'reservation.cancel')
    confirmed(client, 'shoecare', 'operation.start')
    result = execute(client, 'shoecare', 'reservation.cancel')
    assert result['error']['code'] == 'STOP_REQUIRED'
    confirmed(client, 'shoecare', 'operation.pause')
    confirmed(client, 'shoecare', 'operation.resume')
    result = confirmed(client, 'shoecare', 'operation.stop', {'compartment': 'all'})
    assert [v['step'] for v in result['steps']] == ['pause_before_stop', 'stop_upper', 'stop_lower']
    assert w.shoe['door'] == 'OPEN'  # door reporting is not an execution gate
    confirmed(client, 'shoecare', 'settings.update', {'patch': {'sound_level': 'low', 'end_melody': 1, 'initial_screen': 3, 'auto_order_courses': True}})
    result = confirmed(client, 'shoecare', 'panel_courses.set', {'courses': ['timed_dry', 'standard']})
    assert result['effects'] == ['auto_order_courses=false']
    assert w.shoe['autoOrderCourse'] == 'OFF'


def test_wine_actions_and_existing_metadata_preserved(setup_backend):
    client, w, _ = setup_backend
    confirmed(client, 'winecellar', 'temperature.set', {'celsius': 12})
    confirmed(client, 'winecellar', 'light.set', {'brightness_percent': 40})
    confirmed(client, 'winecellar', 'settings.update', {'patch': {'touch_sound_enabled': False,
        'door_alarm_sound': 'melody_2', 'door_alarm_delay_seconds': 180, 'notifications_enabled': False}})
    confirmed(client, 'winecellar', 'light_mode.set', {'mode': 'off'})
    result = confirmed(client, 'winecellar', 'light_schedule.save', {'start_time': '09:00', 'end_time': '18:00', 'brightness_percent': 30})
    schedule_id = result['applied']['light_schedules']['items'][0]['id']
    confirmed(client, 'winecellar', 'light_schedule.save', {'id': schedule_id, 'start_time': '10:00', 'end_time': '19:00', 'brightness_percent': 40})
    confirmed(client, 'winecellar', 'light_schedule.delete', {'schedule_id': schedule_id})
    result = confirmed(client, 'winecellar', 'wine.save', {'name': 'Test', 'kind': 'red', 'position': 'all', 'saved_date': '2026-10-30', 'count': 1})
    wine_id = result['applied']['wine']['id']
    w.wines[0]['unknownMetadata'] = 'preserve'
    confirmed(client, 'winecellar', 'wine.save', {'id': wine_id, 'count': 2, 'rating': 4, 'notes': 'updated'})
    assert w.wines[0]['unknownMetadata'] == 'preserve' and w.wines[0]['wineName'] == 'Test'
    confirmed(client, 'winecellar', 'wine.delete', {'wine_id': wine_id})
    assert not w.wines


def test_shared_and_model_actions(setup_backend):
    client, _, _ = setup_backend
    for action in ['state.refresh', 'devices.discover', 'connection.reconnect']:
        confirmed(client, None, action)
    confirmed(client, 'shoecare', 'model.refresh')
    confirmed(client, 'winecellar', 'model.refresh')


def test_idempotency_conflict_and_uncertain_no_replay(setup_backend):
    client, w, _ = setup_backend
    w.uncertain = True
    request_id = str(uuid4())
    result = execute(client, 'winecellar', 'temperature.set', {'celsius': 12}, request_id)
    assert result['status'] == 'uncertain'
    before = len([c for c in w.calls if c[0] == 'wine_write'])
    again = execute(client, 'winecellar', 'temperature.set', {'celsius': 12}, request_id)
    assert again['status'] == 'uncertain'
    assert len([c for c in w.calls if c[0] == 'wine_write']) == before
    response = client.post('/api/v1/commands', json=message('winecellar', 'temperature.set', {'celsius': 13}, request_id))
    assert response.status_code == 409 and response.json()['error']['code'] == 'REQUEST_ID_CONFLICT'


def test_partial_apply_and_unobserved_success(setup_backend):
    client, w, _ = setup_backend
    w.reject_key = 'endMelody'
    result = execute(client, 'shoecare', 'settings.update', {'patch': {'sound_level': 'low', 'end_melody': 1}})
    assert result['status'] == 'failed' and result['error']['code'] == 'PARTIAL_APPLY'
    assert result['applied']['settings.sound_level'] == 'low'
    assert len(result['steps']) == 1
    original = w.invoke
    def ignore_write(cmd, args):
        if cmd == 'wine_write':
            return {'status': 200, 'body': {'resultCode': '0000'}}
        return original(cmd, args)
    w.invoke = ignore_write
    result = execute(client, 'winecellar', 'temperature.set', {'celsius': 10})
    assert result['status'] == 'uncertain' and result['error']['code'] == 'COMMAND_UNCERTAIN'


@pytest.mark.parametrize('device,action,params', [
    ('winecellar', 'temperature.set', {'celsius': True}), ('winecellar', 'temperature.set', {'celsius': '12'}),
    ('winecellar', 'light.set', {'brightness_percent': 35}), ('shoecare', 'power.set', {'on': 1}),
    ('shoecare', 'settings.update', {'patch': {'end_melody': True}}), ('shoecare', 'settings.update', {'patch': {}}),
    ('shoecare', 'settings.update', {'patch': {'auto_order_courses': None}}),
    ('shoecare', 'panel_courses.set', {'courses': ['standard', 'standard']}),
    ('shoecare', 'course.set', {'compartment': 'upper', 'course': 'standard', 'dry_minutes': 30}),
    ('shoecare', 'reservation.set', {'minutes': 60}), ('winecellar', 'power.set', {'on': True}),
    ('shoecare', 'autoKeepMode', {'enabled': True}), ('shoecare', 'course.set', {'compartment': 'upper', 'course': 'TUBCLEAN'}),
    ('winecellar', 'wine.save', {'name': 'incomplete'}), ('winecellar', 'wine.save', {'id': '1'}),
    ('winecellar', 'light_schedule.save', {'start_time': '09:00', 'end_time': '09:00', 'brightness_percent': 30})])
def test_invalid_commands_never_dispatch(setup_backend, device, action, params):
    client, w, _ = setup_backend
    before = list(w.calls)
    response = client.post('/api/v1/commands', json=message(device, action, params))
    assert response.status_code == 422
    assert before == w.calls


def test_websocket_two_screens_broadcast_and_reconnect(setup_backend):
    client, w, _ = setup_backend
    with client.websocket_connect('/api/v1/ws') as dashboard, client.websocket_connect('/api/v1/ws') as control:
        assert dashboard.receive_json()['type'] == 'state.snapshot'
        assert control.receive_json()['type'] == 'state.snapshot'
        command = message('winecellar', 'temperature.set', {'celsius': 12})
        control.send_json(command)
        for socket in (dashboard, control):
            received = []
            for _ in range(30):
                event = socket.receive_json()
                received.append(event)
                if event['type'] == 'command.result' and event['payload']['status'] == 'confirmed':
                    assert event['request_id'] == command['request_id']
                    break
            else:
                pytest.fail('no terminal result')
            assert any(v['type'] == 'device.state' and v['payload']['id'] == 'winecellar' and v['payload']['state']['target_temperature_c'] == 12 for v in received)
        writes = len([v for v in w.calls if v[0] == 'wine_write'])
        control.send_json(command)
        event = control.receive_json()
        assert event['type'] == 'command.result' and event['payload']['status'] == 'confirmed'
        assert len([v for v in w.calls if v[0] == 'wine_write']) == writes
    with client.websocket_connect('/api/v1/ws') as socket:
        snapshot = socket.receive_json()['payload']
        assert next(v for v in snapshot['devices'] if v['id'] == 'winecellar')['state']['target_temperature_c'] == 12
        socket.send_text('not json')
        assert socket.receive_json()['type'] == 'error'
        socket.send_json(message('shoecare', 'power.set', {'on': 'yes'}))
        assert socket.receive_json()['payload']['error']['code'] == 'INVALID_ARGUMENT'


def test_journal_survives_restart_without_replay(tmp_path):
    path = tmp_path / 'journal.db'
    journal = Journal(path)
    command = parse_command(message('winecellar', 'temperature.set', {'celsius': 12}))
    result, created = journal.insert(command)
    assert created
    result['status'] = 'executing'
    journal.put(result)
    journal.close()
    journal = Journal(path)
    assert journal.get(command.request_id)['status'] == 'uncertain'
    result, created = journal.insert(command)
    assert not created and result['status'] == 'uncertain'
    journal.close()
    assert path.stat().st_mode & 0o777 == 0o600


def test_normalization_unknowns_and_redaction():
    raw = {'result': {'snapshot': {'shoeStyler': {'currentState': 'NEW_STATE', 'error': 'NEW_ERROR'}}}}
    d = normalize('shoecare', raw)
    assert d['online'] is None and d['state']['operation'] == 'unknown' and d['state']['power'] == 'unknown'
    assert d['state']['error']['raw_code'] == 'NEW_ERROR'
    assert d['settings']['auto_order_courses'] is None
    assert redact({'authorization': 'Bearer secret', 'nested': {'modelJsonUri': 'private', 'safe': 1}}) == {'nested': {'safe': 1}}


def test_wrong_compartment_stop_does_not_pause_other_compartment(setup_backend):
    client, w, _ = setup_backend
    confirmed(client, 'shoecare', 'operation.start')
    before = len([v for v in w.calls if v[0] == 'control_raw'])
    result = execute(client, 'shoecare', 'operation.stop', {'compartment': 'lower'})
    assert result['status'] == 'failed' and result['error']['code'] == 'INVALID_STATE'
    assert w.shoe['currentState'] == 'RUNNING'
    assert len([v for v in w.calls if v[0] == 'control_raw']) == before


def test_cached_reads_and_invalid_query_dont_fetch_lg(setup_backend):
    client, w, _ = setup_backend
    before = list(w.calls)
    for _ in range(2):
        assert client.get('/api/v1/state').status_code == 200
        assert client.get('/api/v1/devices/shoecare/status').status_code == 200
    for path in ['/devices/shoecare/history?since=2026-10-30T00:00:00',
                 '/devices/shoecare/energy?period=invalid',
                 '/devices/shoecare/energy?start_date=2026-10-30&end_date=2026-10-01']:
        r = client.get('/api/v1' + path)
        assert r.status_code == 422 and r.json()['error']['code'] == 'INVALID_ARGUMENT'
    assert w.calls == before


def test_slow_screen_snapshot_is_bounded_and_revisions_ordered(tmp_path):
    async def scenario():
        settings = Settings(device_id='shoe', api_key='key')
        b = Backend(FakeWorker(settings), settings, tmp_path / 'bounded.db', poll_interval=0)
        queue = b.subscribe()
        for i in range(200):
            b.publish('device.state', {'value': i})
        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
        assert len(events) <= 64
        assert any(v['type'] == 'state.snapshot' for v in events)
        revisions = [v['revision'] for v in events]
        assert revisions == sorted(set(revisions))
        await b.close()
    asyncio.run(scenario())


def test_queue_full_duplicate_queued_and_expiry_never_send(tmp_path):
    async def scenario():
        settings = Settings(device_id='shoe', api_key='key', request_timeout=.01)
        worker = FakeWorker(settings)
        b = Backend(worker, settings, tmp_path / 'queued.db', poll_interval=0)
        first = message('shoecare', 'power.set', {'on': False})
        b.accept(first)
        for _ in range(31):
            b.accept(message('shoecare', 'power.set', {'on': False}))
        duplicate, created = b.accept(first, with_created=True)
        assert not created and duplicate['status'] == 'queued'
        with pytest.raises(DomainError) as error:
            b.accept(message('shoecare', 'power.set', {'on': False}))
        assert error.value.code == 'BUSY'
        await asyncio.sleep(.02)
        await b.start()
        await b.queue.join()
        assert b.journal.get(first['request_id'])['error']['code'] == 'REQUEST_EXPIRED'
        assert not worker.calls
        await b.close()
    asyncio.run(scenario())


def test_read_models_units_and_firmware_missing_version():
    from backend.state import resource_view
    assert resource_view('shoecare', 'energy', {'item': [{'usedDate': '2026-10', 'power': '3464'}]})['items'] == [
        {'date': '2026-10', 'consumption': 3464, 'unit': 'Wh'}]
    assert resource_view('winecellar', 'door_history', {'item': [{'usedDate': '2026-10', 'doorType': 'UPPER_DOOR',
        'openCount': '6', 'openTime': '14'}, {'doorType': 'LOWER_DOOR', 'openCount': '0'}]})['items'][0]['open_seconds'] == 14
    assert resource_view('shoecare', 'firmware', {'update': '0', 'fwInfoList': [{'partNumber': 'part', 'checksum': '0000'}]})['parts'][0]['version'] is None


def test_resource_cache_shared_between_screens_and_invalidated_by_command(setup_backend):
    client, w, _ = setup_backend
    client.get('/api/v1/devices/winecellar/wines').raise_for_status()
    before = len(w.calls)
    client.get('/api/v1/devices/winecellar/wines').raise_for_status()
    assert len(w.calls) == before
    client.get('/api/v1/devices/shoecare/energy').raise_for_status()
    before = len(w.calls)
    client.get('/api/v1/devices/shoecare/energy').raise_for_status()
    assert len(w.calls) == before
    confirmed(client, 'shoecare', 'operation.start')
    before = len(w.calls)
    client.get('/api/v1/devices/shoecare/energy').raise_for_status()
    assert len(w.calls) == before + 1


def test_optional_frontend_hosting_does_not_hide_api(tmp_path, monkeypatch):
    (tmp_path / 'index.html').write_text('<html>built frontend</html>')
    monkeypatch.setenv('BACKEND_FRONTEND_DIR', str(tmp_path))
    app = create_app(Settings(device_id='shoe-device', api_key='secret'), FakeWorker, enable_v1=False)
    with TestClient(app) as client:
        assert 'built frontend' in client.get('/dashboard').text
        assert 'built frontend' in client.get('/control').text
        assert client.get('/health').json() == {'alive': True}
        assert client.get('/shoecare/status').status_code == 401


def test_second_journal_owner_cannot_reclassify_executing_command(tmp_path):
    path = tmp_path / 'exclusive.db'
    journal = Journal(path)
    command = parse_command(message('winecellar', 'temperature.set', {'celsius': 12}))
    result, _ = journal.insert(command)
    result['status'] = 'executing'
    journal.put(result)
    try:
        with pytest.raises(RuntimeError, match='저널'):
            Journal(path)
        assert journal.get(command.request_id)['status'] == 'executing'
    finally:
        journal.close()
