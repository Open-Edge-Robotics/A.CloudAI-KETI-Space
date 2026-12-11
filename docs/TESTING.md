# 테스트 실행 방법

명령은 프로젝트 루트에서 실행합니다. 이 문서는 실행 방법만 안내하며 과거 검증 결과는 보관하지 않습니다.

## Python 자동 테스트

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

자동 테스트는 모의 작업자와 전송 계층을 사용합니다. `test_robot.py`는 RoboClaw 프록시·`ROBOTS_JSON` 파싱·이미지 추출을, `test_concierge.py`는 요청 저장·WebSocket 전달·확인을, `test_web_auth.py`는 웹 로그인·쿠키·WebSocket 인증을 확인합니다. 실제 로봇이나 LG 기기는 사용하지 않습니다.

## 프론트엔드 빌드와 모의 브라우저 테스트

```bash
npm ci --prefix frontend
npm run --prefix frontend build
npm run --prefix frontend preview -- --port 4173
```

preview를 켜 두고 별도 터미널에서 실행합니다.

```bash
.venv/bin/python scripts/verify_frontend.py
.venv/bin/python scripts/verify_control_workspace.py
.venv/bin/python scripts/verify_screen_mirroring.py
```

앞의 두 스크립트는 API와 WebSocket을 가로채 모의 처리합니다. 미러링 스크립트는 별도의 임시 FastAPI 서버와 DB를 만들고 실제 HTTP·WebSocket에 가짜 LG 작업자를 연결합니다. 세 스크립트 모두 물리 기기를 조작하지 않습니다. Playwright와 로컬 Chromium이 필요합니다.

## 실행 서버의 읽기 전용 확인

실행 중인 로컬 서버와 실제 LG 연결을 사용합니다.

```bash
.venv/bin/python scripts/verify_backend.py
.venv/bin/python scripts/verify_screen_mirroring_live.py
```

백엔드 검사는 상태·모델 조회, 잘못된 입력 거부와 `state.refresh`를 확인합니다. UI 중계 검사는 화면에서 사용하지 않는 임시 키를 추가·제거합니다.


## 로그인 복구와 실기기 검사

`verify_live.py`는 실제 LG 로그인·브라우저를 사용합니다. 기존 서버를 종료한 뒤 실행하며, `--fresh-profile --expire-session`은 임시 프로필에서 로그인과 모의 인증 만료 후 복구를 확인합니다.

`verify_controls.py`, `run_control_suite.py`, `verify_winecellar.py`는 실제 기기 설정을 변경하거나 운전할 수 있습니다. 각 스크립트의 `--help`와 실행 옵션을 확인하고 필요한 검사만 명시적으로 실행하세요. 화면 테스트와 구분해 사용합니다.

## 산출물

실행 결과와 캡처는 `reports/`에 생성하며 Git에서 제외합니다. 실행하지 않은 검사의 결과 파일은 존재하지 않을 수 있습니다. 실행에 필요한 모델 JSON은 `resources/models/`에 있으며 산출물 정리 대상이 아닙니다.
