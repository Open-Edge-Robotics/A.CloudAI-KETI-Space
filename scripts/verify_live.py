"""실기기 제어 없이 headless 로그인/조회/복구를 검사한다.

--fresh-profile: 별도 임시 프로필에서 비밀번호 자동 로그인 검사.
--expire-session: 임시 프로필의 인증 상태만 지우고 자동 복구 검사.
--close-headed: 기본 프로필의 기존 창을 정상 종료하고 headless로 전환.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--fresh-profile", action="store_true")
parser.add_argument("--expire-session", action="store_true")
parser.add_argument("--close-headed", action="store_true")
args = parser.parse_args()
if args.expire_session and not args.fresh_profile:
    parser.error("--expire-session은 --fresh-profile과 함께 사용하세요.")
temporary = tempfile.TemporaryDirectory(prefix="shoecare-live-") if args.fresh_profile else None
if temporary:
    os.environ["SHOECARE_PROFILE"] = temporary.name
    os.environ["SHOECARE_CDP_PORT"] = "9233"
os.environ["SHOECARE_HEADLESS"] = "true"

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from backend.devices.shoecare import CDP, SVC
from backend.server import ManagedChrome, Settings, create_app


def expire(worker):
    service = worker._svc
    service._ctx.clear_cookies()
    state = service._ctx.storage_state()
    cdp = service._ctx.new_cdp_session(service.page)
    for origin in state.get("origins", []):
        cdp.send("Storage.clearDataForOrigin", {"origin": origin["origin"], "storageTypes": "all"})
    cdp.detach()
    # API 토큰 수명과 웹 세션 수명은 다르므로, API의 첫 응답만 401로 모의한다.
    # 그 뒤에는 실제 LG 로그인/토큰 확보/상태 조회가 수행된다.
    first = True
    def reject_once(route):
        nonlocal first
        if first:
            first = False
            route.fulfill(status=401, content_type="application/json", body="{}")
        else:
            route.continue_()
    service._ctx.route(f"{SVC}/v1/service/devices/{service.device_id}", reject_once)
    return True


try:
    if args.close_headed and ManagedChrome._version():
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(CDP)
            session = browser.new_browser_cdp_session()
            session.send("Browser.close")
        print("기존 브라우저 정상 종료", flush=True)
        import time
        deadline = time.monotonic() + 15
        while ManagedChrome._version() and time.monotonic() < deadline:
            time.sleep(.2)
    settings = Settings.from_env()
    app = create_app(settings)
    with TestClient(app) as client:
        client.headers["X-API-Key"] = settings.api_key
        connection = client.get("/shoecare/connection").json()
        print("connection:", connection["state"], flush=True)
        assert connection["state"] == "READY", connection.get("last_error")
        version = ManagedChrome._version()
        assert version and "HeadlessChrome" in version.get("User-Agent", "")
        print("headless: verified", flush=True)
        paths = ["/shoecare/status", "/shoecare/status/raw", "/shoecare/devices",
                 "/shoecare/history", "/shoecare/energy", "/shoecare/firmware"]
        for path in paths:
            response = client.get(path)
            print(path, response.status_code, flush=True)
            if path == "/shoecare/status":
                assert response.status_code == 200, response.text
                print("device status:", response.json()["status"], flush=True)
            elif response.status_code != 200:
                print("upstream limitation:", response.json().get("detail"), flush=True)
            assert response.status_code == 200, response.text
        response = client.post("/shoecare/model/refresh")
        print("model refresh:", response.status_code, flush=True)
        assert response.status_code == 200, response.text
        if args.expire_session:
            # 만료 처리는 반드시 Playwright를 소유한 작업 스레드에서 실행한다.
            app.state.worker._executor.submit(expire, app.state.worker).result(timeout=30)
            response = client.get("/shoecare/status")
            print("cleared-session + simulated-401 recovery:", response.status_code, flush=True)
            assert response.status_code == 200, response.text
            app.state.worker._executor.submit(app.state.worker._host.stop_process).result(timeout=20)
            response = client.get("/shoecare/status")
            print("browser-restart recovery:", response.status_code, flush=True)
            assert response.status_code == 200, response.text
        print("실기기 전원/코스 제어 없이 검증 완료", flush=True)
finally:
    if temporary:
        temporary.cleanup()
