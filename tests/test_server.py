import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error as PlaywrightError

from backend.devices.shoecare import CommandUncertain, LoginRequired, ShoeCDP
from backend.server import ServiceError, Settings, ShoeWorker, create_app


class FakeService:
    def __init__(self, **kwargs):
        self.calls = []
        self.threads = []
        self.login_required = False
        self.uncertain = False
        self.browser = SimpleNamespace(is_connected=lambda: True)
        self.page = SimpleNamespace(is_closed=lambda: False)

    def record(self, name, *args):
        self.calls.append((name, args))
        self.threads.append(threading.get_ident())

    def connect_raw(self):
        self.record("connect_raw")

    def ensure_token(self):
        if self.login_required:
            raise LoginRequired("session expired")

    def status(self):
        self.record("status")
        if self.login_required:
            raise LoginRequired("session expired")
        return {"online": True, "상태": "RUNNING"}

    def close(self):
        self.record("close")

    def __getattr__(self, name):
        def operation(*args):
            self.record(name, *args)
            if self.uncertain:
                raise CommandUncertain("response lost")
            if name in ("start", "set_power", "control_raw", "control_capability", "set_course_list"):
                return {"status": 200, "body": {"resultCode": "0000"}}
            return {"operation": name}
        return operation


@pytest.fixture
def server():
    services = []
    workers = []

    def service_factory(**kwargs):
        service = FakeService(**kwargs)
        services.append(service)
        return service

    def factory(settings):
        worker = ShoeWorker(settings, service_factory, host=Mock())
        workers.append(worker)
        return worker

    app = create_app(Settings(device_id="test", api_key="test-key"), factory, enable_v1=False)
    with TestClient(app) as client:
        client.headers["X-API-Key"] = "test-key"
        yield client, services, workers


def test_auth_and_validation(server):
    client, services, _ = server
    assert client.get("/health", headers={"X-API-Key": "wrong"}).status_code == 200
    assert client.get("/shoecare/status", headers={"X-API-Key": "wrong"}).status_code == 401
    for value in ("false", 1, None):
        assert client.post("/shoecare/power", json={"on": value}).status_code == 422
    assert client.post("/shoecare/control", json={"cmd": "", "value": "START"}).status_code == 422
    assert not any(name == "set_power" for name, _ in services[0].calls)


@pytest.mark.parametrize("method,path,body,operation,args", [
    ("GET", "/shoecare/status", None, "status", ()),
    ("GET", "/shoecare/status/raw", None, "status_raw", ()),
    ("POST", "/shoecare/power", {"on": True}, "set_power", (True,)),
    ("POST", "/shoecare/power", {"on": False}, "set_power", (False,)),
    ("POST", "/shoecare/start", None, "start", ()),
    ("POST", "/shoecare/control", {"cmd": "command", "value": "START"}, "control_raw", ("command", "START")),
    ("POST", "/shoecare/control", {"cmd": "testNumeric", "value": 2}, "control_raw", ("testNumeric", 2)),
    ("PUT", "/shoecare/courses", {"courses": ["DRY_TIME", "STYLING_STANDARD"]},
     "set_course_list", (["DRY_TIME", "STYLING_STANDARD"],)),
    ("POST", "/shoecare/capability", {"capability_id": "shoeCareAutoKeepMode", "command": "setAutoKeepMode", "arguments": {"autoKeepMode": "on"}},
     "control_capability", ("shoeCareAutoKeepMode", "setAutoKeepMode", {"autoKeepMode": "on"})),
    ("POST", "/shoecare/model/refresh", None, "refresh_model", ()),
    ("GET", "/shoecare/devices", None, "discover", ()),
    ("GET", "/shoecare/history?count=5&since=1000", None, "history", ("used-history", {"count": 5, "since": 1000})),
    ("GET", "/shoecare/energy?start_date=2026-10-01&end_date=2026-10-29&period=day", None,
     "history", ("energy-history", {"period": "day", "startDate": "2026-10-01", "endDate": "2026-10-29"})),
    ("GET", "/shoecare/firmware", None, "history", ("firmware",)),
])
def test_api_routes(server, method, path, body, operation, args):
    client, services, _ = server
    response = client.request(method, path, json=body)
    assert response.status_code == 200, response.text
    assert services[0].calls[-1] == (operation, args)


def test_one_owner_thread_even_when_requests_arrive_together(server):
    client, services, _ = server
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: client.get("/shoecare/status").status_code, range(3)))
    assert results == [200, 200, 200]
    assert len(set(services[0].threads)) == 1
    assert services[0].threads[0] != threading.get_ident()


def test_expired_login_cooldown_and_explicit_reconnect(server):
    client, services, _ = server
    services[0].login_required = True
    assert client.get("/shoecare/status").json()["detail"]["code"] == "LOGIN_REQUIRED"
    assert client.get("/shoecare/status").status_code == 503
    assert len(services) == 1
    assert client.get("/shoecare/connection").json()["state"] == "LOGIN_REQUIRED"
    assert client.post("/shoecare/connection/reconnect").status_code == 200
    assert len(services) == 2


def test_uncertain_control_is_not_replayed(server):
    client, services, _ = server
    services[0].uncertain = True
    response = client.post("/shoecare/start")
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "COMMAND_UNCERTAIN"
    assert sum(name == "start" for name, _ in services[0].calls) == 1
    assert client.get("/shoecare/status").status_code == 200
    assert not any(name == "start" for name, _ in services[1].calls)


def test_queued_expired_request_never_controls_device(server):
    client, services, workers = server
    workers[0].settings.request_timeout = .03
    entered, release = threading.Event(), threading.Event()
    original = services[0].status

    def blocked_status():
        entered.set()
        release.wait(3)
        return original()

    services[0].status = blocked_status
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(client.get, "/shoecare/status")
            assert entered.wait(1)
            response = client.post("/shoecare/start")
            assert response.status_code == 504
            assert response.json()["detail"]["code"] == "REQUEST_EXPIRED"
            release.set()
            first.result()
    finally:
        release.set()
    assert not any(name == "start" for name, _ in services[0].calls)


def test_running_timeout_does_not_retry_or_cancel_command(server):
    client, services, workers = server
    workers[0].settings.request_timeout = .03
    entered, release = threading.Event(), threading.Event()

    def slow_start():
        services[0].record("start")
        entered.set()
        release.wait(3)
        return {"status": 200, "body": {"resultCode": "0000"}}

    services[0].start = slow_start
    try:
        response = client.post("/shoecare/start")
        assert entered.is_set()
        assert response.status_code == 504
        assert response.json()["detail"]["code"] == "RESULT_PENDING"
    finally:
        release.set()
    assert sum(name == "start" for name, _ in services[0].calls) == 1


def test_lg_failure_codes_are_not_reported_as_success():
    with pytest.raises(ServiceError, match="9006"):
        ShoeWorker._check_control({"status": 200, "body": {"resultCode": "9006"}})
    with pytest.raises(CommandUncertain):
        ShoeWorker._check_control({"status": 200, "body": {}}, require_code=True)


def test_401_refreshes_token_once_and_second_failure_stops():
    service = ShoeCDP("test")
    service._token = Mock(side_effect=[{"auth": "old"}, {"auth": "new"}])
    service.recover_session = Mock()
    service.clear_token = Mock()
    service._fetch = Mock(side_effect=[{"status": 401}, {"status": 403}])
    with pytest.raises(LoginRequired):
        service._request("POST", "https://example.test", lambda token: token)
    service.recover_session.assert_called_once_with(rejected=True)
    assert service._fetch.call_count == 2
    assert service._fetch.call_args_list[1].args[2]["auth"] == "new"


def test_network_loss_does_not_retry_post():
    service = ShoeCDP("test")
    service._token = Mock(return_value={"auth": "ok"})
    service._fetch = Mock(return_value={"status": -1, "body": "network failure"})
    with pytest.raises(CommandUncertain):
        service._request("POST", "https://example.test", lambda token: token)
    assert service._fetch.call_count == 1


def test_rejected_token_is_removed_from_python_and_page():
    service = ShoeCDP("test")
    service._tok = {"auth": "old"}
    service._eval = Mock(return_value={"auth": "old"})
    service.clear_token(rejected=True)
    assert service._tok is None
    assert service._js_tok() is None
    assert "window.__tok = null" in service._eval.call_args_list[0].args[0]


def test_expired_session_uses_saved_credentials():
    service = ShoeCDP("test")
    service.credentials = ("email", "password")
    service.clear_token = Mock()
    service._goto_home = Mock()
    service.wait_login_state = Mock(return_value="signin")
    service.login = Mock()
    service.ensure_token = Mock()
    service.recover_session(rejected=True)
    service.login.assert_called_once_with("email", "password")
    service.ensure_token.assert_called_once()


def test_unauthenticated_page_recovers_before_dispatch():
    service = ShoeCDP("test")
    service._token = Mock(return_value={"auth": "token"})
    service._fetch = Mock(side_effect=[LoginRequired(), {"status": 200, "body": "{}"}])
    service.recover_session = Mock()
    service._request("POST", "https://example.test", lambda token: token)
    service.recover_session.assert_called_once_with()


def test_model_url_is_updated_only_for_selected_device():
    service = ShoeCDP("selected")
    data = {"items": [
        {"deviceId": "other", "modelJsonUri": "https://objectcontent.lgthinq.com/other"},
        {"deviceId": "selected", "deviceType": 205, "modelJsonUri": "https://objectcontent.lgthinq.com/new"},
    ]}
    service._observe_response(SimpleNamespace(url="https://kic-service.lgthinq.com/devices", json=lambda: data))
    assert service.model_json_url.endswith("/new")
    assert service._model_refreshed_at > 0


def test_worker_closes_service_on_same_owner_thread():
    service = FakeService()
    worker = ShoeWorker(Settings(device_id="test"), lambda **kwargs: service, host=Mock())
    worker.submit("connect").result(timeout=3)
    asyncio.run(worker.close())
    assert service.calls[-1][0] == "close"
    assert len(set(service.threads)) == 1


def test_read_recovers_from_browser_disconnect_once(server):
    client, services, _ = server
    services[0].status = Mock(side_effect=PlaywrightError("Target closed"))
    assert client.get("/shoecare/status").status_code == 200
    assert len(services) == 2
    assert services[0].status.call_count == 1


def test_invalid_history_parameters_are_rejected_before_lg_request(server):
    client, services, _ = server
    for url in ("/shoecare/history?count=0", "/shoecare/history?since=-1",
                "/shoecare/energy?start_date=2026-10-29&end_date=2026-10-01",
                "/shoecare/energy?period=invalid"):
        assert client.get(url).status_code == 422
    assert not any(name == "history" for name, _ in services[0].calls)


def test_history_supplies_required_lg_query_parameters():
    from urllib.parse import parse_qs, urlsplit
    service = ShoeCDP("test")
    service._request = Mock(return_value={"status": 200, "body": '{"resultCode":"0000","result":{}}'})
    service.history("used-history", {"count": 5, "since": 1000})
    query = parse_qs(urlsplit(service._request.call_args.args[1]).query)
    assert query == {"count": ["5"], "since": ["1000"], "conditionKey": ["shoeStyler.courseTop"], "periodicDataYn": ["Y"]}
    service.history("energy-history", {"startDate": "2026-10-01", "endDate": "2026-10-29"})
    query = parse_qs(urlsplit(service._request.call_args.args[1]).query)
    assert query == {"type": ["period"], "period": ["month"], "startDate": ["2026-10-01"], "endDate": ["2026-10-29"]}


def test_signin_page_overrides_stale_cached_token():
    service = ShoeCDP("test")
    service._tok = {"auth": "stale"}
    service._on_signin_page = Mock(return_value=True)
    assert service.wait_login_state(timeout=1) == "signin"
    with pytest.raises(LoginRequired):
        service._token()


@pytest.mark.parametrize('method', ['GET', 'POST'])
def test_lg_0102_authentication_response_recovers_once(method):
    service = ShoeCDP('test')
    service._token = Mock(return_value={'auth': 'token'})
    service._fetch = Mock(side_effect=[{'status': 400, 'body': '{"resultCode":"0102"}'},
                                      {'status': 200, 'body': '{"resultCode":"0000"}'}])
    service.recover_session = Mock()
    assert service._request(method, 'https://example.test', lambda t: {})['status'] == 200
    service.recover_session.assert_called_once_with(rejected=True)
    assert service._fetch.call_count == 2


def test_other_bad_requests_are_not_replayed_and_auth_retry_is_bounded():
    service = ShoeCDP('test')
    service._token = Mock(return_value={'auth': 'token'})
    service._fetch = Mock(return_value={'status': 400, 'body': '{"resultCode":"9006"}'})
    service.recover_session = Mock()
    service.clear_token = Mock()
    assert service._request('POST', 'https://example.test', lambda t: {})['status'] == 400
    service.recover_session.assert_not_called()
    service._fetch = Mock(return_value={'status': 400, 'body': '{"resultCode":"0102"}'})
    with pytest.raises(LoginRequired):
        service._request('POST', 'https://example.test', lambda t: {})
    assert service._fetch.call_count == 2
    service.clear_token.assert_called_once_with(rejected=True)


@pytest.mark.parametrize("ack_code", ["1", "6", "11"])
def test_device_rejection_inside_successful_gateway_response(ack_code):
    result = {"status": 200, "body": {"resultCode": "0000", "result": {
        "data": {"vtAck": {"response": {"UNDEFINE": [{"cmd": "autoKeepMode", "returnCode": ack_code}]}}}}}}
    with pytest.raises(ServiceError, match=f"returnCode={ack_code}"):
        ShoeWorker._check_control(result)
    result["body"]["result"]["data"]["vtAck"]["response"]["UNDEFINE"][0]["returnCode"] = "16"
    ShoeWorker._check_control(result)


def test_course_list_body_matches_web_protocol():
    service = ShoeCDP("test")
    service._request = Mock(return_value={"status": 200, "body": '{"resultCode":"0000"}'})
    service.set_course_list(["DRY_TIME", "STYLING_STANDARD"])
    body = service._request.call_args.args[3]
    assert body["ctrlKey"] == "courseSetting"
    assert body["dataSetList"] == {"shoeStyler": {"settingType": "COURSE_LIST_CHANGE", "courseNum": "2", "courseList": [
        {"courseType": "course", "courseValue": "DRY_TIME"},
        {"courseType": "course", "courseValue": "STYLING_STANDARD"}]}}


def test_course_list_rejects_duplicates_and_unknown_courses(server):
    client, _, _ = server
    for courses in (["DRY_TIME", "DRY_TIME"], ["invalid"], []):
        assert client.put("/shoecare/courses", json={"courses": courses}).status_code == 422


def test_capability_control_uses_web_conversion_payload():
    service = ShoeCDP("test", model_json_url="https://objectcontent.lgthinq.com/model")
    service._model_refreshed_at = 1
    service._request = Mock(return_value={"status": 200, "body": '{"resultCode":"0000"}'})
    service.control_capability("displayTimeInLCD", "setDateDisplay", {"dateDisplay": "on"})
    assert service._request.call_args.args[3] == {
        "deviceId": "test", "modelJsonUrl": "https://objectcontent.lgthinq.com/model", "unit": "main",
        "capabilityId": "displayTimeInLCD", "capabilityCommand": {"setDateDisplay": {"dateDisplay": "on"}}}


def test_discovery_queries_homes_without_page_reload_and_refreshes_signed_model():
    service = ShoeCDP('selected')
    service._request = Mock(side_effect=[
        {'status': 200, 'body': '{"resultCode":"0000","result":{"item":[{"homeId":"home-a"}]}}'},
        {'status': 200, 'body': '{"resultCode":"0000","result":{"devices":[{"deviceId":"selected","modelName":"SHS221KRB00","modelJsonUri":"https://objectcontent.lgthinq.com/new","modelJsonVer":"1.17"}]}}'}])
    result = service.discover()
    assert result['devices'][0]['modelName'] == 'SHS221KRB00'
    assert result['modelJsonUrl'] == 'https://objectcontent.lgthinq.com/new'
    assert service._request.call_args_list[0].args[1].endswith('/v1/service/homes')
    assert service._request.call_args_list[1].args[1].endswith('/v1/service/homes/home-a')
    assert service._model_refreshed_at > 0
