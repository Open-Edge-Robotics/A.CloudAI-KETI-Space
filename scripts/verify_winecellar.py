"""Live WineCellar verification. Explicit --execute required; restores changes."""
import argparse
import json
import sys
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.devices.winecellar import ALARM_TIMES, BRIGHTNESS

parser = argparse.ArgumentParser()
parser.add_argument("--execute", action="store_true")
parser.add_argument("--phase", choices=["settings", "schedule", "wines", "timed"], required=True)
args = parser.parse_args()
if not args.execute:
    parser.error("--execute is required for actual device changes")

REPORT = ROOT / "reports/winecellar-controls.json"
events = json.loads(REPORT.read_text()) if REPORT.exists() else []
client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=190,
                     headers={"X-API-Key": dotenv_values(ROOT / ".env")["SHOECARE_API_KEY"]})


def record(name, **data):
    events.append({"at": datetime.now(timezone.utc).isoformat(), "phase": args.phase,
                   "name": name, **data})
    REPORT.write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n")
    print(name, json.dumps(data, ensure_ascii=False), flush=True)


def api(method, path, body=None):
    response = client.request(method, "/winecellar/" + path, json=body)
    data = response.json()
    if method != "GET":
        record(method + " " + path, request=body, http_status=response.status_code, response=data)
    response.raise_for_status()
    return data


def state():
    return api("GET", "status/raw")["result"]["snapshot"]["wnState"]


def await_state(values, seconds=25):
    end = time.monotonic() + seconds
    while True:
        current = state()
        if all(current.get(k) == v for k, v in values.items()):
            record("state confirmed", expected=values, observed={k: current.get(k) for k in values})
            return current
        if time.monotonic() >= end:
            record("state NOT confirmed", expected=values, observed={k: current.get(k) for k in values})
            raise RuntimeError("state not observed")
        time.sleep(2)


baseline = {"state": state(), "schedule": api("GET", "light-schedule")["result"],
            "notifications": api("GET", "notifications")["result"],
            "wines": api("GET", "wines")["result"]}
# Contains original user records: keep baseline outside public reports.
baseline_path = Path("/tmp/winecellar-baseline-" + args.phase + ".json")
baseline_path.write_text(json.dumps(baseline, ensure_ascii=False, indent=2))
baseline_path.chmod(0o600)
record("baseline saved", path=str(baseline_path),
       settings={k: baseline["state"].get(k) for k in ["room1Temp", "tempUnit", "lightStatusV2", "doorAlarmSound", "doorOpenAlarmTime", "buzzerSoundOnOff"]})


def settings():
    original = baseline["state"]
    keys = ["room1Temp", "tempUnit", "lightStatusV2", "buzzerSoundOnOff", "doorAlarmSound", "doorOpenAlarmTime"]
    test_failures = []

    def attempt(key, value, method="POST", path="control", body=None):
        try:
            api(method, path, body or {"values": {key: value}})
            await_state({key: value}, seconds=12)
        except (RuntimeError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.json().get("detail", {}).get("code") in ("COMMAND_UNCERTAIN", "RESULT_PENDING"):
                raise
            test_failures.append({"key": key, "value": value})
            record("control failed", key=key, value=value)

    try:
        # A one degree change is enough to verify the temperature command and mapping.
        if original["tempUnit"] != "CELSIUS":
            raise RuntimeError("This test expects Celsius")
        old_c = 19 - int(original["room1Temp"])
        new_c = old_c - 1 if old_c > 5 else old_c + 1
        api("PUT", "temperature", {"celsius": new_c})
        await_state({"room1Temp": 19 - new_c, "tempUnit": "CELSIUS"})
        api("POST", "control", {"values": {"room1Temp": int(original["room1Temp"]), "tempUnit": "CELSIUS"}})
        await_state({"room1Temp": original["room1Temp"]})
        for brightness in BRIGHTNESS:
            attempt("lightStatusV2", brightness, "PUT", "light", {"brightness": brightness})
        for key, values in [("buzzerSoundOnOff", ["OFF", "ON"]),
                            ("doorAlarmSound", ["SOUND1", "SOUND2", "SOUND3", "SOUND4", "DEFAULT"]),
                            ("doorOpenAlarmTime", ALARM_TIMES)]:
            for value in values:
                attempt(key, value)
        for enabled in [False, True]:
            api("PUT", "notifications", {"enabled": enabled})
            result = api("GET", "notifications")["result"]
            target = next(v for v in result if v["deviceId"] == dotenv_values(ROOT / ".env")["WINECELLAR_DEVICE_ID"])
            actual = next(v["rejectYn"] for v in target["rejectList"] if v["groupCode"] == "10501")
            assert actual == ("N" if enabled else "Y")
            record("notification confirmed", enabled=enabled)
        record("settings test results", failures=test_failures)
    finally:
        # Restore fields independently so one rejected restore doesn't skip the rest.
        failures = []
        groups = [{"room1Temp": int(original["room1Temp"]), "tempUnit": original["tempUnit"]}]
        groups += [{k: int(original[k]) if isinstance(original[k], float) else original[k]} for k in keys[2:]]
        for values in groups:
            try:
                if any(state().get(k) != v for k, v in values.items()):
                    api("POST", "control", {"values": values})
                await_state(values)
            except Exception as exc:
                failures.append(str(exc))
        target = next(v for v in baseline["notifications"] if v["deviceId"] == dotenv_values(ROOT / ".env")["WINECELLAR_DEVICE_ID"])
        enabled = next(v["rejectYn"] for v in target["rejectList"] if v["groupCode"] == "10501") == "N"
        try:
            api("PUT", "notifications", {"enabled": enabled})
            assert api("GET", "notifications")["result"] == baseline["notifications"]
        except Exception as exc:
            failures.append(str(exc))
        try:
            original_schedule = baseline["schedule"]
            api("PUT", "light-schedule", {"mode": original_schedule["mode"],
                "brightness": str(original_schedule.get("brightness", 30)),
                "item": [{k: v[k] for k in ("scheduleId", "startTime", "endTime", "useYn")}
                         | {"brightness": int(v["brightness"])} for v in original_schedule.get("item", [])]})
            assert api("GET", "light-schedule")["result"]["mode"] == original_schedule["mode"]
        except Exception as exc:
            failures.append(str(exc))
        record("settings restored", success=not failures, failures=failures)
        if failures:
            raise RuntimeError("restore failed")
    if test_failures:
        raise RuntimeError("Some settings were not observed; inspect report")


def schedule():
    original = baseline["schedule"]
    previous_ids = {v["scheduleId"] for v in original.get("item", [])}
    created_ids = set()
    if len(previous_ids) >= 5:
        raise RuntimeError("No room for a temporary schedule")
    try:
        api("PUT", "light-schedule", {"mode": "ALWAYS_ON", "brightness": "30", "item": []})
        live = api("GET", "light-schedule")["result"]
        assert live.get("mode") == "ALWAYS_ON" and int(live["brightness"]) == 30
        record("always-on schedule confirmed", observed=live)
        await_state({"lightSchedule": "ALWAYS_ON"})
        # A temporary window outside the current time; removed in this phase.
        item = {"startTime": "03:17", "endTime": "03:19", "brightness": 30, "useYn": "Y"}
        api("PUT", "light-schedule", {"mode": "CUSTOM", "brightness": "30", "item": [item]})
        live = api("GET", "light-schedule")["result"]
        new = [v for v in live.get("item", []) if v["scheduleId"] not in previous_ids]
        created_ids.update(v["scheduleId"] for v in new)
        assert len(new) == 1 and new[0]["startTime"] == "03:17" and new[0]["useYn"] == "Y"
        record("schedule creation confirmed", observed=new)
        # Test the public light endpoint while a saved schedule exists.
        for brightness in BRIGHTNESS:
            api("PUT", "light", {"brightness": brightness})
            configured = api("GET", "light-schedule")["result"]
            assert configured["mode"] == ("ALWAYS_ON" if brightness else "OFF")
            assert any(v["scheduleId"] in created_ids for v in configured.get("item", []))
            if brightness:
                assert int(configured["brightness"]) == brightness
            await_state({"lightStatusV2": brightness})
        api("POST", "control", {"values": {"lightStatusV2": 40}})
        await_state({"lightStatusV2": 40})
        item = {k: new[0][k] for k in ("scheduleId", "startTime", "endTime", "useYn")}
        item.update(brightness=40, endTime="03:20")
        api("PUT", "light-schedule", {"mode": "CUSTOM", "brightness": "40", "item": [item]})
        live = api("GET", "light-schedule")["result"]
        updated = next(v for v in live["item"] if v["scheduleId"] == item["scheduleId"])
        assert int(updated["brightness"]) == 40 and updated["endTime"] == "03:20"
        record("schedule update confirmed", observed=updated)
        api("POST", "light-schedule/delete", {"item": [{"scheduleId": v} for v in created_ids]})
        live = api("GET", "light-schedule")["result"]
        assert not any(v["scheduleId"] in created_ids for v in live.get("item", []))
        record("schedule deletion confirmed")
    finally:
        live = api("GET", "light-schedule")["result"]
        # Catch a committed request whose response was lost; only remove new IDs.
        extras = [v for v in live.get("item", []) if v["scheduleId"] not in previous_ids
                  and v.get("startTime") == "03:17"]
        if extras:
            api("POST", "light-schedule/delete", {"item": [{"scheduleId": v["scheduleId"]} for v in extras]})
        api("PUT", "light-schedule", {"mode": original["mode"],
            "brightness": str(original.get("brightness", 30)), "item": original.get("item", [])})
        live = api("GET", "light-schedule")["result"]
        assert live["mode"] == original["mode"]
        assert live.get("item", []) == original.get("item", [])
        await_state({"lightSchedule": original["mode"]})
        record("schedule restored", observed=live, original=original)


def wines():
    marker = "API_TEST_" + uuid.uuid4().hex[:12]
    original = baseline["wines"].get("item", [])
    old_ids = {v["wineId"] for v in original}
    # Fields and defaults taken from the web's manual wine form.
    item = {"wineName": marker, "imageUrl": "", "priceAverage": 0, "priceMax": 0,
            "priceMin": 0, "avgCritic": 0, "ratingAvg": 0, "ratingCount": 0,
            "wineStyles": "Red", "foodPairing": "-", "regionName": "-", "grapeName": "-",
            "vintage": "-", "producerCountry": "France", "producerName": "-", "volume": "",
            "position": "@WN_ROOM_WINE_ONLY_W", "saveDate": datetime.now().date().isoformat(),
            "wineCount": 1, "isEmpty": "N", "isOpen": "N", "myRating": 0,
            "tastingNote": "Temporary API verification; delete after test", "myPrice": 0, "inputType": "M"}
    created_ids = set()
    try:
        api("POST", "wines", item)
        live = api("GET", "wines")["result"].get("item", [])
        new = [v for v in live if v.get("wineName") == marker and v["wineId"] not in old_ids]
        created_ids.update(v["wineId"] for v in new)
        assert len(new) == 1
        record("wine creation confirmed", temporary_id=new[0]["wineId"], marker=marker)
        updated = dict(new[0], wineCount=2, myRating=4, tastingNote="Updated temporary API verification")
        api("POST", "wines", updated)
        live = api("GET", "wines")["result"].get("item", [])
        value = next(v for v in live if v["wineId"] == updated["wineId"])
        assert value["wineCount"] == 2 and value["myRating"] == 4 and value["tastingNote"] == updated["tastingNote"]
        record("wine update confirmed", temporary_id=value["wineId"], count=value["wineCount"], rating=value["myRating"])
        api("POST", "wines/delete", {"item": [{"wineId": v} for v in created_ids]})
        live = api("GET", "wines")["result"].get("item", [])
        assert not any(v["wineId"] in created_ids for v in live)
        record("wine deletion confirmed")
    finally:
        live = api("GET", "wines")["result"].get("item", [])
        extras = [v for v in live if v["wineId"] not in old_ids and v.get("wineName") == marker]
        if extras:
            api("POST", "wines/delete", {"item": [{"wineId": v["wineId"]} for v in extras]})
        live = api("GET", "wines")["result"].get("item", [])
        assert sorted(live, key=lambda v: v["wineId"]) == sorted(original, key=lambda v: v["wineId"])
        record("wine list restored", success=True, count=len(live))


def timed():
    original = baseline["schedule"]
    if original.get("item"):
        raise RuntimeError("Timed verification requires no existing schedules")
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    start = now.replace(second=0, microsecond=0) + timedelta(minutes=2 if now.second > 40 else 1)
    end = start + timedelta(minutes=1)
    start_text, end_text = start.strftime("%H:%M"), end.strftime("%H:%M")
    created_ids = set()
    try:
        # Also verify the generic control route dispatches through upgraded lighting.
        api("POST", "control", {"values": {"lightStatusV2": 40}})
        await_state({"lightStatusV2": 40, "lightSchedule": "ALWAYS_ON"})
        api("PUT", "light-schedule", {"mode": "CUSTOM", "brightness": "40", "item": [
            {"startTime": start_text, "endTime": end_text, "brightness": 40, "useYn": "Y"}]})
        live = api("GET", "light-schedule")["result"]
        created_ids.update(v["scheduleId"] for v in live.get("item", [])
                           if v["startTime"] == start_text and v["endTime"] == end_text)
        assert len(created_ids) == 1
        await_state({"lightSchedule": "CUSTOM", "lightStatusV2": 0})
        record("timed schedule armed", start=start.isoformat(), end=end.isoformat())
        seen_on = False
        last = None
        deadline = end + timedelta(seconds=45)
        while datetime.now(ZoneInfo("Asia/Seoul")) < deadline:
            current = state()
            value = current.get("lightStatusV2")
            if value != last:
                record("timed brightness observed", brightness=value)
                last = value
            if value == 40 and datetime.now(ZoneInfo("Asia/Seoul")) >= start:
                seen_on = True
            if seen_on and value == 0 and datetime.now(ZoneInfo("Asia/Seoul")) >= end:
                record("timed schedule start and end confirmed", success=True)
                break
            time.sleep(4)
        else:
            record("timed schedule NOT confirmed", start_observed=seen_on)
            raise RuntimeError("Scheduled transition did not occur before timeout")
    finally:
        live = api("GET", "light-schedule")["result"]
        extras = [v for v in live.get("item", []) if v["scheduleId"] in created_ids
                  or (v["startTime"] == start_text and v["endTime"] == end_text)]
        if extras:
            api("POST", "light-schedule/delete", {"item": [{"scheduleId": v["scheduleId"]} for v in extras]})
        api("PUT", "light-schedule", {"mode": original["mode"],
            "brightness": str(original.get("brightness", 30)), "item": []})
        live = api("GET", "light-schedule")["result"]
        assert live.get("item", []) == [] and live["mode"] == original["mode"]
        await_state({"lightSchedule": original["mode"], "lightStatusV2": 0})
        record("timed schedule restored", success=True)


try:
    {"settings": settings, "schedule": schedule, "wines": wines, "timed": timed}[args.phase]()
    record("phase passed")
finally:
    client.close()
