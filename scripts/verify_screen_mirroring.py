"""Real FastAPI/WebSocket relay and isolated browsers; the LG worker is entirely fake."""
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from backend.runtime import Backend
from backend.server import Settings, create_app
from test_backend import FakeWorker
from verify_frontend import choose_function, select_device, find_chrome


class InitializedBackend(Backend):
    async def start(self):
        await super().start()
        for device in self.devices:
            await self.refresh_device(device)


def run():
    report = {'physical_controls_sent': False, 'transport': 'real FastAPI HTTP and WebSocket; fake LG worker', 'checks': []}
    with tempfile.TemporaryDirectory(prefix='keti-ui-mirror-') as directory:
        original = os.environ.get('BACKEND_FRONTEND_DIR')
        os.environ['BACKEND_FRONTEND_DIR'] = str(ROOT / 'frontend/dist')
        app = create_app(Settings(device_id='fake-shoe', winecellar_device_id='wine-device', api_key='fake-only'), FakeWorker,
            backend_factory=lambda worker, settings: InitializedBackend(worker, settings, Path(directory) / 'journal.db', poll_interval=1, confirm_timeout=.4, confirm_interval=.01))
        if original is None:
            os.environ.pop('BACKEND_FRONTEND_DIR', None)
        else:
            os.environ['BACKEND_FRONTEND_DIR'] = original

        async def commands():
            return [json.loads(row[0]) for row in app.state.backend.journal.db.execute('SELECT request FROM commands ORDER BY created')]
        app.add_api_route('/__test/commands', commands, methods=['GET'])
        app.router.routes.insert(0, app.router.routes.pop())  # before the production SPA mount
        async def disconnect():
            for queue in list(app.state.backend.subscribers):
                if not queue.full():
                    queue.put_nowait(None)
            return {'disconnected': True}
        app.add_api_route('/__test/disconnect', disconnect, methods=['POST'])
        app.router.routes.insert(0, app.router.routes.pop())
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError('fake server failed to start')
            time.sleep(.02)
        base = f'http://127.0.0.1:{port}'
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=find_chrome(), headless=True)
                first = browser.new_context(viewport={'width': 1280, 'height': 720}, locale='ko-KR')
                second = browser.new_context(viewport={'width': 1920, 'height': 1080}, locale='ko-KR', has_touch=True)
                a, b = first.new_page(), second.new_page()
                errors = []
                for page in (a, b):
                    page.on('pageerror', lambda error: errors.append(str(error)))
                def count():
                    return len(a.request.get(base + '/__test/commands').json())
                def once(before, action):
                    for _ in range(100):
                        items = a.request.get(base + '/__test/commands').json()
                        if len(items) > before:
                            break
                        a.wait_for_timeout(30)
                    assert len(items) == before + 1, (action, items)
                    assert items[-1]['payload']['action'] == action
                    a.wait_for_timeout(100)
                    assert count() == before + 1, 'a mirrored screen repeated a physical command'

                a.goto(base + '/control')
                b.goto(base + '/dashboard')
                expect(b).to_have_url(base + '/control')
                expect(a.locator('.bubble-group')).to_have_count(2)
                expect(b.locator('.bubble-group')).to_have_count(2)
                expect(a.locator('.function-panel')).to_have_count(0)
                a.get_by_role('button', name='슈케어 메뉴 펼치기', exact=True).click()
                expect(b.get_by_role('tablist', name='기기 기능', exact=True)).to_be_visible()
                a.get_by_role('tab', name='코스', exact=True).click()
                expect(b.get_by_role('region', name='코스 조작')).to_be_visible()
                expect(b.locator('.bubble-group')).to_have_count(2)
                expect(b.get_by_role('tablist', name='기기 기능', exact=True)).to_be_visible()
                a.get_by_role('button', name='시간 건조', exact=True).click()
                a.get_by_label('건조 시간', exact=True).select_option('40')
                expect(b.get_by_label('건조 시간', exact=True)).to_have_value('40')
                assert count() == 0
                before = count(); b.get_by_role('button', name='코스 적용', exact=True).click(); once(before, 'course.set')
                expect(a.get_by_role('button', name='코스 적용', exact=True)).to_be_disabled()
                report['checks'].append('different URLs join the same view; radial menu and course drafts mirror without dispatch')

                choose_function(a, '운전')
                before = count(); a.get_by_role('button', name='케어 시작', exact=True).click(); once(before, 'operation.start')
                expect(b.get_by_role('button', name='일시정지', exact=True)).to_be_enabled()
                before = count(); b.get_by_role('button', name='일시정지', exact=True).click(); once(before, 'operation.pause')
                a.get_by_role('button', name='종료', exact=True).click()
                expect(b.get_by_role('dialog', name='케어를 종료할까요?')).to_be_visible()
                before = count(); b.get_by_role('button', name='계속 케어하기', exact=True).click()
                expect(a.get_by_role('dialog')).to_have_count(0); assert count() == before
                a.get_by_role('button', name='종료', exact=True).click()
                b.get_by_role('button', name='종료하기', exact=True).click(); once(before, 'operation.stop')
                expect(a.get_by_role('dialog')).to_have_count(0)
                report['checks'].append('start/pause/stop dispatch once; confirmation open/cancel/confirm mirrors')

                select_device(b, 'winecellar')
                expect(a).to_have_url(base + '/control?device=winecellar')
                expect(a.get_by_role('button', name='온도 낮추기')).to_be_enabled()
                before = count()
                a.get_by_role('button', name='온도 낮추기').click()
                a.get_by_role('button', name='온도 낮추기').click()
                expect(b.locator('.temperature-stepper strong')).to_contain_text('16')
                assert count() == before
                b.get_by_role('button', name='온도 적용', exact=True).tap(); once(before, 'temperature.set')
                report['checks'].append('rapid temperature draft edits mirror; only Apply sends one command')

                choose_function(a, '와인 목록')
                a.get_by_role('button', name='와인 등록', exact=True).click()
                expect(b.get_by_role('dialog')).to_be_visible()
                a.get_by_label('와인 이름', exact=True).fill('공유 와인')
                b.get_by_label('와인 수량', exact=True).fill('2')
                expect(a.get_by_label('와인 수량', exact=True)).to_have_value('2')
                expect(b.get_by_label('와인 이름', exact=True)).to_have_value('공유 와인')
                a.get_by_role('button', name='상세 입력', exact=True).click()
                b.get_by_label('테이스팅 메모', exact=True).fill('양방향 입력 확인')
                expect(a.get_by_label('테이스팅 메모', exact=True)).to_have_value('양방향 입력 확인')
                b.get_by_role('button', name='이전', exact=True).click()
                expect(a.get_by_label('와인 이름', exact=True)).to_have_value('공유 와인')
                before = count(); a.get_by_role('button', name='와인 저장', exact=True).click(); once(before, 'wine.save')
                expect(b.get_by_role('dialog')).to_have_count(0)
                expect(b.get_by_role('heading', name='공유 와인', exact=True)).to_be_visible()
                b.get_by_role('button', name='공유 와인 수정', exact=True).click()
                a.get_by_label('와인 수량', exact=True).fill('3')
                b.get_by_role('button', name='취소', exact=True).click()
                a.get_by_role('button', name='공유 와인 수정', exact=True).click()
                expect(b.get_by_label('와인 수량', exact=True)).to_have_value('2')
                b.get_by_role('button', name='취소', exact=True).click()
                report['checks'].append('wine modal, fields and two steps mirror; reopen resets cancelled drafts; save is not duplicated')

                for name in ['추가 와인 2', '추가 와인 3']:
                    a.get_by_role('button', name='와인 등록', exact=True).click()
                    a.get_by_label('와인 이름', exact=True).fill(name)
                    before = count(); a.get_by_role('button', name='와인 저장', exact=True).click(); once(before, 'wine.save')
                    expect(a.get_by_role('dialog')).to_have_count(0)
                a.get_by_role('button', name='와인 목록 다음 페이지', exact=True).click()
                expect(b.get_by_role('heading', name='추가 와인 3', exact=True)).to_be_visible()
                report['checks'].append('list pagination uses one shared page and page size on different display sizes')

                choose_function(a, '조명 예약')
                a.get_by_role('button', name='예약 추가', exact=True).click()
                b.get_by_label('시작 시간', exact=True).fill('10:00')
                a.get_by_label('종료 시간', exact=True).fill('11:00')
                expect(a.get_by_label('시작 시간', exact=True)).to_have_value('10:00')
                before = count(); b.get_by_role('button', name='예약 저장', exact=True).click(); once(before, 'light_schedule.save')
                expect(a.get_by_role('dialog')).to_have_count(0)
                report['checks'].append('schedule form and save result mirror')

                choose_function(a, '설정')
                b.get_by_role('switch', name='터치음', exact=True).click()
                a.get_by_label('문 열림 알림 시간', exact=True).select_option('180')
                expect(b.get_by_label('문 열림 알림 시간', exact=True)).to_have_value('180')
                before = count(); a.get_by_role('button', name='설정 저장', exact=True).click(); once(before, 'settings.update')
                b.get_by_role('tab', name='기기 정보', exact=True).click()
                expect(a.get_by_role('tab', name='기기 정보', exact=True)).to_have_attribute('aria-selected', 'true')
                report['checks'].append('settings drafts and nested tabs mirror, with one changed-field submission')

                choose_function(a, '기록')
                a.get_by_label('조회 월', exact=True).fill('2026-09')
                expect(b.get_by_label('조회 월', exact=True)).to_have_value('2026-09')
                b.get_by_role('tab', name='문 열림 기록', exact=True).click()
                expect(a.get_by_role('tab', name='문 열림 기록', exact=True)).to_have_attribute('aria-selected', 'true')
                a.get_by_role('link', name='대시보드', exact=True).click()
                expect(b.get_by_role('heading', name='슈케어', exact=True)).to_be_visible()
                expect(b).to_have_url(base + '/dashboard')
                b.get_by_role('link', name='기기 제어', exact=True).click()
                expect(a.get_by_role('region', name='기록 조작')).to_be_visible()
                a.get_by_role('button', name='메뉴 숨기기', exact=True).click()
                expect(b.get_by_role('navigation', name='주 메뉴')).to_be_hidden()
                b.get_by_role('button', name='메뉴 펼치기', exact=True).click()
                expect(a.get_by_role('navigation', name='주 메뉴')).to_be_visible()
                report['checks'].append('dashboard/control routing and sidebar visibility mirror bidirectionally')

                third = browser.new_context(viewport={'width': 1280, 'height': 720}, locale='ko-KR')
                late = third.new_page(); late.goto(base + '/dashboard')
                expect(late.get_by_role('region', name='기록 조작')).to_be_visible()
                expect(late.get_by_role('tab', name='문 열림 기록', exact=True)).to_have_attribute('aria-selected', 'true')
                before = count(); b.reload()
                expect(b.get_by_role('region', name='기록 조작')).to_be_visible()
                assert count() == before
                report['checks'].append('late join and reload restore shared UI without replaying commands')
                before = count()
                a.request.post(base + '/__test/disconnect')
                expect(a.get_by_role('button', name='기기 상태 새로고침')).to_be_enabled(timeout=15000)
                expect(b.get_by_role('button', name='기기 상태 새로고침')).to_be_enabled(timeout=15000)
                expect(b.get_by_role('region', name='기록 조작')).to_be_visible()
                a.wait_for_timeout(1500)
                assert count() == before
                report['checks'].append('WebSocket reconnection restores the shared screen and never replays a device command')
                for page, name in [(a, 'controller'), (b, 'projector')]:
                    page.screenshot(path=str(ROOT / f'reports/frontend/mirrored-{name}.png'))
                assert not errors, errors
                report['browser_errors'] = errors
                report['fake_device_commands'] = count()
                report['ui_revision'] = a.request.get(base + '/api/v1/state').json()['data']['ui_state']['ui_revision']
                assert report['ui_revision'] < 300, 'UI effects echoed indefinitely'
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=15)
            listener.close()
    (ROOT / 'reports/screen-mirroring-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    run()
