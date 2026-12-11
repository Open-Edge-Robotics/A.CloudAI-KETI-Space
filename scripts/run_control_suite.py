"""이미 허용된 실제 제어 검증을 단계별로 순차 실행한다."""
import subprocess
import sys
import argparse
from pathlib import Path

import httpx
from dotenv import dotenv_values

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("phases", nargs="*", default=["bottom", "dual", "reservation", "extras", "course-starts"])
args = parser.parse_args()
failed = []
values = dotenv_values(root / ".env")
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=190,
                  headers={"X-API-Key": values["SHOECARE_API_KEY"]}) as client:
    for phase in args.phases:
        response = client.get("/shoecare/status/raw")
        response.raise_for_status()
        snapshot = response.json()["result"]["snapshot"]
        state = snapshot["shoeStyler"]
        if (not snapshot.get("online") or state.get("error") != "NONE"
                or state.get("currentState") not in ("POWEROFF", "INITIAL", "END")):
            raise RuntimeError("기기 상태가 다음 단계 실행 조건과 다릅니다. 자동 진행을 중단합니다.")
        print(f"=== phase: {phase} ===", flush=True)
        result = subprocess.run([sys.executable, "-u", str(root / "scripts/verify_controls.py"),
                                 "--execute", "--empty-confirmed", "--phase", phase], cwd=root)
        print(f"=== phase {phase} exit: {result.returncode} ===", flush=True)
        if result.returncode:
            failed.append(phase)
if failed:
    print("추가 확인이 필요한 단계:", ", ".join(failed), flush=True)
    raise SystemExit(1)
