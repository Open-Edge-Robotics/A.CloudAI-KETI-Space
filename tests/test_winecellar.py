import json
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.devices.shoecare import CommandUncertain, UpstreamError
from backend.server import Settings, ShoeWorker, create_app
from backend.devices.winecellar import MODEL, TEMPERATURES, WineCellar


class Transport:
    device_id = "shoe-device"

    def __init__(self):
        self.calls = []
        self.model_name = MODEL["Info"]["modelName"]
        self.response = {"resultCode": "0000"}

    def _svc_headers(self, tok):
        return {}

    def _request(self, method, url, headers, body=None):
        self.calls.append((method, url, body))
        data = self.response
        if method == "GET" and url.endswith("/devices/wine-device"):
            data = {"resultCode": "0000", "result": {"modelName": self.model_name,
                    "snapshot": {"online": True, "wnState": {"room1Temp": 1.0, "tempUnit": "CELSIUS"}}}}
        return {"status": 200, "body": json.dumps(data)}


@pytest.mark.parametrize("celsius,index", [(18, 1), (12, 7), (5, 14)])
def test_temperature_uses_model_index_and_preserves_shoe_target(celsius, index):
    transport = Transport()
    wine = WineCellar(transport, "wine-device")
    wine.temperature(celsius)
    method, url, body = transport.calls[-1]
    assert method == "POST" and url.endswith("/devices/wine-device/control-sync")
    assert body["ctrlKey"] == "basicCtrl"
    assert body["dataSetList"] == {"wnState": {"room1Temp": index, "tempUnit": "CELSIUS"}}
    assert transport.device_id == "shoe-device"
    assert wine.status()["target_temperature"] == 18


@pytest.mark.parametrize("values", [{}, {"room2Temp": 1}, {"room1Temp": 18},
                                    {"tempUnit": "CELSIUS"}, {"lightStatusV2": True},
                                    {"lightStatusV2": 999}, {"doorOpenAlarmTime": 1}])
def test_invalid_controls_never_send(values):
    transport = Transport()
    with pytest.raises(ValueError):
        WineCellar(transport, "wine-device").control(values)
    assert transport.calls == []


def test_wrong_model_never_sends_control():
    transport = Transport()
    transport.model_name = "other-model"
    with pytest.raises(UpstreamError):
        WineCellar(transport, "wine-device").control({"lightStatusV2": 30})
    assert all(call[0] == "GET" for call in transport.calls)


def test_temperature_unit_is_not_a_unit_switch_command():
    transport = Transport()
    with pytest.raises(ValueError):
        WineCellar(transport, "wine-device").control({"room1Temp": 1, "tempUnit": "FAHRENHEIT"})
    assert all(call[0] == "GET" for call in transport.calls)


def test_notification_change_preserves_other_groups_and_devices():
    transport = Transport()
    transport.response = {"resultCode": "0000", "result": [
        {"deviceId": "another-device", "rejectList": []},
        {"deviceId": "wine-device", "rejectList": [{"groupCode": "10501", "rejectYn": "N"},
                                                     {"groupCode": "other", "rejectYn": "Y"}]}]}
    WineCellar(transport, "wine-device").set_notifications(False)
    assert transport.calls[-1][2] == [{"deviceId": "wine-device", "rejectList": [
        {"groupCode": "10501", "rejectYn": "Y"}, {"groupCode": "other", "rejectYn": "Y"}]}]


@pytest.mark.parametrize("brightness,mode,stored", [(30, "ALWAYS_ON", "30"), (0, "OFF", "40")])
def test_upgraded_light_uses_schedule_and_retains_existing_items(brightness, mode, stored):
    transport = Transport()
    transport.response = {"resultCode": "0000", "result": {"mode": "CUSTOM", "brightness": "40",
        "item": [{"scheduleId": "existing", "startTime": "09:00", "endTime": "18:00"}]}}
    WineCellar(transport, "wine-device").control({"lightStatusV2": brightness})
    method, url, body = transport.calls[-1]
    assert method == "PUT" and "/time-setting-mode?" in url
    assert body == {"functionType": "lightScheduleSetting", "mode": mode, "brightness": stored, "item": []}
    assert all("control-sync" not in call[1] for call in transport.calls)


def test_light_and_other_controls_cannot_partially_commit():
    transport = Transport()
    with pytest.raises(ValueError):
        WineCellar(transport, "wine-device").control({"lightStatusV2": 30, "buzzerSoundOnOff": "ON"})
    assert transport.calls == []


class FakeWorker:
    def __init__(self, settings):
        self.calls = []

    def submit(self, *args):
        self.calls.append(args)
        future = Future()
        future.set_result({"ok": True})
        return future

    async def close(self):
        pass


def test_http_auth_validation_and_dispatch():
    app = create_app(Settings(device_id="shoe", api_key="key", winecellar_device_id="wine"), FakeWorker, enable_v1=False)
    with TestClient(app) as client:
        assert client.get("/winecellar/status").status_code == 401
        client.headers["X-API-Key"] = "key"
        for value in [1, 19, True, "18", 12.5]:
            assert client.put("/winecellar/temperature", json={"celsius": value}).status_code == 422
        assert app.state.worker.calls == [("connect",)]
        assert client.put("/winecellar/temperature", json={"celsius": 12}).status_code == 200
        assert app.state.worker.calls[-1] == ("wine_write", "temperature", 12)
        assert client.get("/winecellar/energy?start_date=2026-10-30&end_date=2026-10-01").status_code == 422
        assert client.get("/winecellar/door-history?start_date=2026-10-01&end_date=2026-10-30").status_code == 200
        assert app.state.worker.calls[-1] == ("wine_read", "door_history", {
            "period": "month", "startDate": "2026-10-01", "endDate": "2026-10-30"})
        body = {"mode": "CUSTOM", "brightness": "30", "item": [
            {"startTime": "09:00", "endTime": "18:00", "brightness": 30, "useYn": "Y"}]}
        assert client.put("/winecellar/light-schedule", json=body).status_code == 200
        assert "scheduleId" not in app.state.worker.calls[-1][-1]["item"][0]
        body["item"][0]["useYn"] = "N"
        calls = list(app.state.worker.calls)
        assert client.put("/winecellar/light-schedule", json=body).status_code == 422
        assert app.state.worker.calls == calls
        assert client.put("/winecellar/light", json={"brightness": 35}).status_code == 422
        assert client.put("/winecellar/light", json={"brightness": False}).status_code == 422


def test_worker_does_not_replay_uncertain_wine_write(monkeypatch):
    service = Transport()
    service.browser = SimpleNamespace(is_connected=lambda: True)
    service.page = SimpleNamespace(is_closed=lambda: False)
    service.close = Mock()
    service.credentials = None
    adapter = Mock()
    adapter.control.side_effect = CommandUncertain("response lost")
    monkeypatch.setattr("backend.server.WineCellar", lambda *args: adapter)
    worker = ShoeWorker(Settings(device_id="shoe", api_key="key", winecellar_device_id="wine"), host=Mock())
    worker._svc = service
    try:
        from backend.server import ServiceError
        with pytest.raises(ServiceError) as err:
            worker.submit("wine_write", "control", {"lightStatusV2": 35}).result()
        assert err.value.code == "COMMAND_UNCERTAIN"
        adapter.control.assert_called_once()
    finally:
        worker._executor.shutdown()


def test_model_check_uses_definition_not_dashboard_version_and_sends_no_auth():
    from backend.devices.winecellar import MODEL
    from backend.devices.shoecare import ModelChanged
    transport = Transport()
    transport.discover = Mock()
    transport._devices = {'wine-device': {'modelName': MODEL['Info']['modelName'],
        'modelJsonVer': '0.4', 'modelJsonUri': 'https://objectcontent.lgthinq.com/model'}}
    transport._fetch = Mock(return_value={'status': 200, 'body': json.dumps(MODEL)})
    assert WineCellar(transport, 'wine-device').check_model()['version'] == '1.04'
    transport._fetch.assert_called_once_with('GET', 'https://objectcontent.lgthinq.com/model', {})
    modified = json.loads(json.dumps(MODEL))
    modified['Info']['version'] = 'next'
    transport._fetch.return_value = {'status': 200, 'body': json.dumps(modified)}
    with pytest.raises(ModelChanged):
        WineCellar(transport, 'wine-device').check_model()
