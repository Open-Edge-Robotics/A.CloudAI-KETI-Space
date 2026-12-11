import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

"""
[1단계] 크롬을 '디버깅 모드'로 띄운다 (자동화 플래그 없음 → 탐지 안 됨)
- 이 창에서 ThinQ(my.lgthinq.com)에 로그인만 해두면 된다. 상세 화면까지 갈 필요 없음.
- 이 창은 계속 열어둔다. backend/devices/shoecare.py 가 여기에 붙어서 동작한다.
- 평소 쓰는 크롬과 섞이지 않도록 전용 프로필 폴더를 쓴다(로그인 1회 필요).
"""
import subprocess
from pathlib import Path

from backend.devices.shoecare import CDP_PORT, PROFILE, find_chrome

PORT = CDP_PORT
args = [
    find_chrome(),
    "--remote-debugging-address=127.0.0.1",
    f"--remote-debugging-port={PORT}",
    f"--user-data-dir={PROFILE}",
    "https://my.lgthinq.com/",
]
print("크롬을 디버깅 모드로 실행합니다 (포트 %d)." % PORT)
print("이 창에서 ThinQ 로그인만 해두세요(상세 화면까지 갈 필요 없음).")
print("크롬은 계속 열어두세요. 닫으면 연결이 끊깁니다.\n")
with (Path(__file__).resolve().parents[1] / "chrome.log").open("a") as log:
    browser = subprocess.Popen(args, stdout=log, stderr=log, start_new_session=True)
print("실행됨. 로그인 후 다른 터미널에서  python -m backend.devices.shoecare status  를 실행하세요.")
browser.wait()
