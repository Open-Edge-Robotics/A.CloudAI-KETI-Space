"""Browser checks for radial controls, with every device request intercepted."""
import json
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect
from verify_frontend import MockSpace, ROOT, find_chrome, choose_function


class DenseSpace(MockSpace):
    def __init__(self):
        super().__init__()
        self.wines = [{'id': str(i), 'name': f'테스트 와인 {i + 1}', 'kind': 'red', 'position': 'all',
            'count': 2, 'rating': 4, 'notes': '기록 내용 ' * 20, 'saved_date': '2026-10-01', 'empty': False, 'opened': False} for i in range(9)]
        self.schedules['items'] = [{'id': str(i), 'start_time': f'{i + 8:02}:00', 'end_time': f'{i + 9:02}:00', 'brightness_percent': 50, 'active': True} for i in range(5)]

    def http(self, route):
        path = urlsplit(route.request.url).path
        data = None
        if path.endswith('/energy'):
            data = {'items': [{'date': f'2026-10-{i + 1:02}', 'consumption': (i + 1) * 100, 'unit': 'Wh'} for i in range(31)]}
        elif path.endswith('/history'):
            data = {'items': [{'timestamp': f'2026-10-{i + 1:02}T09:00:00Z', 'upper': self.devices['shoecare']['state']['upper'], 'lower': self.devices['shoecare']['state']['lower']} for i in range(10)]}
        elif path.endswith('/door-history'):
            data = {'items': [{'date': f'2026-10-{i + 1:02}', 'open_count': 3, 'open_seconds': 45} for i in range(31)]}
        if data is None:
            return super().http(route)
        assert route.request.method == 'GET'
        route.fulfill(json={'data': data, 'meta': {'server_id': self.server_id, 'revision': self.revision}})


def fits(page, context):
    result = page.evaluate('''() => {
      const body = document.querySelector('.function-body');
      return { width: innerWidth, height: innerHeight, pageWidth: document.documentElement.scrollWidth,
        pageHeight: document.documentElement.scrollHeight, panelHeight: body.clientHeight, contentHeight: body.scrollHeight };
    }''')
    assert result['pageWidth'] <= result['width'] + 1, (context, result)
    assert result['pageHeight'] <= result['height'] + 1, (context, result)
    assert result['contentHeight'] <= result['panelHeight'] + 1, (context, result)


def run():
    report = {'physical_controls_sent': False, 'panel_checks': 0, 'checks': []}
    errors = []
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=find_chrome(), headless=True)
        context = browser.new_context(locale='ko-KR', reduced_motion='reduce')
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        mock = DenseSpace(); mock.install(page)
        for device, labels in [('shoecare', ['운전', '코스', '듀얼·보관', '예약', '설정', '기록']),
                               ('winecellar', ['온도', '조명', '조명 예약', '와인 목록', '설정', '기록'])]:
            page.goto('http://127.0.0.1:4173/control?device=' + device)
            page.evaluate('document.fonts.ready')
            for width, height in [(1920, 1080), (1280, 720), (1024, 600), (1080, 1920), (390, 844)]:
                page.set_viewport_size({'width': width, 'height': height})
                for label in labels:
                    choose_function(page, label)
                    subsets = (['기기 설정', '패널 순서', '기기 정보', '연결'] if device == 'shoecare' else ['기기 설정', '기기 정보', '연결']) if label == '설정' else ['전력', '케어 기록' if device == 'shoecare' else '문 열림 기록'] if label == '기록' else [None]
                    for subset in subsets:
                        if subset:
                            page.get_by_role('tab', name=subset, exact=True).click()
                        page.wait_for_timeout(40)
                        try:
                            fits(page, (device, width, height, label, subset))
                        except AssertionError as error:
                            failures.append(str(error))
                        report['panel_checks'] += 1
                # Open menu without issuing device commands; all six touch targets remain available.
                page.get_by_role('button', name='기기 기능 메뉴 열기', exact=True).click()
                menu = page.get_by_role('tablist', name='기기 기능', exact=True)
                expect(menu.get_by_role('tab')).to_have_count(6)
                for button in menu.get_by_role('tab').all():
                    rect = button.bounding_box()
                    assert rect['width'] >= 44 and rect['height'] >= 44
                if width in (1280, 1080):
                    page.screenshot(path=str(ROOT / f'reports/frontend/control-radial-{device}-{width}x{height}.png'))
                menu.get_by_role('tab').first.focus()
                page.keyboard.press('ArrowRight')
                expect(menu.get_by_role('tab').nth(1)).to_be_focused()
                page.keyboard.press('Escape')
                expect(menu).to_be_hidden()
        assert not failures, failures
        report['checks'].append('all radial function panels fit without page or panel scrolling at five sizes, including dense lists')
        report['checks'].append('six 44px touch targets, arrow-key navigation and Escape restoration')
        page.set_viewport_size({'width': 1024, 'height': 600})
        choose_function(page, '와인 목록')
        seen = set()
        while True:
            seen.update(page.locator('.wine-card h3').all_text_contents())
            fits(page, 'wine pagination')
            button = page.get_by_role('button', name='와인 목록 다음 페이지', exact=True)
            if button.is_disabled():
                break
            button.click()
        assert len(seen) == 9, seen
        report['checks'].append('all nine wines remain reachable through pagination')
        page.get_by_role('button', name='테스트 와인 9 수정', exact=True).click()
        dialog = page.get_by_role('dialog')
        assert dialog.evaluate('(e) => e.scrollHeight <= e.clientHeight + 1')
        page.get_by_role('button', name='상세 입력', exact=True).click()
        assert dialog.evaluate('(e) => e.scrollHeight <= e.clientHeight + 1')
        page.get_by_role('button', name='이전', exact=True).click()
        expect(page.get_by_label('와인 이름', exact=True)).to_have_value('테스트 와인 9')
        page.get_by_role('button', name='취소', exact=True).click()
        report['checks'].append('wine details use two non-scrolling steps and retain the draft')
        assert not errors, errors
        assert not mock.commands, mock.commands
        assert not mock.http_writes
        report['browser_errors'] = errors
        browser.close()
    (ROOT / 'reports/control-workspace-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    run()
