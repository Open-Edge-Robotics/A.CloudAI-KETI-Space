"""High-level commands: validate preconditions, send once, observe each step."""
import asyncio
import copy
import time

from .schema import COURSES, KINDS, MELODY, MODES, POSITIONS, SOUND, DomainError
from .state import schedules, wines


class Context:
    def __init__(self, backend, command, result):
        self.b = backend
        self.command = command
        self.device = command.payload.device_id
        self.action = command.payload.action
        self.params = command.payload.params
        self.result = result
        self.deadline = time.monotonic() + backend.settings.request_timeout
        self.steps, self.effects, self.applied = [], [], {}
        self.awaiting_confirmation = False

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0:
            raise DomainError('COMMAND_UNCERTAIN' if self.awaiting_confirmation else 'REQUEST_EXPIRED', '명령 처리 시간이 초과됐습니다.', 504)
        return seconds

    async def read(self):
        self.remaining()
        return await self.b.refresh_device(self.device)

    async def write(self, method, *args):
        self.remaining()
        self.awaiting_confirmation = True
        try:
            await self.b.call(method, *args, timeout=self.remaining())
        except DomainError as exc:
            if exc.code in ('LG_REJECTED', 'BUSY', 'INVALID_ARGUMENT', 'LOGIN_REQUIRED', 'REQUEST_EXPIRED', 'INVALID_STATE'):
                self.awaiting_confirmation = False
            raise

    def confirmed(self, name, values):
        self.awaiting_confirmation = False
        self.steps.append({'step': name, 'applied': copy.deepcopy(values)})
        self.applied.update(values)
        self.result.update(steps=self.steps, applied=self.applied, effects=self.effects)
        self.b.journal.put(self.result)

    async def observe(self, name, predicate, values):
        end = min(self.deadline, time.monotonic() + self.b.confirm_timeout)
        while True:
            current = await self.read()
            if predicate(current):
                self.confirmed(name, values)
                return current
            if time.monotonic() >= end:
                raise DomainError('COMMAND_UNCERTAIN', '명령 후 상태 반영을 확인하지 못했습니다.', 502)
            await asyncio.sleep(min(self.b.confirm_interval, max(0, end - time.monotonic())))

    async def observe_resource(self, resource, name, predicate, values):
        end = min(self.deadline, time.monotonic() + self.b.confirm_timeout)
        while True:
            self.remaining()
            data = await self.b.fetch(self.device, resource)
            if predicate(data):
                self.confirmed(name, values(data) if callable(values) else values)
                return data
            if time.monotonic() >= end:
                raise DomainError('COMMAND_UNCERTAIN', '명령 후 데이터 반영을 확인하지 못했습니다.', 502)
            await asyncio.sleep(self.b.confirm_interval)

    async def shoe_set(self, key, value, name, predicate, values):
        await self.write('control_raw', key, value)
        return await self.observe(name, predicate, values)

    def ensure(self, condition, code, message):
        if not condition:
            raise DomainError(code, message, 409)


async def execute_action(c):
    b, p, action = c.b, c.params, c.action
    if c.device is None:
        if action == 'connection.reconnect':
            await b.call('reconnect', timeout=c.remaining())
            for device in b.devices:
                await b.refresh_device(device)
            c.confirmed(action, {'connected': True})
        elif action == 'state.refresh':
            for device in p.get('device_ids') or list(b.devices):
                await b.refresh_device(device)
            c.confirmed(action, {'refreshed': p.get('device_ids') or list(b.devices)})
        elif action == 'devices.discover':
            data = await b.fetch(None, 'devices')
            c.confirmed(action, {'devices': data})
        return
    if action == 'model.refresh':
        if c.device == 'shoecare':
            await b.call('refresh_model', timeout=c.remaining())
        else:
            await b.call('wine_read', 'check_model', timeout=c.remaining())
        await c.read()
        await b.fetch(c.device, 'model')
        c.confirmed(action, {'model_checked': True, 'definition': 'bundled' if c.device == 'winecellar' else 'dashboard_url'})
        return
    current = await c.read()
    if current.get('online') is not True:
        raise DomainError('INVALID_STATE', '기기 온라인 상태를 확인할 수 없습니다.', 409)
    if c.device == 'shoecare':
        await shoe_action(c, current)
    else:
        await wine_action(c, current)


async def shoe_action(c, current):
    b, p, a = c.b, c.params, c.action
    s = current['state']
    if a == 'power.set':
        desired = 'on' if p['on'] else 'off'
        await c.write('set_power', p['on'])
        await c.observe(a, lambda d: d['state']['power'] == desired, {'power': desired})
        return
    c.ensure(s['power'] == 'on', 'POWER_REQUIRED', '먼저 슈케어 전원을 켜세요.')
    c.ensure(s.get('error') is None or a == 'operation.stop', 'DEVICE_ERROR', '슈케어 오류를 확인하세요.')
    if a in ('course.set', 'dual_care.set', 'panel_courses.set'):
        c.ensure(s['operation'] == 'idle', 'INVALID_STATE', '대기 상태에서 설정하세요.')
    if a == 'course.set':
        part = p['compartment']
        c.ensure(part != 'lower' or s['dual_care'] is True, 'DUAL_CARE_REQUIRED', '하단 설정은 듀얼케어를 켠 뒤 사용하세요.')
        key = 'Top' if part == 'upper' else 'Bottom'
        await c.shoe_set('course' + key, COURSES[p['course']], a,
            lambda d: d['state'][part]['course'] == p['course'], {part + '.course': p['course']})
        if p.get('dry_minutes') is not None:
            await c.shoe_set('timeDry' + key, 'TIMEDRY_' + str(p['dry_minutes']), 'dry_time.set',
                lambda d: d['state'][part]['dry_minutes'] == p['dry_minutes'], {part + '.dry_minutes': p['dry_minutes']})
    elif a == 'dual_care.set':
        await c.shoe_set('dualCare', 'ON' if p['enabled'] else 'OFF', a,
            lambda d: d['state']['dual_care'] is p['enabled'], {'dual_care': p['enabled']})
        c.effects.append('상·하단 코스가 기기 기본값으로 바뀔 수 있습니다.')
    elif a in ('operation.start', 'operation.pause', 'operation.resume'):
        required = {'operation.start': 'idle', 'operation.pause': 'running', 'operation.resume': 'paused'}[a]
        c.ensure(s['operation'] == required, 'INVALID_STATE', '현재 운전 상태에서 실행할 수 없습니다.')
        if a == 'operation.start':
            c.ensure(any(s[k]['course'] not in (None, 'none') for k in ('upper', 'lower')), 'INVALID_STATE', '코스를 선택하세요.')
        cmd = {'operation.start': 'START', 'operation.pause': 'PAUSE', 'operation.resume': 'RESUME'}[a]
        expected = 'paused' if cmd == 'PAUSE' else 'running'
        await c.shoe_set('command', cmd, a, lambda d: d['state']['operation'] == expected, {'operation': expected})
    elif a == 'operation.stop':
        c.ensure(s['operation'] in ('running', 'paused'), 'INVALID_STATE', '운전 중이거나 일시정지한 상태에서 정지하세요.')
        parts = ['upper', 'lower'] if p['compartment'] == 'all' else [p['compartment']]
        active = [part for part in parts if s[part]['course'] not in ('none', None)
                  and (part != 'lower' or s['dual_care'] is True)
                  and s[part].get('stopped') is not True and s[part].get('phase_raw') != 'END']
        c.ensure(bool(active), 'INVALID_STATE', '선택한 칸은 운전 중이 아닙니다.')
        if s['operation'] == 'running':
            current = await c.shoe_set('command', 'PAUSE', 'pause_before_stop',
                lambda d: d['state']['operation'] == 'paused', {'operation': 'paused'})
        for part in active:
            key = 'flagStopTop' if part == 'upper' else 'flagStopBottom'
            await c.shoe_set(key, 'ON', 'stop_' + part,
                lambda d, part=part: d['state'][part]['stopped'] is True or d['state'][part]['phase_raw'] == 'END', {part + '.stopped': True})
    elif a in ('reservation.set', 'reservation.cancel'):
        if a == 'reservation.cancel':
            c.ensure(s['operation'] == 'idle', 'STOP_REQUIRED', '예약을 취소하려면 먼저 운전을 정지하세요.')
        else:
            c.ensure(s['operation'] == 'idle', 'INVALID_STATE', '대기 상태에서 예약하세요.')
        minutes = p['minutes'] if a == 'reservation.set' else 0
        enabled = minutes > 0
        await c.shoe_set('reserveTime', str(minutes), a,
            lambda d: d['state']['reservation']['enabled'] is enabled and (enabled or d['state']['reservation']['reported_minutes'] == 0),
            {'reservation.enabled': enabled, 'reservation.requested_minutes': minutes})
        c.applied['reservation.reported_minutes'] = b.devices['shoecare']['state']['reservation']['reported_minutes']
    elif a == 'keeping.set':
        await c.shoe_set('keepingMode', 'ON' if p['enabled'] else 'OFF', a,
            lambda d: d['state']['keeping']['enabled'] is p['enabled'], {'keeping.enabled': p['enabled']})
    elif a == 'settings.update':
        mapping = {'sound_level': ('buzzerLevel', lambda v: SOUND[v]),
            'end_melody': ('endMelody', lambda v: 'END_MELODY_' + str(v)),
            'initial_screen': ('initLCD', lambda v: 'INIT_LCD_' + str(v)),
            'auto_order_courses': ('autoOrderCourse', lambda v: 'ON' if v else 'OFF')}
        for k, value in p['patch'].items():
            key, convert = mapping[k]
            await c.shoe_set(key, convert(value), 'settings.' + k,
                lambda d, k=k, value=value: d['settings'][k] == value, {'settings.' + k: value})
    elif a == 'panel_courses.set':
        if current['settings']['auto_order_courses'] is not False:
            await c.shoe_set('autoOrderCourse', 'OFF', 'disable_auto_order',
                lambda d: d['settings']['auto_order_courses'] is False, {'settings.auto_order_courses': False})
            c.effects.append('auto_order_courses=false')
        await c.write('set_course_list', [COURSES[v] for v in p['courses']])
        await c.observe(a, lambda d: d['settings']['panel_courses'] == p['courses'], {'settings.panel_courses': p['courses']})


def schedule_predicate(data, desired, item=None):
    if data.get('mode') != desired['mode'] or int(data.get('brightness', -1)) != int(desired['brightness']):
        return False
    if item is None:
        return True
    fields = ('startTime', 'endTime', 'brightness')
    return any(all(str(v.get(k)) == str(item[k]) for k in fields)
               and ('scheduleId' not in item or v.get('scheduleId') == item['scheduleId']) for v in data.get('item', []))


async def wine_action(c, current):
    b, p, a = c.b, c.params, c.action
    if a == 'temperature.set':
        await c.write('wine_write', 'temperature', p['celsius'])
        await c.observe(a, lambda d: d['state']['target_temperature_c'] == p['celsius'], {'target_temperature_c': p['celsius']})
    elif a == 'light.set':
        value = p['brightness_percent']
        await c.write('wine_write', 'control', {'lightStatusV2': value})
        expected = 'always_on' if value else 'off'
        await c.observe(a, lambda d: d['state']['light']['brightness_percent'] == value and d['state']['light']['mode'] == expected,
            {'light.brightness_percent': value, 'light.mode': expected})
        await b.fetch('winecellar', 'light_schedules')
        c.effects.append('저장된 예약은 유지되며 조명 모드가 ' + expected + '로 변경됩니다.')
    elif a.startswith('light_'):
        data = await b.fetch('winecellar', 'light_schedules')
        brightness = str(p.get('default_brightness_percent') or data.get('brightness') or 30)
        item = None
        if a == 'light_mode.set':
            desired = {'mode': MODES[p['mode']], 'brightness': brightness, 'item': []}
        elif a == 'light_schedule.save':
            items = data.get('item', [])
            if p.get('id'):
                c.ensure(any(v['scheduleId'] == p['id'] for v in items), 'NOT_FOUND', '수정할 예약이 없습니다.')
            else:
                c.ensure(len(items) < 5, 'INVALID_STATE', '조명 예약은 최대 5개입니다.')
            item = {'startTime': p['start_time'], 'endTime': p['end_time'],
                    'brightness': p['brightness_percent'], 'useYn': 'Y'}
            if p.get('id'):
                item['scheduleId'] = p['id']
            desired = {'mode': 'CUSTOM', 'brightness': brightness, 'item': [item]}
        else:
            c.ensure(any(v['scheduleId'] == p['schedule_id'] for v in data.get('item', [])), 'NOT_FOUND', '삭제할 예약이 없습니다.')
            await c.write('wine_write', 'delete_light_schedule', [{'scheduleId': p['schedule_id']}])
            await c.observe_resource('light_schedules', a,
                lambda d: not any(v['scheduleId'] == p['schedule_id'] for v in d.get('item', [])),
                {'deleted_schedule_id': p['schedule_id']})
            await c.observe('light_mode_after_delete', lambda d: d['state']['light']['mode'] == 'scheduled', {'light.mode': 'scheduled'})
            c.effects.append('예약 삭제 요청의 조명 모드는 scheduled입니다.')
            return
        await c.write('wine_write', 'set_light_schedule', desired)
        confirmed = await c.observe_resource('light_schedules', a,
            lambda d: schedule_predicate(d, desired, item), lambda d: {'light_schedules': schedules(d)})
        mode = next(k for k, v in MODES.items() if v == desired['mode'])
        await c.observe('light_mode_after_save', lambda d: d['state']['light']['mode'] == mode, {'light.mode': mode})
        c.effects.append('조명 모드가 ' + mode + '로 변경됩니다.')
    elif a == 'settings.update':
        mapping = {'touch_sound_enabled': ('buzzerSoundOnOff', lambda v: 'ON' if v else 'OFF'),
            'door_alarm_sound': ('doorAlarmSound', lambda v: MELODY[v]),
            'door_alarm_delay_seconds': ('doorOpenAlarmTime', lambda v: v)}
        for k, value in p['patch'].items():
            if k == 'notifications_enabled':
                await c.write('wine_write', 'set_notifications', value)
                await b.fetch('winecellar', 'notifications')
            else:
                key, convert = mapping[k]
                await c.write('wine_write', 'control', {key: convert(value)})
            await c.observe('settings.' + k, lambda d, k=k, value=value: d['settings'][k] == value, {'settings.' + k: value})
    elif a in ('wine.save', 'wine.delete'):
        await wine_record(c)


async def wine_record(c):
    b, p = c.b, c.params
    data = await b.fetch('winecellar', 'wines')
    records = data.get('item', [])
    if c.action == 'wine.delete':
        c.ensure(any(v['wineId'] == p['wine_id'] for v in records), 'NOT_FOUND', '삭제할 와인이 없습니다.')
        await c.write('wine_write', 'delete_wines', {'item': [{'wineId': p['wine_id']}]})
        await c.observe_resource('wines', c.action, lambda d: not any(v['wineId'] == p['wine_id'] for v in d.get('item', [])),
            {'deleted_wine_id': p['wine_id']})
        return
    previous_ids = {v['wineId'] for v in records}
    record = next((copy.deepcopy(v) for v in records if v['wineId'] == p.get('id')), None)
    if p.get('id'):
        c.ensure(record is not None, 'NOT_FOUND', '수정할 와인이 없습니다.')
    else:
        record = {'imageUrl': '', 'priceAverage': 0, 'priceMax': 0, 'priceMin': 0, 'avgCritic': 0,
            'ratingAvg': 0, 'ratingCount': 0, 'foodPairing': '-', 'regionName': '-', 'grapeName': '-',
            'vintage': '-', 'producerCountry': 'Etc', 'producerName': '-', 'volume': '', 'myPrice': 0,
            'myRating': 0, 'tastingNote': '', 'isEmpty': 'N', 'isOpen': 'N', 'inputType': 'M'}
    mapping = {'name': 'wineName', 'kind': 'wineStyles', 'position': 'position', 'saved_date': 'saveDate',
               'count': 'wineCount', 'rating': 'myRating', 'notes': 'tastingNote', 'empty': 'isEmpty', 'opened': 'isOpen'}
    expected = {}
    for k, v in p.items():
        if k == 'id':
            continue
        converted = KINDS[v] if k == 'kind' else POSITIONS[v] if k == 'position' else ('Y' if v else 'N') if k in ('empty', 'opened') else v
        record[mapping[k]] = converted
        expected[mapping[k]] = converted
    await c.write('wine_write', 'save_wines', record)

    def matches(d):
        candidates = [v for v in d.get('item', []) if v.get('wineId') == p.get('id')] if p.get('id') else [v for v in d.get('item', []) if v.get('wineId') not in previous_ids]
        return [v for v in candidates if all(str(v.get(k)) == str(value) for k, value in expected.items())]

    confirmed = await c.observe_resource('wines', c.action, lambda d: len(matches(d)) == 1,
        lambda d: {'wine': wines({'item': matches(d)})[0]})
