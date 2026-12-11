"""WineCellar adapter using the existing worker's authenticated LG transport.

Protocol source: model 2REW2KRNV3__2 and LG GYM-20 web module.
No separate browser, login, executor or mutable ShoeCare device selection.
"""
import json
from pathlib import Path
from urllib.parse import urlencode

from backend.devices.shoecare import SVC, ModelChanged, UpstreamError, _try_json

from backend.paths import PROJECT_ROOT

MODEL = json.loads((PROJECT_ROOT / "resources/models/winecellar.json").read_text())
MONITORING = MODEL["MonitoringValue"]
TEMPERATURES = {int(v["label"]): int(k) for k, v in MONITORING["room1Temp_C"]["valueMapping"].items()
                if v["index"] in MONITORING["room1Temp_C"]["visibleItem"]["controlIndex"]}
# Current GYM-20 light-schedule UI uses 10% steps. Model's old 35/70% list
# belongs to basicCtrl lighting, ignored by units with upgrade 105-400 active.
BRIGHTNESS = list(range(0, 101, 10))
ALARM_TIMES = next(v["detail"]["optionList"] for v in MODEL["Config"]["upgradable"]["supportContentList"]
                   if v["targetKey"] == "doorOpenAlarmTime")


class WineCellar:
    def __init__(self, transport, device_id):
        self.transport = transport
        self.device_id = device_id

    def request(self, method, path, params=None, body=None):
        url = SVC + "/v1/service/" + path
        if params:
            url += "?" + urlencode(params)
        result = self.transport._request(method, url, self.transport._svc_headers, body)
        data = _try_json(result["body"])
        if method != "GET":
            return {"status": result["status"], "body": data}
        if result["status"] != 200 or not isinstance(data, dict) or data.get("resultCode") not in (None, "0000"):
            code = data.get("resultCode") if isinstance(data, dict) else None
            raise UpstreamError(f"와인셀러 조회 실패 HTTP {result['status']} (resultCode={code})")
        return data

    def status_raw(self):
        data = self.request("GET", f"devices/{self.device_id}")
        result = data.get("result", {})
        if result.get("modelName") != MODEL["Info"]["modelName"]:
            raise ModelChanged("설정된 와인셀러 모델이 추출한 모델과 다릅니다.")
        return data

    def status(self):
        data = self.status_raw()["result"]
        snap = data.get("snapshot", {})
        state = snap.get("wnState", {})
        raw = state.get("room1Temp")
        mapping = MONITORING["room1Temp_C" if state.get("tempUnit") == "CELSIUS" else "room1Temp_F"]["valueMapping"]
        label = mapping.get(str(int(raw)), {}).get("label") if isinstance(raw, (float, int)) else None
        return {"online": snap.get("online", data.get("online")), "model": data.get("modelName"),
                "target_temperature": int(label) if label and label.isdigit() else None,
                "temperature_unit": state.get("tempUnit"), "temperature_index": raw,
                "room_status": state.get("room1Status"), "door": state.get("atLeastOneDoorOpen"),
                "brightness": state.get("lightStatusV2"), "light_schedule": state.get("lightSchedule"),
                "display_lock": state.get("displayLock"), "buzzer": state.get("buzzerSoundOnOff"),
                "door_alarm_sound": state.get("doorAlarmSound"),
                "door_alarm_seconds": state.get("doorOpenAlarmTime"), "timestamp": snap.get("timestamp")}

    def model(self):
        return MODEL

    def check_model(self):
        self.transport.discover()
        info = self.transport._devices.get(self.device_id)
        if not info:
            raise UpstreamError("대시보드에서 와인셀러 모델 정보를 찾지 못했습니다.")
        expected = MODEL['Info']
        if info.get('modelName') != expected['modelName'] or not info.get('modelJsonUri'):
            raise ModelChanged("와인셀러 모델 정보가 변경됐습니다.")
        # Dashboard modelJsonVer (e.g. 0.4) is not Info.version (e.g. 1.04).
        # Fetch the signed public definition without sending LG API credentials.
        response = self.transport._fetch('GET', info['modelJsonUri'], {})
        definition = _try_json(response['body'])
        if response['status'] != 200 or not isinstance(definition, dict):
            raise UpstreamError("와인셀러 모델 정의를 확인하지 못했습니다.")
        if definition != MODEL:
            raise ModelChanged("와인셀러 모델 정의가 검증된 추출본과 다릅니다.")
        self.status_raw()
        return {'checked': True, 'model': expected['modelName'], 'version': expected['version'], 'definition': 'bundled'}

    def control(self, values):
        # Model supplies shared features too; expose this unit's actual controls only.
        allowed = {"room1Temp": list(TEMPERATURES.values()), "tempUnit": ["CELSIUS", "FAHRENHEIT"],
                   "lightStatusV2": BRIGHTNESS, "doorOpenAlarmTime": ALARM_TIMES,
                   "buzzerSoundOnOff": ["ON", "OFF"],
                   "doorAlarmSound": ["DEFAULT", "SOUND1", "SOUND2", "SOUND3", "SOUND4"]}
        if not values or any(k not in allowed or isinstance(v, bool) or v not in allowed[k] for k, v in values.items()):
            raise ValueError("와인셀러 제어 항목 또는 값이 모델 범위에 맞지 않습니다.")
        if "lightStatusV2" in values:
            if len(values) != 1:
                raise ValueError("조명 제어는 다른 설정과 분리해 요청하세요.")
            return self.light(values["lightStatusV2"])
        # The web always pairs temperature index with the active unit.
        if ("room1Temp" in values) != ("tempUnit" in values):
            raise ValueError("room1Temp와 tempUnit을 함께 지정하세요.")
        current = self.status_raw()  # confirm target model before a physical command
        if "tempUnit" in values and values["tempUnit"] != current["result"]["snapshot"]["wnState"].get("tempUnit"):
            raise ValueError("tempUnit은 현재 기기의 온도 단위와 같아야 합니다.")
        body = {"ctrlKey": "basicCtrl", "command": "Set", "dataKey": None, "dataValue": None,
                "dataSetList": {"wnState": values}, "dataGetList": None}
        return self.request("POST", f"devices/{self.device_id}/control-sync", body=body)

    def light(self, brightness):
        if isinstance(brightness, bool) or brightness not in BRIGHTNESS:
            raise ValueError("조명 밝기는 0~100%, 10% 단위여야 합니다.")
        self.status_raw()
        current = self.light_schedule()["result"]
        # Upgrade 105-400 controls illumination through cloud light schedules.
        # An empty item list changes the mode, retaining saved schedule entries.
        return self.set_light_schedule({"mode": "ALWAYS_ON" if brightness else "OFF",
            "brightness": str(brightness or current.get("brightness", 30)), "item": []})

    def temperature(self, celsius):
        if isinstance(celsius, bool) or celsius not in TEMPERATURES:
            raise ValueError("설정 온도는 5~18°C 정수여야 합니다.")
        state = self.status_raw()["result"]["snapshot"]["wnState"]
        if state.get("tempUnit") != "CELSIUS":
            raise ValueError("현재 기기 온도 단위가 섭씨가 아닙니다. raw 제어와 모델 매핑을 사용하세요.")
        return self.control({"room1Temp": TEMPERATURES[celsius], "tempUnit": "CELSIUS"})

    def energy(self, params):
        return self.request("GET", f"fridge/{self.device_id}/energy-history", params)

    def door_history(self, params):
        return self.request("GET", f"fridge/{self.device_id}/door-open-history", params)

    def firmware(self):
        return self.request("GET", f"devices/{self.device_id}/firmware", {"checkModemUpdate": "N"})

    def light_schedule(self):
        return self.request("GET", f"devices/{self.device_id}/time-setting-mode",
                            {"functionType": "lightScheduleSetting"})

    def set_light_schedule(self, data):
        data = dict(data)
        if data.get("mode") == "CUSTOM":
            data.setdefault("maxCount", "5")
        return self.request("PUT", f"devices/{self.device_id}/time-setting-mode",
                            {"functionType": "lightScheduleSetting"},
                            dict(data, functionType="lightScheduleSetting"))

    def delete_light_schedule(self, items):
        return self.request("POST", f"devices/{self.device_id}/time-setting-mode/delete",
                            body={"functionType": "lightScheduleSetting", "mode": "CUSTOM", "item": items})

    def wines(self):
        return self.request("GET", f"fridge/{self.device_id}/wine")

    def save_wines(self, data):
        return self.request("POST", f"fridge/{self.device_id}/wine", body=dict(data, deviceId=self.device_id))

    def delete_wines(self, data):
        return self.request("POST", f"fridge/{self.device_id}/wine-delete", body=dict(data, deviceId=self.device_id))

    def notifications(self):
        return self.request("GET", "users/push/config", {"deviceId": self.device_id})

    def set_notifications(self, enabled):
        data = self.notifications().get("result")
        # Preserve other notification groups exactly as returned by LG.
        items = data if isinstance(data, list) else [data]
        target = next((item for item in items if isinstance(item, dict) and item.get("deviceId") == self.device_id), None)
        if target is None:
            raise UpstreamError("와인셀러 알림 설정 형식을 확인하지 못했습니다.")
        rejects = target.get("rejectList", [])
        entry = next((v for v in rejects if v.get("groupCode") == "10501"), None)
        if entry is None:
            rejects.append({"groupCode": "10501", "rejectYn": "N" if enabled else "Y"})
        else:
            entry["rejectYn"] = "N" if enabled else "Y"
        return self.request("PUT", "users/push/config", body=[{"deviceId": self.device_id, "rejectList": rejects}])
