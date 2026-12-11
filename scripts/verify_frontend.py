"""Mock-only browser acceptance tests. All /api/v1 HTTP and WS are intercepted."""
import copy
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect, Error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.devices.shoecare import find_chrome
from backend.schema import SHOE_ACTIONS, WINE_ACTIONS

OUT = ROOT / 'reports/frontend'
OUT.mkdir(exist_ok=True)
NOW = lambda: datetime.now(timezone.utc).isoformat()


def device(device_id):
    base = {'id': device_id, 'name': '슈케어' if device_id == 'shoecare' else '와인셀러', 'model': 'TEST-MODEL',
        'online': True, 'stale': False, 'observed_at': NOW(), 'source_updated_at': NOW(), 'revision': 0,
        'last_error': None, 'pending_commands': []}
    if device_id == 'shoecare':
        base['state'] = {'power': 'on', 'operation': 'idle', 'operation_raw': 'INITIAL', 'door': 'open', 'dual_care': False,
            'upper': {'course': 'standard', 'phase_raw': 'NONE', 'remaining_minutes': 27, 'initial_minutes': 47, 'dry_minutes': 30, 'stopped': False},
            'lower': {'course': 'none', 'phase_raw': 'NONE', 'remaining_minutes': 0, 'initial_minutes': 0, 'dry_minutes': 30, 'stopped': False},
            'reservation': {'enabled': False, 'reported_minutes': 0}, 'keeping': {'enabled': False, 'remaining_minutes': 0}, 'error': None}
        base['settings'] = {'sound_level': 'mid', 'end_melody': 0, 'initial_screen': 0, 'auto_order_courses': True,
            'panel_courses': ['standard', 'sanitary', 'speed', 'leather', 'timed_dry']}
    else:
        base['state'] = {'target_temperature_c': 12, 'door': 'closed', 'room_condition': {'raw_code': 'GOOD', 'label': '정상'},
            'light': {'brightness_percent': 30, 'mode': 'always_on'}, 'display_locked': False}
        base['settings'] = {'touch_sound_enabled': True, 'door_alarm_sound': 'default', 'door_alarm_delay_seconds': 120, 'notifications_enabled': True}
    return base


class MockSpace:
    def __init__(self):
        self.devices = {d: device(d) for d in ('shoecare', 'winecellar')}
        self.peers = []
        self.commands = []
        self.results = {}
        self.revision = 0
        self.server_id = 'mock-server'
        self.versions = {}
        self.schedules = {'mode': 'always_on', 'default_brightness_percent': 30, 'timezone': 'Asia/Seoul', 'items': []}
        self.wines = []
        self.uncertain_next = False
        self.acks = 0
        self.http_writes = []
        self.index = 0

    def event(self, kind, payload, request_id=None):
        self.revision += 1
        return {'type': kind, 'payload': copy.deepcopy(payload), 'server_id': self.server_id, 'event_id': str(self.revision),
                'revision': self.revision, 'sent_at': NOW(), 'request_id': request_id}

    def snapshot(self):
        return {'connection': {'state': 'READY'}, 'devices': list(self.devices.values()),
                'pending_commands': [], 'resource_versions': self.versions}

    def send(self, event, peer=None):
        for connection in ([peer] if peer else list(self.peers)):
            try:
                connection.send(json.dumps(event))
            except Error:
                if connection in self.peers:
                    self.peers.remove(connection)

    def publish(self, kind, payload, request_id=None):
        self.send(self.event(kind, payload, request_id))

    def changed(self, resource):
        key = 'winecellar:' + resource
        self.versions[key] = self.versions.get(key, 0) + 1
        self.publish('resource.changed', {'device_id': 'winecellar', 'resource': resource, 'version': self.versions[key]})

    def ws(self, route):
        self.peers.append(route)
        route.on_message(lambda text: self.receive(route, text))
        self.send(self.event('state.snapshot', self.snapshot()), route)

    def receive(self, peer, text):
        message = json.loads(text)
        if message.get('type') == 'heartbeat.ack':
            self.acks += 1
            return
        assert message['type'] == 'command.execute'
        self.commands.append(message)
        payload = message['payload']
        request_id = message['request_id']
        assert re.fullmatch(r'[a-f0-9-]{36}', request_id)
        d, a, p = payload['device_id'], payload['action'], payload['params']
        result = {'request_id': request_id, 'device_id': d, 'action': a, 'status': 'queued', 'error': None}
        self.publish('command.result', result, request_id)
        result['status'] = 'executing'
        self.publish('command.result', result, request_id)
        if self.uncertain_next:
            self.uncertain_next = False
            result.update(status='uncertain', error={'code': 'COMMAND_UNCERTAIN', 'message': '결과를 확인하지 못했어요. 현재 기기 상태를 확인해 주세요.'})
        else:
            if d:
                state = self.devices[d]['state']
                if a == 'temperature.set': state['target_temperature_c'] = p['celsius']
                elif a == 'light.set':
                    state['light'] = {'brightness_percent': p['brightness_percent'], 'mode': 'always_on' if p['brightness_percent'] else 'off'}
                elif a == 'light_mode.set': self.schedules['mode'] = p['mode']; state['light']['mode'] = p['mode']; self.changed('light_schedules')
                elif a == 'light_schedule.save':
                    self.index += 1
                    item = {'id': p.get('id', str(self.index)), 'start_time': p['start_time'], 'end_time': p['end_time'], 'brightness_percent': p['brightness_percent'], 'active': True}
                    self.schedules['items'] = [v for v in self.schedules['items'] if v['id'] != item['id']] + [item]
                    self.schedules['mode'] = 'scheduled'
                    self.changed('light_schedules')
                elif a == 'light_schedule.delete': self.schedules['items'] = [v for v in self.schedules['items'] if v['id'] != p['schedule_id']]; self.changed('light_schedules')
                elif a == 'wine.save':
                    self.index += 1
                    old = next((v for v in self.wines if v['id'] == p.get('id')), {})
                    item = {'id': str(self.index), 'rating': 0, 'notes': '', 'empty': False, 'opened': False, **old, **p}
                    self.wines = [v for v in self.wines if v['id'] != item['id']] + [item]
                    self.changed('wines')
                elif a == 'wine.delete': self.wines = [v for v in self.wines if v['id'] != p['wine_id']]; self.changed('wines')
                elif a == 'settings.update': self.devices[d]['settings'].update(p['patch'])
                elif a == 'course.set': state[p['compartment']].update(course=p['course'], dry_minutes=p.get('dry_minutes', 30))
                elif a == 'power.set': state.update(power='on' if p['on'] else 'off', operation='idle')
                elif a == 'dual_care.set': state['dual_care'] = p['enabled']
                elif a == 'keeping.set': state['keeping']['enabled'] = p['enabled']
                elif a in ('operation.start', 'operation.pause', 'operation.resume', 'operation.stop'):
                    state['operation'] = {'operation.start': 'running', 'operation.pause': 'paused', 'operation.resume': 'running', 'operation.stop': 'idle'}[a]
                elif a == 'reservation.set': state['reservation'] = {'enabled': True, 'reported_minutes': 150}
                elif a == 'reservation.cancel': state['reservation'] = {'enabled': False, 'reported_minutes': 0}
                elif a == 'panel_courses.set': self.devices[d]['settings'].update(panel_courses=p['courses'], auto_order_courses=False)
                self.devices[d]['observed_at'] = NOW()
                self.publish('device.state', self.devices[d])
            result['status'] = 'confirmed'
        self.results[request_id] = copy.deepcopy(result)
        self.publish('command.result', result, request_id)

    def http(self, route):
        path = urlsplit(route.request.url).path.removeprefix('/api/v1')
        if route.request.method != 'GET':
            self.http_writes.append(route.request.url)
            raise AssertionError('Unexpected HTTP write')
        if path == '/state': data = self.snapshot()
        elif path == '/devices': data = [{'id': d, 'capabilities': {'actions': {k: {'verification': 'verified'} for k in (SHOE_ACTIONS if d == 'shoecare' else WINE_ACTIONS)}}} for d in self.devices]
        elif path.endswith('/energy'): data = {'items': [{'date': '2026-10-01', 'consumption': 734, 'unit': 'Wh'}, {'date': '2026-10-02', 'consumption': 1420, 'unit': 'Wh'}, {'date': '2026-10-03', 'consumption': 920, 'unit': 'Wh'}]}
        elif path.endswith('/light-schedules'): data = self.schedules
        elif path.endswith('/wines'): data = self.wines
        elif path.endswith('/firmware'): data = {'update_available': False, 'parts': [], 'modem': {'version': '2.9.242'}}
        elif path.endswith('/history'): data = {'items': []}
        elif path.endswith('/door-history'): data = {'items': [{'date': '2026-10-01', 'open_count': 3, 'open_seconds': 47}]}
        elif path.startswith('/commands/'):
            data = self.results.get(path.split('/')[-1])
            if data is None:
                route.fulfill(status=404, json={'error': {'message': 'Not found'}})
                return
        else:
            raise AssertionError('Unexpected API read: ' + path)
        route.fulfill(json={'data': copy.deepcopy(data), 'meta': {'server_id': self.server_id, 'revision': self.revision}})

    def install(self, page):
        page.route('**/api/v1/**', self.http)
        page.route_web_socket('**/api/v1/ws', self.ws)


def capture(page, name):
    page.evaluate('window.scrollTo(0, 0)')
    page.screenshot(path=str(OUT / name), full_page=True)


def no_overflow(page):
    return page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def choose_function(page, label):
    back = page.get_by_role('button', name='기기 기능 메뉴 열기', exact=True)
    if back.is_visible():
        back.click()
    else:
        menu = page.get_by_role('tablist', name='기기 기능', exact=True)
        if not menu.is_visible():
            device = page.locator('.bubble-layout').get_attribute('data-device')
            page.get_by_role('button', name=('슈케어' if device == 'shoecare' else '와인셀러') + ' 메뉴 펼치기', exact=True).click()
    page.get_by_role('tab', name=label, exact=True).click()


def select_device(page, device):
    close = page.get_by_role('button', name='하위 버블 접기', exact=True)
    if close.is_visible():
        close.click()
    page.get_by_role('button', name=('슈케어' if device == 'shoecare' else '와인셀러') + ' 메뉴 펼치기', exact=True).click()
    page.get_by_role('tab', name='운전' if device == 'shoecare' else '온도', exact=True).click()


def run():
    report = {'physical_controls_sent': False, 'checks': []}
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=find_chrome(), headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1050}, locale='ko-KR', reduced_motion='reduce')
        context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))
        mock = MockSpace()
        dashboard = context.new_page(); mock.install(dashboard)
        dashboard.goto('http://127.0.0.1:4173/dashboard')
        expect(dashboard.get_by_role('heading', name='슈케어', exact=True)).to_be_visible()
        expect(dashboard.locator('.wine-dial')).to_have_attribute('data-temperature', '12')
        expect(dashboard.locator('.wine-hero .temperature-display')).to_have_count(0)
        dashboard.wait_for_timeout(200)
        assert not mock.commands, 'Dashboard issued a command'
        colors = []
        for power, operation, state_class in [('off', 'idle', 'powered-off'), ('on', 'idle', 'standby'), ('on', 'running', 'active')]:
            mock.devices['shoecare']['state'].update(power=power, operation=operation)
            mock.publish('device.state', mock.devices['shoecare'])
            card = dashboard.locator('.shoe-hero')
            expect(card).to_have_class(re.compile(r'\b' + state_class + r'\b'))
            colors.append(card.evaluate('(el) => getComputedStyle(el).backgroundColor'))
            if operation == 'idle':
                expect(card.get_by_text('대기 중', exact=True)).to_have_count(0)
            if power == 'off':
                expect(card.locator('.compartment-strip')).to_have_count(0)
        assert len(set(colors)) == 3, 'ShoeCare states share a card color'
        report['checks'].append('ShoeCare off/standby/running colors differ; standby heading removed')
        wine_state = mock.devices['winecellar']
        original_condition = copy.deepcopy(wine_state['state']['room_condition'])
        for code, color in [('GOOD', 'good'), ('HIGH', 'high'), ('VERYHIGH', 'very-high'), ('LOW', 'low'),
                            ('STABLIZING', 'stabilizing'), ('SENSOR_ERROR', 'sensor-error'), ('OFF', 'off'),
                            ('UNCERTAIN', 'unknown'), ('IGNORE', 'unknown'), ('FUTURE_CODE', 'unknown')]:
            wine_state['state']['room_condition'] = {'raw_code': code, 'label': None}
            mock.publish('device.state', wine_state)
            expect(dashboard.locator('.wine-hero')).to_have_class(re.compile(r'\bcondition-' + color + r'\b'))
            expect(dashboard.locator('.room-condition')).to_have_count(0)
        wine_state['stale'] = True
        wine_state['state']['room_condition'] = original_condition
        mock.publish('device.state', wine_state)
        expect(dashboard.locator('.wine-hero')).to_have_class(re.compile(r'\bcondition-unknown\b'))
        wine_state['stale'] = False
        mock.publish('device.state', wine_state)
        report['checks'].append('WineCellar room colors map all known codes; unknown/stale neutral; condition text removed')
        original_temperature = wine_state['state']['target_temperature_c']
        for temperature, angle in [(5, -135), (18, 135)]:
            wine_state['state']['target_temperature_c'] = temperature
            mock.publish('device.state', wine_state)
            expect(dashboard.locator('.wine-pointer')).to_have_attribute('transform', f'rotate({angle} 50 50)')
        wine_state['state']['target_temperature_c'] = None
        mock.publish('device.state', wine_state)
        expect(dashboard.locator('.wine-pointer')).to_have_count(0)
        wine_state['state']['target_temperature_c'] = original_temperature
        mock.publish('device.state', wine_state)
        expect(dashboard.locator('.dial-limits')).to_contain_text('5°C')
        expect(dashboard.locator('.dial-limits')).to_contain_text('18°C')
        report['checks'].append('WineCellar dial uses supported 5-18 C settings; unknown temperature has no pointer')
        mock.devices['shoecare']['state']['operation'] = 'running'
        mock.devices['shoecare']['state']['upper']['phase_raw'] = 'STEAM'
        mock.publish('device.state', mock.devices['shoecare'])
        expect(dashboard.locator('.running-title')).to_contain_text('27')
        expect(dashboard.get_by_role('progressbar')).to_have_count(1)
        expect(dashboard.get_by_role('progressbar')).to_have_attribute('aria-valuenow', '57')
        shoe_state = mock.devices['shoecare']['state']
        original_upper = copy.deepcopy(shoe_state['upper'])
        original_lower = copy.deepcopy(shoe_state['lower'])
        shoe_state['dual_care'] = True
        shoe_state['upper'].update(initial_minutes=40, remaining_minutes=20)
        shoe_state['lower'].update(initial_minutes=60, remaining_minutes=15)
        mock.publish('device.state', mock.devices['shoecare'])
        expect(dashboard.get_by_role('progressbar', name='상단 남은 시간')).to_have_attribute('aria-valuenow', '33')
        expect(dashboard.get_by_role('progressbar', name='하단 남은 시간')).to_have_attribute('aria-valuenow', '25')
        shoe_state['upper'].update(initial_minutes=30, remaining_minutes=15)
        shoe_state['lower'].update(initial_minutes=90, remaining_minutes=52)
        mock.publish('device.state', mock.devices['shoecare'])
        expect(dashboard.locator('.countdown-ring.upper .dial-pointer')).to_have_attribute('transform', 'rotate(-90 50 50)')
        assert abs(float(dashboard.locator('.countdown-ring.lower .dial-pointer').get_attribute('transform').split('(')[1].split()[0]) - 21) < 1e-6
        expect(dashboard.locator('.shoe-hero .dial-tick.lit.upper').first).to_be_attached()
        expect(dashboard.locator('.shoe-hero .dial-tick.lit.lower').first).to_be_attached()
        shoe_state['upper']['initial_minutes'] = None
        mock.publish('device.state', mock.devices['shoecare'])
        expect(dashboard.get_by_role('progressbar', name='상단 남은 시간')).not_to_have_attribute('aria-valuenow', re.compile('.+'))
        shoe_state.update(dual_care=False, upper=original_upper, lower=original_lower)
        mock.publish('device.state', mock.devices['shoecare'])
        report['checks'].append('dual-care pointers share one minute scale; missing duration is indeterminate')
        capture(dashboard, 'dashboard.png')
        assert no_overflow(dashboard)
        mock.devices['shoecare']['state']['operation'] = 'idle'
        mock.publish('device.state', mock.devices['shoecare'])
        report['checks'].append('read-only dashboard and real-value presentation')

        control = context.new_page(); mock.install(control)
        control.goto('http://127.0.0.1:4173/control?device=winecellar')
        choose_function(control, '온도')
        expect(control.get_by_role('button', name='온도 낮추기')).to_be_enabled()
        before = len(mock.commands)
        control.get_by_role('button', name='온도 낮추기').click()
        assert len(mock.commands) == before, 'Stepper sent a command before apply'
        control.get_by_role('button', name='온도 적용', exact=True).click()
        expect(dashboard.locator('.wine-dial')).to_have_attribute('data-temperature', '11')
        assert mock.commands[-1]['payload'] == {'device_id': 'winecellar', 'action': 'temperature.set', 'params': {'celsius': 11}}
        report['checks'].append('temperature apply and dual-screen synchronization')
        choose_function(control, '조명')
        control.get_by_role('slider', name='조명 밝기', exact=True).fill('70')
        control.get_by_role('button', name='밝기 적용', exact=True).click()
        expect(control.locator('.brightness-heading strong')).to_contain_text('70')
        capture(control, 'control-wine.png')

        choose_function(control, '조명 예약')
        control.get_by_role('button', name='예약 추가', exact=True).click()
        expect(control.get_by_role('dialog')).to_be_visible()
        control.get_by_role('button', name='예약 저장', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        expect(control.locator('.schedule-time')).to_contain_text('09:00')
        control.get_by_role('button', name='09:00 예약 수정').click()
        control.get_by_label('종료 시간', exact=True).fill('19:00')
        control.get_by_role('button', name='예약 저장', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        expect(control.locator('.schedule-time')).to_contain_text('19:00')
        control.get_by_role('button', name='09:00 예약 삭제').click()
        before = len(mock.commands)
        expect(control.get_by_role('dialog')).to_be_visible()
        assert len(mock.commands) == before
        control.get_by_role('button', name='예약 삭제', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        expect(control.locator('.schedule-item')).to_have_count(0)
        report['checks'].append('schedule create/update/delete and confirmation')

        choose_function(control, '와인 목록')
        expect(control.get_by_text('첫 번째 와인을 등록해 보세요')).to_be_visible()
        control.get_by_role('button', name='와인 등록', exact=True).click()
        control.get_by_label('와인 이름', exact=True).fill('테스트 와인')
        # An unrelated polling update must not discard an in-progress Korean form.
        mock.publish('device.state', mock.devices['winecellar'])
        expect(control.get_by_label('와인 이름', exact=True)).to_have_value('테스트 와인')
        control.get_by_label('와인 수량', exact=True).fill('2')
        control.get_by_role('button', name='상세 입력', exact=True).click()
        control.get_by_role('button', name='4점', exact=True).click()
        control.get_by_label('테이스팅 메모', exact=True).fill('오늘의 기록')
        control.get_by_role('button', name='와인 저장', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        expect(control.get_by_role('heading', name='테스트 와인', exact=True)).to_be_visible()
        control.get_by_role('button', name='테스트 와인 수정', exact=True).click()
        control.get_by_label('와인 수량', exact=True).fill('3')
        control.get_by_role('button', name='와인 저장', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        assert mock.commands[-1]['payload']['params'].get('count') == 3
        assert 'name' not in mock.commands[-1]['payload']['params'], 'Unchanged fields were overwritten'
        capture(control, 'collection.png')
        control.get_by_role('button', name='테스트 와인 삭제', exact=True).click()
        control.get_by_role('button', name='기록 삭제', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        expect(control.get_by_text('첫 번째 와인을 등록해 보세요')).to_be_visible()
        report['checks'].append('wine CRUD, partial edits, and form preservation')

        choose_function(control, '설정')
        control.get_by_label('문 열림 알림 시간', exact=True).select_option('180')
        control.get_by_role('button', name='설정 저장', exact=True).click()
        assert mock.commands[-1]['payload']['params'] == {'patch': {'door_alarm_delay_seconds': 180}}
        report['checks'].append('settings submit only changed fields')

        select_device(control, 'shoecare')
        choose_function(control, '코스')
        control.get_by_role('button', name='시간 건조', exact=False).click()
        control.get_by_label('건조 시간', exact=True).select_option('40')
        control.get_by_role('button', name='코스 적용', exact=True).click()
        expect(control.get_by_role('button', name='코스 적용', exact=True)).to_be_disabled()
        assert mock.commands[-1]['payload']['params'] == {'compartment': 'upper', 'course': 'timed_dry', 'dry_minutes': 40}
        choose_function(control, '운전')
        control.get_by_role('button', name='케어 시작', exact=True).click()
        expect(control.get_by_role('button', name='일시정지', exact=True)).to_be_visible()
        control.get_by_role('button', name='일시정지', exact=True).click()
        expect(control.get_by_role('button', name='이어서 케어', exact=True)).to_be_visible()
        control.get_by_role('button', name='이어서 케어', exact=True).click()
        control.get_by_role('button', name='종료', exact=True).click()
        control.get_by_role('button', name='종료하기', exact=True).click()
        expect(control.get_by_role('dialog')).to_have_count(0)
        expect(control.get_by_role('button', name='케어 시작', exact=True)).to_be_visible()
        capture(control, 'control-shoe.png')
        report['checks'].append('shoe course/start/pause/resume/stop including open-door reporting')
        choose_function(control, '듀얼·보관')
        control.get_by_role('switch', name='듀얼케어', exact=True).click()
        expect(control.get_by_role('switch', name='듀얼케어', exact=True)).to_have_attribute('aria-checked', 'true')
        choose_function(control, '코스')
        control.get_by_role('tab', name='하단 케어', exact=True).click()
        control.get_by_role('button', name=re.compile('^가죽 케어')).click()
        control.get_by_role('button', name='코스 적용', exact=True).click()
        expect(control.get_by_role('button', name='코스 적용', exact=True)).to_be_disabled()
        assert mock.commands[-1]['payload']['params'] == {'compartment': 'lower', 'course': 'leather'}
        choose_function(control, '듀얼·보관')
        control.get_by_role('switch', name='보관 옵션', exact=True).click()
        expect(control.get_by_role('switch', name='보관 옵션', exact=True)).to_have_attribute('aria-checked', 'true')
        choose_function(control, '예약')
        control.get_by_role('button', name='예약 설정', exact=True).click()
        expect(control.get_by_role('button', name='예약 해제', exact=True)).to_be_visible()
        assert mock.commands[-1]['payload']['params'] == {'minutes': 120}
        control.get_by_role('button', name='예약 해제', exact=True).click()
        expect(control.get_by_role('button', name='예약 설정', exact=True)).to_be_visible()
        choose_function(control, '설정')
        control.get_by_role('tab', name='패널 순서', exact=True).click()
        control.get_by_role('button', name='패널 코스 다음 페이지', exact=True).click()
        control.get_by_role('button', name='패널 코스 다음 페이지', exact=True).click()
        control.get_by_role('button', name='시간 건조 위로', exact=True).click()
        control.get_by_role('button', name='코스 순서 저장', exact=True).click()
        expect(control.get_by_role('button', name='코스 순서 저장', exact=True)).to_be_disabled()
        assert mock.commands[-1]['payload']['action'] == 'panel_courses.set'
        assert mock.devices['shoecare']['settings']['auto_order_courses'] is False
        choose_function(control, '운전')
        control.get_by_role('button', name='슈케어 전원 끄기', exact=True).click()
        expect(control.get_by_role('button', name='슈케어 전원 켜기', exact=True)).to_be_visible()
        control.get_by_role('button', name='슈케어 전원 켜기', exact=True).click()
        expect(control.get_by_role('button', name='슈케어 전원 끄기', exact=True)).to_be_visible()
        report['checks'].append('dual care/lower course/keeping/reservation/panel order/power')

        select_device(control, 'winecellar')
        choose_function(control, '온도')
        mock.uncertain_next = True
        control.get_by_role('button', name='온도 낮추기').click()
        control.get_by_role('button', name='온도 적용', exact=True).click()
        expect(control.get_by_text('결과 확인 필요', exact=True)).to_be_visible()
        before = len(mock.commands)
        for peer in list(mock.peers): peer.close(code=1001, reason='connection test')
        expect(control.get_by_role('button', name='온도 적용', exact=True)).to_be_disabled()
        expect(control.get_by_role('button', name='온도 낮추기')).to_be_enabled(timeout=10000)
        assert len(mock.commands) == before, 'Command automatically resent after disconnect'
        report['checks'].append('uncertain results persist; reconnect never replays control')
        mock.send(mock.event('heartbeat', {}))
        control.wait_for_timeout(100)
        assert mock.acks >= 1
        report['checks'].append('heartbeat acknowledged')
        before = len(mock.commands)
        control.reload()
        choose_function(control, '온도')
        expect(control.get_by_text('결과 확인 필요', exact=True)).to_be_visible()
        expect(control.get_by_role('button', name='온도 낮추기')).to_be_enabled()
        assert len(mock.commands) == before, 'Reload resent an uncertain command'
        report['checks'].append('reload restores persisted request IDs without resending')

        dashboard.set_viewport_size({'width': 1920, 'height': 1080})
        assert dashboard.evaluate('document.documentElement.scrollHeight <= innerHeight + 1'), 'Full HD dashboard requires scrolling: ' + str(dashboard.locator('.dashboard-intro,.device-grid,.dashboard-bottom,.page-footer').evaluate_all('(els)=>els.map(e=>[e.className,e.getBoundingClientRect().height,e.getBoundingClientRect().bottom])'))
        capture(dashboard, 'dashboard-fullhd.png')
        report['checks'].append('1920x1080 dashboard fits without vertical scrolling')
        for width, height in [(1920, 900), (1536, 864), (1366, 768), (1280, 720), (1280, 640), (1024, 600)]:
            dashboard.set_viewport_size({'width': width, 'height': height})
            assert dashboard.evaluate('document.documentElement.scrollHeight <= innerHeight + 1'), f'{width}x{height} dashboard requires scrolling'
            assert no_overflow(dashboard), f'{width}x{height} dashboard overflows horizontally'
            for selector in ('.energy-card', '.activity-card'):
                assert dashboard.locator(selector).evaluate('(el) => el.getBoundingClientRect().bottom <= innerHeight + 1'), f'{selector} below viewport'
        report['checks'].append('short landscape dashboards fit energy and activity without scrolling')
        for width, height, name in [(1080, 1920, 'portrait'), (390, 844, 'mobile')]:
            control.set_viewport_size({'width': width, 'height': height})
            expect(control.get_by_role('button', name='온도 낮추기')).to_be_visible()
            assert no_overflow(control), name + ' control overflow'
            capture(control, f'control-{name}.png')
            dashboard.set_viewport_size({'width': width, 'height': height})
            assert no_overflow(dashboard), name + ' dashboard overflow'
            capture(dashboard, f'dashboard-{name}.png')
        report['checks'].append('landscape, portrait, mobile without horizontal overflow')
        unknown_context = browser.new_context(viewport={'width': 1280, 'height': 900}, locale='ko-KR')
        unknown = MockSpace()
        for d in unknown.devices.values():
            d.update(online=None, stale=True, state={}, settings={})
        page = unknown_context.new_page(); unknown.install(page)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto('http://127.0.0.1:4173/control?device=winecellar')
        choose_function(page, '온도')
        expect(page.get_by_role('button', name='온도 낮추기')).to_be_disabled()
        expect(page.locator('.temperature-stepper strong')).to_contain_text('—')
        page.get_by_role('button', name='하위 버블 접기', exact=True).click()
        expect(page.get_by_text('최신 상태 확인 중', exact=True).first).to_be_visible()
        assert not unknown.commands
        unknown_context.close()
        report['checks'].append('unknown/stale data is not shown as real values; controls disabled')
        touch_context = browser.new_context(viewport={'width': 1080, 'height': 1920}, locale='ko-KR', has_touch=True)
        touch = MockSpace()
        page = touch_context.new_page(); touch.install(page)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto('http://127.0.0.1:4173/control?device=winecellar')
        choose_function(page, '온도')
        expect(page.get_by_role('button', name='온도 낮추기')).to_be_enabled()
        page.get_by_role('button', name='온도 낮추기').tap()
        assert not touch.commands
        page.get_by_role('button', name='온도 적용', exact=True).tap()
        expect(page.get_by_role('button', name='온도 적용', exact=True)).to_be_disabled()
        assert len(touch.commands) == 1 and touch.commands[0]['payload']['params'] == {'celsius': 11}
        page.get_by_role('button', name='기기 기능 메뉴 열기', exact=True).tap()
        page.get_by_role('tab', name='설정', exact=True).tap()
        switch = page.get_by_role('switch', name='터치음', exact=True)
        expect(switch).to_be_enabled()
        assert switch.bounding_box()['height'] >= 44
        switch.tap()
        expect(switch).to_have_attribute('aria-checked', 'false')
        assert len(touch.commands) == 1
        page.get_by_role('button', name='설정 저장', exact=True).tap()
        expect(page.get_by_role('button', name='설정 저장', exact=True)).to_be_disabled()
        assert len(touch.commands) == 2
        assert no_overflow(page)
        report['touch_commands'] = len(touch.commands)
        touch_context.close()
        report['checks'].append('touch gestures, 44px switch hit target, single submission per tap')
        assert not errors, errors
        assert not mock.http_writes
        report['mock_commands'] = len(mock.commands)
        report['browser_errors'] = errors
        browser.close()
    (ROOT / 'reports/frontend-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__': run()
