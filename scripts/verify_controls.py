"""사용자가 허용한 슈케어의 실제 제어 검증. 빈 기기 사용을 권장한다."""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--execute", action="store_true")
parser.add_argument("--empty-confirmed", action="store_true")
parser.add_argument("--operation-confirmed", action="store_true",
                    help="신발이 들어 있어도 사용자가 짧은 시간 건조 운전을 명시적으로 허용한 경우")
parser.add_argument("--selection-only", action="store_true", help="courses 단계에서 운전 시작 없이 설정만 검증")
parser.add_argument("--phase", choices=("smoke", "settings", "courses", "course-starts", "converted", "steam", "operations", "reservation", "reservation-stop", "extras", "bottom", "dual", "presentation"), required=True)
args = parser.parse_args()
if not args.execute or not (args.empty_confirmed or args.operation_confirmed):
    parser.error("실제 기기 제어: --execute와 --empty-confirmed 또는 --operation-confirmed가 필요합니다.")
if args.selection_only and args.phase != "courses":
    parser.error("--selection-only는 courses 단계에만 사용할 수 있습니다.")
configuration_only = (args.phase == "courses" and args.selection_only) or args.phase == "presentation"

values = dotenv_values(ROOT / ".env")
client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=190,
                      headers={"X-API-Key": values["SHOECARE_API_KEY"]})
report_path = ROOT / "reports/control-validation.json"
report_path.parent.mkdir(exist_ok=True)
baseline = json.loads((ROOT / "tests/fixtures/shoecare-baseline.json").read_text())["shoeStyler"]
report = json.loads(report_path.read_text()) if report_path.exists() else {"baseline": baseline, "events": []}
changed = set()
latest_state = {}


def persist(event):
    event["at"] = datetime.now(timezone.utc).isoformat()
    event["phase"] = args.phase
    event["load_condition"] = "empty_confirmed" if args.empty_confirmed else "operation_authorized_with_shoes"
    event["selection_only"] = args.selection_only
    report["events"].append(event)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in event.items() if k not in ("response", "snapshot")},
                     ensure_ascii=False), flush=True)


def snapshot(allow_unsafe=False):
    global latest_state
    response = client.get("/shoecare/status/raw")
    response.raise_for_status()
    data = response.json()["result"]["snapshot"]
    if not data.get("online"):
        raise RuntimeError("기기가 오프라인입니다.")
    state = data["shoeStyler"]
    if not allow_unsafe and state.get("error") != "NONE":
        raise RuntimeError("기기 오류가 발생해 테스트를 중단합니다.")
    latest_state = state
    return state


def perform(name, path, body=None, expected=None, predicate=None, method="POST"):
    previous = {key: latest_state.get(key) for key in (expected or {})}
    time.sleep(2)
    response = client.request(method, path, json=body)
    event = {"name": name, "request": body, "http": response.status_code, "previous": previous}
    if response.status_code != 200:
        event.update(result="rejected", detail=response.json())
        persist(event)
        # 결과가 불분명하면 다른 제어를 이어 보내지 않는다.
        if response.status_code == 504 or response.json().get("detail", {}).get("code") == "COMMAND_UNCERTAIN":
            raise RuntimeError("제어 결과가 불분명합니다. 상태 확인이 필요합니다.")
        return False
    event["response"] = response.json()
    for attempt in range(5):
        time.sleep(3 if attempt == 0 else 5)
        state = snapshot(allow_unsafe=True)
        unexpected_running = configuration_only and state.get("currentState") in ("RUNNING", "PAUSE", "KEEPING")
        if state.get("error") != "NONE" or unexpected_running:
            # 기기 오류 또는 설정 검증 중 예상하지 않은 운전은 중단한다.
            event.update(result="interrupted", observed={k: state.get(k) for k in (
                "currentState", "error", "door", "courseTop", "courseBottom")})
            persist(event)
            response = client.post("/shoecare/power", json={"on": False})
            persist({"name": "safety_power_off", "http": response.status_code,
                     "result": "safety_stop", "snapshot": snapshot(allow_unsafe=True)})
            raise RuntimeError("기기 오류 또는 예상하지 않은 운전으로 중단했습니다.")
        event["observed"] = {k: state.get(k) for k in set(expected or {}) | {
            "currentState", "courseTop", "courseBottom", "processTop", "processBottom",
            "reservation", "reserveTime", "flagStopTop", "flagStopBottom", "dualCare", "error"}}
        event["observed"]["door"] = state.get("door")
        if ((not expected or all(state.get(k) == v for k, v in expected.items()))
                and (predicate is None or predicate(state))):
            event["result"] = "verified"
            persist(event)
            return True
    event["result"] = "not_observed"
    persist(event)
    return False


def control(key, value, expected=None, predicate=None):
    changed.add(key)
    return perform(f"{key}={value}", "/shoecare/control", {"cmd": key, "value": value},
                   expected if expected is not None else {key: value}, predicate)


def require(result):
    if not result:
        raise RuntimeError("선행 제어가 검증되지 않아 후속 동작을 중단합니다.")


def prepare_dry():
    state = snapshot()
    if state["reservation"] != "OFF":
        require(control("reserveTime", "0", {"reservation": "OFF", "reserveTime": 0}))
    if state["dualCare"] != "OFF":
        require(control("dualCare", "OFF"))
    if state["courseBottom"] != "NONE":
        require(control("courseBottom", "NONE"))
    require(control("courseTop", "DRY_TIME"))
    require(control("timeDryTop", "TIMEDRY_30"))


try:
    initial = snapshot(allow_unsafe=True)
    if initial.get("error") != "NONE":
        raise RuntimeError("기기가 오류 상태이므로 운전 테스트를 시작하지 않습니다.")
    if initial["currentState"] not in ("POWEROFF", "INITIAL", "END"):
        raise RuntimeError("진행 중인 기기가 있어 제어 테스트를 시작하지 않습니다.")
    if initial["childLock"] != "OFF":
        raise RuntimeError("잠금이 켜져 있어 제어 테스트를 시작하지 않습니다.")
    require(perform("power_on", "/shoecare/power", {"on": True},
                    predicate=lambda s: s["currentState"] != "POWEROFF"))
    if args.phase == "smoke":
        require(control("courseTop", "DRY_TIME"))
        require(control("timeDryTop", "TIMEDRY_40"))
        control("courseBottom", "DRY_TIME")
    elif args.phase == "settings":
        variants = {
            "dualCare": ["ON", "OFF"],
            "autoKeepMode": ["ON", "OFF"],
            "autoOrderCourse": ["OFF", "ON"],
            "buzzerLevel": ["LEVEL_OFF", "LEVEL_LOW", "LEVEL_MID", "LEVEL_HIGH", "LEVEL_VERYHIGH"],
            "currentTimeDisplay": ["CURRENT_TIME_DISPLAY_ON", "CURRENT_TIME_DISPLAY_OFF"],
            "currentDisplay_12_24": ["CURRENT_DISPLAY_24", "CURRENT_DISPLAY_12"],
            "currentDateDisplay": ["CURRENT_DATE_DISPLAY_ON", "CURRENT_DATE_DISPLAY_OFF"],
            "endMelody": ["END_MELODY_1", "END_MELODY_0"],
            "initLCD": ["INIT_LCD_1", "INIT_LCD_0"],
        }
        for key, options in variants.items():
            for value in options:
                control(key, value)
            control(key, baseline[key])
    elif args.phase == "courses":
        require(control("dualCare", "OFF"))
        model = json.loads((ROOT / "resources/models/shoecare.json").read_text())
        for key in ("courseTop", "courseBottom"):
            if key == "courseBottom":
                require(control("courseTop", "DRY_TIME"))
                require(control("dualCare", "ON"))
            for course in model["enums"][key]:
                if key == "courseBottom" and course == "TUBCLEAN":
                    # 웹의 내부 살균은 듀얼케어를 끈 조건에서 상단 명령으로 실행한다.
                    continue
                selected = control(key, course)
                if not args.selection_only and key == "courseTop" and course != "NONE" and selected:
                    started = perform(f"course_start_{course}", "/shoecare/start", expected={"currentState": "RUNNING"})
                    if started:
                        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
                        require(control("flagStopTop", "ON", {},
                                        lambda s: s["flagStopTop"] == "ON" or s["currentState"] in ("INITIAL", "END")))
            control(key, baseline[key])
        for key in ("timeDryTop", "timeDryBottom"):
            control("courseTop" if key.endswith("Top") else "courseBottom", "DRY_TIME")
            for value in model["enums"][key]:
                control(key, value)
    elif args.phase == "operations":
        prepare_dry()
        require(perform("start", "/shoecare/start", expected={"currentState": "RUNNING"}))
        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
        require(control("command", "RESUME", {"currentState": "RUNNING"}))
        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
        control("flagStopTop", "ON", {}, lambda s: s["flagStopTop"] == "ON" or s["currentState"] in ("INITIAL", "END"))
        require(perform("reset_before_bottom_off", "/shoecare/power", {"on": False}, {"currentState": "POWEROFF"}))
        require(perform("reset_before_bottom_on", "/shoecare/power", {"on": True}, {"currentState": "INITIAL"}))
        require(control("dualCare", "ON"))
        require(control("courseTop", "NONE"))
        require(control("courseBottom", "DRY_TIME"))
        require(control("timeDryBottom", "TIMEDRY_30"))
        require(perform("bottom_start", "/shoecare/start", expected={"currentState": "RUNNING"}))
        control("flagStopBottom", "ON", {}, lambda s: s["flagStopBottom"] == "ON" or s["currentState"] in ("INITIAL", "END"))
        if snapshot()["currentState"] == "RUNNING":
            require(control("command", "PAUSE", {"currentState": "PAUSE"}))
            control("flagStopBottom", "ON", {}, lambda s: s["flagStopBottom"] == "ON" or s["currentState"] in ("INITIAL", "END"))
    elif args.phase == "course-starts":
        if snapshot()["dualCare"] != "OFF":
            require(control("dualCare", "OFF"))
        model = json.loads((ROOT / "resources/models/shoecare.json").read_text())
        for course in model["enums"]["courseTop"]:
            if course == "NONE":
                continue
            if not control("courseTop", course):
                continue
            if perform(f"course_start_{course}", "/shoecare/start", expected={"currentState": "RUNNING"}):
                require(control("command", "PAUSE", {"currentState": "PAUSE"}))
                require(control("flagStopTop", "ON", {},
                                lambda s: s["flagStopTop"] == "ON" or s["currentState"] in ("INITIAL", "END")))
    elif args.phase == "reservation":
        prepare_dry()
        require(control("reserveTime", "120", {"reservation": "ON"}, lambda s: s["reserveTime"] >= 120))
        require(control("reserveTime", "0", {"reservation": "OFF", "reserveTime": 0}))
        require(control("reserveTime", "120", {"reservation": "ON"}, lambda s: s["reserveTime"] >= 120))
        require(perform("reservation_start", "/shoecare/start", expected={"currentState": "RUNNING"},
                        predicate=lambda s: s["processTop"] == "DELAY"))
        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
        require(control("flagStopTop", "ON", {}, lambda s: s["currentState"] != "RUNNING"))
        control("reserveTime", "0", {"reservation": "OFF", "reserveTime": 0})
    elif args.phase == "reservation-stop":
        prepare_dry()
        require(control("reserveTime", "120", {"reservation": "ON"}, lambda s: s["reserveTime"] >= 120))
        require(perform("reservation_armed_start", "/shoecare/start",
                        expected={"currentState": "RUNNING", "reservation": "ON"}))
        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
        require(control("flagStopTop", "ON", {}, lambda s: s["currentState"] != "RUNNING"))
        require(control("reserveTime", "0", {"reservation": "OFF", "reserveTime": 0}))
    elif args.phase == "steam":
        if snapshot()["dualCare"] != "OFF":
            require(control("dualCare", "OFF"))
        require(control("courseTop", "STYLING_STANDARD"))
        require(perform("steam_cycle_start", "/shoecare/start", expected={"currentState": "RUNNING"}))
        deadline = time.monotonic() + 900
        reached = False
        while time.monotonic() < deadline:
            state = snapshot()
            persist({"name": "steam_progress", "result": "observed", "observed": {
                k: state.get(k) for k in ("currentState", "processTop", "remainTimeTop", "error", "door")}})
            if state["processTop"] == "STEAM":
                reached = True
                persist({"name": "steam_stage_reached", "result": "verified", "snapshot": state})
                break
            if state["currentState"] != "RUNNING":
                break
            time.sleep(30)
        if not reached:
            persist({"name": "steam_stage_reached", "result": "not_observed", "snapshot": snapshot()})
        if snapshot()["currentState"] == "RUNNING":
            require(control("command", "PAUSE", {"currentState": "PAUSE"}))
            require(control("flagStopTop", "ON", {}, lambda s: s["currentState"] != "RUNNING"))
    elif args.phase == "converted":
        cases = [
            ("shoeCareAutoKeepMode", "setAutoKeepMode", "autoKeepMode", "on", "autoKeepMode", "ON", "off"),
            ("displayTimeInLCD", "setDisplayTimeInLCD", "displayTimeInLCD", "on", "currentTimeDisplay", "CURRENT_TIME_DISPLAY_ON", "off"),
            ("displayTimeInLCD", "setTimeFormat", "timeFormat", "24", "currentDisplay_12_24", "CURRENT_DISPLAY_24", "12"),
            ("displayTimeInLCD", "setDateDisplay", "dateDisplay", "on", "currentDateDisplay", "CURRENT_DATE_DISPLAY_ON", "off"),
            ("shoeCareCycle", "setCourseTop", "courseTop", "TUBCLEAN", "courseTop", "TUBCLEAN", "NONE"),
        ]
        for cap, cmd, arg, value, field, expected, restore in cases:
            changed.add(field)
            perform(f"capability:{cap}.{cmd}", "/shoecare/capability", {
                "capability_id": cap, "command": cmd, "arguments": {arg: value}}, {field: expected})
            perform(f"restore_capability:{cap}.{cmd}", "/shoecare/capability", {
                "capability_id": cap, "command": cmd, "arguments": {arg: restore}}, {field: baseline[field]})
    elif args.phase == "bottom":
        require(control("dualCare", "ON"))
        require(control("courseTop", "NONE"))
        require(control("courseBottom", "DRY_TIME"))
        require(control("timeDryBottom", "TIMEDRY_30"))
        require(perform("bottom_start", "/shoecare/start", expected={"currentState": "RUNNING"}))
        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
        require(control("flagStopBottom", "ON", {}, lambda s: s["flagStopBottom"] == "ON" or s["currentState"] in ("INITIAL", "END")))
    elif args.phase == "dual":
        require(control("dualCare", "ON"))
        require(control("courseTop", "DRY_TIME"))
        require(control("courseBottom", "STYLING_SPEED"))
        require(perform("dual_start", "/shoecare/start", expected={"currentState": "RUNNING"},
                        predicate=lambda s: s["processTop"] != "NONE" and s["processBottom"] != "NONE"
                        and s["courseTop"] == "DRY_TIME" and s["courseBottom"] == "STYLING_SPEED"))
        require(control("command", "PAUSE", {"currentState": "PAUSE"}))
        require(control("flagStopTop", "ON", {"flagStopTop": "ON"}))
        require(control("flagStopBottom", "ON", {"flagStopBottom": "ON"}))
    elif args.phase in ("extras", "presentation"):
        for theme in ("INIT_LCD_2", "INIT_LCD_3", baseline["initLCD"]):
            control("initLCD", theme)
        if args.phase == "extras":
            control("keepingMode", "ON")
            control("keepingMode", "OFF")
        require(control("autoOrderCourse", "OFF"))
        original_courses = baseline["panelCrsList"]
        changed.add("panelCrsList")
        reversed_courses = list(reversed(original_courses))
        perform("course_list_reverse", "/shoecare/courses", {
            "courses": [item["courseValue"] for item in reversed_courses]},
            {"panelCrsList": reversed_courses}, method="PUT")
finally:
    # 예약을 해제하고, 실행 중이면 전원을 끈 뒤 설정을 복원한다.
    try:
        state = snapshot(allow_unsafe=True)
        if state.get("error") != "NONE":
            response = client.post("/shoecare/power", json={"on": False})
            persist({"name": "safety_power_off", "http": response.status_code,
                     "result": "safety_stop", "snapshot": snapshot(allow_unsafe=True)})
            raise RuntimeError("기기 오류로 전원을 끄고 설정 복원을 보류했습니다.")
        if state.get("reservation") != "OFF":
            control("reserveTime", "0", {"reservation": "OFF", "reserveTime": 0})
        if state["currentState"] in ("RUNNING", "PAUSE", "KEEPING"):
            perform("cleanup_power_off", "/shoecare/power", {"on": False}, {"currentState": "POWEROFF"})
            perform("cleanup_power_on", "/shoecare/power", {"on": True}, {"currentState": "INITIAL"})
        for key in ("dualCare", "courseTop", "courseBottom", "timeDryTop", "timeDryBottom",
                    "reserveTime", "autoKeepMode", "autoOrderCourse", "buzzerLevel", "currentTimeDisplay",
                    "currentDisplay_12_24", "currentDateDisplay", "endMelody", "initLCD"):
            if key in changed and key in baseline:
                value = baseline[key]
                control(key, str(int(value)) if isinstance(value, (int, float)) else value,
                        {key: value})
        if "keepingMode" in changed:
            control("keepingMode", baseline["keepingMode"])
        if "panelCrsList" in changed:
            # 자동정렬을 끈 상태에서 목록을 복원한 다음 원래 자동정렬 옵션을 복원한다.
            control("autoOrderCourse", "OFF")
            perform("restore_course_list", "/shoecare/courses", {
                "courses": [item["courseValue"] for item in baseline["panelCrsList"]]},
                {"panelCrsList": baseline["panelCrsList"]}, method="PUT")
            control("autoOrderCourse", baseline["autoOrderCourse"])
        if baseline["currentState"] == "POWEROFF":
            perform("restore_power_off", "/shoecare/power", {"on": False}, {"currentState": "POWEROFF"})
        persist({"name": "final_state", "result": "recorded", "snapshot": snapshot()})
    finally:
        client.close()
