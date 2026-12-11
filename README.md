# KETI Space

LG 슈케어·와인셀러를 연결하고 공간의 요청과 로봇 명령을 처리하는 FastAPI 서버와 React 웹 앱입니다. 무드메이트와 스탠바이미는 같은 화면·입력·메뉴를 양방향으로 공유합니다. 두 디스플레이 자체는 대시보드의 프론트엔드 목업 카드로 표시합니다.

## 화면 구성

메뉴에서 **대시보드**, **기기 제어**, **컨시어지**, **로봇 요청** 화면을 전환합니다. 화면 이동·기기 선택·메뉴 표시 여부는 서버에 저장되어 두 디스플레이가 양방향으로 공유하고, 새 접속·새로고침·서버 재시작 후에도 복구됩니다. 앱 화면과 `/api/v1` API는 웹 로그인 사용자만 사용할 수 있습니다.

## 컨시어지 요청과 수신

**컨시어지** 탭에서 물·수건·도움 요청을 보냅니다. 직원용 수신 화면 `/concierge-client`는 새 요청과 확인 결과를 WebSocket으로 실시간 전달받고, 미확인 요청이 있으면 **알림음 켜기**를 한 번 누른 뒤 8초마다 알림음을 반복합니다. **요청 확인**을 누르면 해당 요청이 모든 수신 화면의 미확인 목록에서 사라집니다. 요청은 서버 DB에 저장되어 새로고침·재시작 후에도 보존됩니다. 알림음은 브라우저 정책상 수신 화면을 새로 열거나 새로고침할 때 다시 켜야 합니다.

## 로봇(RoboClaw) 명령 탭

메뉴의 **로봇 요청** 탭에서 RoboClaw 로봇에 자연어 명령을 보내고 응답을 받습니다. 다수의 로봇 중 명령을 보낼 로봇을 선택할 수 있습니다. 서버가 각 로봇의 RoboClaw HTTP 채널(`/health`, `/status`, `/task`)을 프록시하며, 로봇별 토큰은 서버 `.env`에만 두고 브라우저에는 노출하지 않습니다. 웹 로그인 사용자만 명령을 보낼 수 있습니다.

로봇 구성은 `.env`의 `ROBOTS_JSON`(JSON 목록: `id`, `name`, `url`, `readonly_token`, `control_token`)으로 지정합니다. 형식은 `.env.example`의 예시를 참고하세요. 로봇 쪽 RoboClaw는 `RC_HTTP_HOST=0.0.0.0`로 바인드하고 `RC_HTTP_ALLOWED_CIDRS_JSON`에 서버 IP를, `RC_HTTP_CONTROL_TOKEN`을 `.env`의 해당 로봇 `control_token`과 일치시켜야 합니다(로봇 설정 문서: RoboClaw `docs/HTTP_API.md`). 설정이 없으면 탭에 등록된 로봇이 없다고 표시하고, 서버가 로봇에 연결하지 못하면 해당 로봇이 연결 안 됨으로 표시됩니다. 명령은 로봇 이동 등으로 수 분이 걸릴 수 있으므로 실행 중 표시와 함께 응답을 기다립니다.

명령 응답은 마크다운으로 표시합니다. 스킬 결과에 사진·지도 이미지(`image_base64`)가 포함되면 서버가 `data/robot_images/`에 저장하고 응답·화면 공유 상태에는 이미지 ID만 남겨 말풍선 아래에 표시합니다. 원본 base64를 공유 상태에 직접 싣지 않으므로 동기화 부담이 없고, 이미지 파일이 부담이 되면 저장을 중단하는 것으로 끌 수 있습니다.

전체 문서 목록은 [docs/README.md](docs/README.md)를 참고하세요.

## Docker 배포와 Cloudflare Tunnel

Ubuntu에서 Docker Engine과 Compose **2.30 이상**을 사용합니다. React 빌드와 Python/Playwright Chromium 설치를 다단계 Dockerfile에서 수행하고, 기존 단일 프로세스 FastAPI가 웹 화면·API·WebSocket을 모두 제공합니다. 호스트의 Python/Node/Chrome 설치는 필요하지 않습니다. 내부 포트는 8000이며 기본 Compose는 호스트에 포트를 게시하지 않습니다. 호스트 네트워크, Docker 소켓, 내부 디렉터리는 마운트하지 않습니다.

Quick Tunnel 주소는 `docker compose --profile public logs --tail=100 cloudflared`에서 확인합니다.
Tunnel을 재시작하면 주소가 바뀔 수 있습니다.
앱만 업데이트할 때는 `docker compose up -d --build --no-deps app`을 사용하면 Tunnel 컨테이너를 유지합니다.
외부 공개를 중단하려면 `docker compose --profile public rm --stop --force cloudflared`를 실행합니다.

### 구성과 로컬 검증

기존 `.env`가 없는 경우에만 아래처럼 생성하고 실제 설정을 입력합니다.

```bash
cp -n .env.example .env
chmod 600 .env
docker compose config --quiet
docker compose build
```

`SHOECARE_DEVICE_ID`, `SHOECARE_API_KEY`, LG 계정과 필요한 와인셀러 ID를 설정합니다. 웹 접속용 `WEB_PASSWORD`(12자 이상)와 `WEB_SESSION_SECRET`(32자 이상)도 필수입니다. LG 계정 비밀번호와 웹 접속 비밀번호는 별개입니다. 서명 키는 `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`로 생성해 `.env`에 보관하고 재배포 때도 유지하세요. 인증 설정이 없으면 운영 서버는 시작되지 않습니다.

Compose는 `env_file`의 `format: raw`를 사용하므로 Docker용 `.env` 값에는 **바깥 따옴표 없이** 비밀번호를 그대로 적습니다(`$`, `#`도 값 그대로 전달). 기존 Python 실행용 따옴표가 있다면 Docker 사용 전에 제거하세요. 비밀값을 출력할 수 있는 `docker compose config`는 `--quiet` 없이 공유하지 마세요. `.env`는 실행 시에만 주입되며 이미지·Git에는 포함되지 않습니다. `.env` 변경 후에는 `restart` 대신 `up -d --force-recreate app`으로 반영합니다.

```bash
# Tunnel 없이 서버 loopback으로만 게시
docker compose -f compose.yaml -f compose.local.yaml up -d app
docker compose ps
curl --fail http://127.0.0.1:8000/health
# 서버 브라우저: http://127.0.0.1:8000/control
```

원격 PC에서는 기존 SSH 접속 옵션에 `-L 18000:127.0.0.1:8000`을 추가하고 `http://127.0.0.1:18000/control`로 확인합니다. 포트 충돌 시 `LOCAL_PORT=18000 docker compose -f compose.yaml -f compose.local.yaml up -d app`을 사용합니다. 이 구성도 시작 시 LG 로그인과 기기 상태 조회를 시도하므로 실계정 검증은 실제 기기로 진행하세요. `/health`는 HTTP 서버 생존 여부이며 LG 연결 성공을 의미하지 않습니다. UI의 연결 상태를 별도로 확인합니다.

### HTTPS Quick Tunnel

**아래 명령은 실행 즉시 인터넷에 공개합니다.** UI·정적 파일·`/api/v1` HTTP·WebSocket은 서버의 비밀번호 인증으로 보호합니다. 로그인한 사용자는 기기를 제어할 수 있습니다. Quick Tunnel URL 자체는 접근 제어 수단이 아닙니다. 기존 `/shoecare/`, `/winecellar/` REST 자동화는 별도의 `X-API-Key` 인증을 유지합니다. `/health`는 생존 여부만 공개합니다.

```bash
# 로컬 검증용 포트 매핑을 제거하기 위해 앱 재생성
docker compose up -d --force-recreate app
# 이 명령부터 공개됨
docker compose --profile public up -d cloudflared
docker compose logs --tail=100 cloudflared
```

로그의 `https://....trycloudflare.com` 주소 뒤에 `/control`을 붙여 접속합니다. Cloudflare가 HTTPS/WSS를 처리하고 Tunnel은 Docker 서비스 이름 `http://app:8000`으로 전달합니다. 추가 NAT 포워딩이나 인바운드 방화벽 개방은 필요하지 않습니다. TCP 7844 아웃바운드와 DNS/HTTPS 통신을 허용해야 합니다(HTTP/2 사용). 호스트에 설치된 `cloudflared`는 이 구성에서 필요하지 않으며 기존 Quick Tunnel 프로세스와 중복 실행하지 마세요.

Quick Tunnel은 임시 URL이며 재생성·재시작 시 URL이 바뀔 수 있고 가용성 보장이 없습니다. [Cloudflare Quick Tunnel 공식 문서](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)를 참고하세요. 기본 `cloudflared:latest` 대신 검증한 버전/다이제스트를 `.env`의 `CLOUDFLARED_IMAGE`에 지정해 고정할 수 있습니다.

앱만 업데이트할 때는 `docker compose up -d --build --no-deps app`을 사용합니다. Tunnel 컨테이너를 재시작하지 않으므로 보통 기존 주소가 유지됩니다(앱 재시작 중에는 잠시 연결 오류가 날 수 있습니다). `down`이나 `cloudflared` 재생성·재시작은 주소 변경을 유발할 수 있습니다. Docker 자동 재시작도 주소를 보장하지 않습니다. 주소가 바뀌면 다른 사이트로 인식하므로 새 주소에서 다시 로그인해야 합니다.

### 웹 접속 비밀번호와 로그인 유지

최초 접속 시 서버가 `/auth/login`으로 보내며 기존 앱 HTML·JavaScript·기기 데이터는 인증 전 제공하지 않습니다. 비밀번호가 맞으면 `HttpOnly`, `SameSite=Lax` 쿠키를 발급하고 HTTPS 배포에서는 `Secure`를 적용합니다. 다른 사이트나 채팅의 링크로 재접속해도 최상위 페이지 이동에는 쿠키가 전달되어 로그인이 유지됩니다. 변경 요청과 WebSocket은 별도로 같은 Origin을 검증합니다. 유효기간은 365일이며 인증된 HTTP 요청 때마다 갱신됩니다. 앱을 계속 열어 놓은 경우에도 매시간 세션을 갱신합니다. 동일한 비밀번호·서명 키와 같은 주소를 유지하면 서버·컨테이너 재시작 후에도 다시 입력할 필요가 없습니다. 쿠키 삭제, 시크릿 모드, 다른 브라우저·주소에서는 재입력이 필요합니다.

메뉴 아래 **로그아웃**은 이 브라우저의 로그인 쿠키를 삭제합니다. 모든 브라우저의 인증을 해제하려면 `.env`의 `WEB_PASSWORD` 또는 `WEB_SESSION_SECRET`을 변경한 뒤 앱을 재생성하세요. 쿠키는 서명된 방식이므로 개별 세션을 서버 목록에서 회수하지는 않습니다. 유출된 쿠키까지 무효화하려면 반드시 비밀번호/서명 키를 교체해야 합니다. 인증된 페이지는 `Cache-Control: no-store`로 응답합니다. Cloudflare에 별도 Cache Everything 규칙을 적용하지 마세요.

로그인 실패는 서버 전체에서 1분에 10회로 제한합니다(프로세스 재시작 시 제한 초기화). 로그인과 쿠키 기반 변경 요청·WebSocket은 같은 Origin에서만 허용합니다. 기존 REST API는 로그인과 별개로 `X-API-Key`가 계속 필요합니다. 브라우저 로그인 쿠키만으로 기존 REST 키 검증을 우회하지 않습니다.

`compose.yaml`은 HTTPS용 Secure 쿠키를 강제하며 `compose.local.yaml`만 loopback HTTP 검증을 위해 이를 해제합니다. 로컬 검증 후 외부 배포할 때는 로컬 override 없이 앱을 재생성하세요. Python 직접 실행에서도 기본은 `WEB_COOKIE_SECURE=true`이므로 HTTP 개발 환경에서는 `.env`에서만 `false`로 조정합니다. Vite 개발 서버는 개발 전용이며 운영 UI 보호는 FastAPI 정적 파일 제공 구성을 기준으로 합니다.

### 로그, 재시작, 종료와 데이터

```bash
docker compose logs -f --tail=100 app cloudflared
docker compose exec app tail -n 100 /app/chrome.log
docker compose restart app
docker compose --profile public restart cloudflared
# 외부 공개만 즉시 중단 (컨테이너도 제거해 재부팅 시 재공개 방지)
docker compose --profile public rm --stop --force cloudflared
# 전체 종료 및 컨테이너/네트워크 제거, 데이터 볼륨은 유지
docker compose --profile public down
```

두 서비스는 `unless-stopped`로 프로세스 종료·호스트 재부팅 후 자동 재시작합니다. 한 번 실행한 Tunnel은 이후 기본 프로필로 실행해도 자동 중단되지 않습니다. 외부 공개를 중단하려면 위 `rm` 또는 `down`으로 제거하세요. Docker daemon도 부팅 시 실행되도록 운영 환경에서 설정합니다. healthcheck 실패만으로 컨테이너를 자동 재시작하지는 않습니다.

표준 출력 로그는 파일당 10MB, 최대 3개로 회전합니다. Chromium 상세 로그는 컨테이너의 `/app/chrome.log`에 별도로 기록되며 재생성 시 사라집니다. 필요한 오류 부분만 보관하고 세션·계정 정보가 포함된 로그를 외부 공유하지 마세요.

`app-data`, `browser-profile` named volume이 SQLite(기기 명령·공유 화면·컨시어지 요청)와 로봇 이미지, LG 로그인 세션을 보존합니다. 기존 호스트의 `data/`, `chrome_cdp_profile/`은 자동으로 가져오지 않습니다. 새 환경에서는 다시 로그인하며, 기존 데이터가 필요하면 기존 서버를 종료하고 별도로 백업·이관하세요. 같은 프로필로 여러 서버/worker를 실행하지 마세요. `down -v`는 운영 DB와 로그인 세션까지 삭제하므로 사용하지 마세요. 백업은 앱을 중지한 상태에서 두 볼륨을 함께 보관하고 비밀정보로 취급합니다.

앱은 UID 10001로 실행하고 capability를 제거합니다. 컨테이너 호환성을 위해 Chromium 내부 sandbox는 래퍼에서 비활성화하며 Docker 격리를 사용합니다. 앱에는 LG 서비스 접속을 위한 아웃바운드가 필요합니다. Docker bridge 자체는 내부망으로의 통신을 차단하지 않으므로, 조직 정책에 맞는 목적지 제한은 호스트/네트워크 방화벽에서 별도로 적용해야 합니다.

앱의 `hostname: keti-space-app`은 Chromium 프로필의 잠금 복구를 위해 고정합니다. 컨테이너 재생성 때
호스트명이 바뀌면 기존 `SingletonLock`을 다른 컴퓨터의 실행 중인 브라우저로 판단하여
`BROWSER_START_FAILED`가 발생할 수 있습니다. 고정 호스트명에서는 이전 프로세스의 잠금을 자동 복구합니다.
기존 배포의 다른 호스트명으로 된 잠금이 남아 있다면 앱을 중지하고 동일 프로필을 사용하는 다른 프로세스가
없는지 확인한 후 `SingletonLock`, `SingletonCookie`, `SingletonSocket`의 오래된 심볼릭 링크만 정리합니다.
로그인 프로필 전체나 데이터 볼륨은 삭제하지 마세요.

### 고정 도메인과 Named Tunnel 전환

Cloudflare 계정에서 Named Tunnel을 만들고 public hostname의 원본을 `http://app:8000`으로 지정합니다. 필요하면 먼저 Cloudflare Access의 사용자 허용 정책을 구성합니다. 토큰은 프로젝트의 `secrets/cloudflare-tunnel-token` 파일에 한 줄로 저장하고 디렉터리는 700, 파일은 600 권한으로 설정합니다. 이 경로는 Git 및 이미지에서 제외합니다. Compose secret은 로컬 파일 마운트이므로 호스트 파일 자체도 보호해야 합니다. 토큰 파일을 작성한 사용자로 `id -u`, `id -g`를 실행하고 `.env`에 각각 `TUNNEL_UID`, `TUNNEL_GID`로 입력하세요. Named Tunnel 컨테이너가 같은 UID/GID로 실행되어 600 권한의 파일을 읽습니다.

```bash
mkdir -p secrets
chmod 700 secrets
# 안전한 편집기로 secrets/cloudflare-tunnel-token 작성 후
chmod 600 secrets/cloudflare-tunnel-token
docker compose -f compose.yaml -f compose.named.yaml --profile public up -d --force-recreate cloudflared
```

토큰을 명령행이나 Compose 파일에 직접 적지 않습니다. [Cloudflare token-file 문서](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/run-parameters/)에 따른 구성입니다. Named Tunnel 운영 시에는 재생성 명령에 항상 `-f compose.named.yaml`을 포함하세요. 종료는 `docker compose -f compose.yaml -f compose.named.yaml --profile public down`입니다.

## 처음 설치

프로젝트 루트에서 실행합니다.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

기존 `.env`가 있다면 복사 명령으로 덮어쓰지 마세요. `.env`에 `LG_EMAIL`, `LG_PASSWORD`, `SHOECARE_DEVICE_ID`, `WINECELLAR_DEVICE_ID`, `SHOECARE_API_KEY`, `WEB_PASSWORD`, `WEB_SESSION_SECRET`을 설정합니다. 로봇 명령을 사용하려면 `ROBOTS_JSON`도 설정합니다. Python 직접 실행의 HTTP 로컬 검증에서는 `WEB_COOKIE_SECURE=false`로 설정합니다. Python용 dotenv에서 특수문자 때문에 따옴표를 사용했다면 Docker 전환 시에는 위 raw 형식 안내를 따르세요. API 키는 다음처럼 임의로 생성할 수 있습니다.

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Chromium/Chrome이 필요합니다. 설치된 Chrome을 사용하거나 Playwright Chromium을 설치합니다.

```bash
.venv/bin/python -m playwright install chromium
npm ci --prefix frontend
npm run --prefix frontend build
```

`.env`에 `BACKEND_FRONTEND_DIR=./frontend/dist`를 지정합니다.

## 실행과 접속

```bash
.venv/bin/python scripts/run_server.py
```

기본 주소는 `0.0.0.0:8000`입니다. 서버에서는 `http://127.0.0.1:8000/control`, 같은 네트워크의 디스플레이에서는 `http://<서버-IP>:8000/control`을 엽니다.

`/dashboard`, `/control`, `/concierge`, `/robot`로 접속해도 서버에 저장된 현재 공유 화면으로 합류합니다. 화면 안에서 네 화면을 전환하며, 직원용 수신 화면은 `/concierge-client`에서 별도로 엽니다. 프론트엔드 수정 후에는 다시 빌드하고 두 브라우저를 새로고침합니다.

API 문서는 로그인 후 `/docs`에서 확인합니다. 웹 앱용 `/api/v1` HTTP·WebSocket은 로그인 쿠키로 인증합니다. 기존 `/shoecare`, `/winecellar` REST 경로에는 별도로 `X-API-Key`가 필요합니다. 키는 LG가 발급하는 값이 아니라 이 서버의 기존 REST API 접근용입니다.

## 로그인과 운영

기본 `SHOECARE_HEADLESS=true`로 브라우저 창 없이 실행합니다. 저장된 로그인 세션을 재사용하고, 인증 실패 시 재포착·자동 로그인으로 복구합니다. 자동 복구할 수 없는 로그인 절차는 연결 오류로 표시합니다. 서명된 모델 URL은 실행 중 확보합니다.

Playwright와 모든 LG 작업은 전용 스레드 하나에서 순차 처리합니다. 단일 서버 프로세스로 실행하며 같은 로그인 프로필을 중복 사용하지 않습니다. 운영 시 `--reload`나 여러 worker를 사용하지 마세요. 프로필과 운영 DB는 재시작 후에도 보존합니다.

기기 명령은 SQLite에 기록하며 재연결·새로고침 때 다시 실행하지 않습니다. 결과가 불명확하면 상태를 조회해 확인합니다. 화면 상태도 DB에 저장합니다. 서버를 종료하려면 실행 터미널에서 `Ctrl+C`를 누릅니다.

수동으로 로그인 창을 열어야 한다면 서버를 종료한 뒤 실행합니다.

```bash
.venv/bin/python scripts/run_chrome.py
```

브라우저 로그는 루트의 `chrome.log`에 생성됩니다. 로그는 실행 필수 파일이 아니며 Git에서 제외합니다.

## 개발과 테스트

프론트엔드 개발은 `npm run --prefix frontend dev`, Python 테스트는 `.venv/bin/python -m pytest`로 실행합니다. 설치와 모의 브라우저·실기기 검사 구분은 [TESTING.md](docs/TESTING.md)를 참고하세요. 상세 기능은 [FRONTEND.md](docs/FRONTEND.md), HTTP·WebSocket 계약은 [BACKEND_INTERFACE.md](docs/BACKEND_INTERFACE.md)에 있습니다.

## 폴더 구조와 Git 관리

```text
backend/             FastAPI, 기기·컨시어지·로봇 프록시·동기화 로직
  devices/           슈케어·와인셀러 ThinQ 어댑터
frontend/            React 웹 앱, 로고·폰트·라이선스
scripts/             실행·검사 도구
resources/models/    실행에 필요한 모델 정의
tests/               자동 테스트와 fixtures/
docs/                인터페이스·프론트엔드·테스트 문서
reports/             생성되는 검사 결과 (Git 제외)
data/                운영 DB·로봇 이미지 (Git 제외)
```

코드·문서·테스트·모델·`frontend/package-lock.json`·폰트와 로고는 버전 관리에 포함합니다. `.env`, 로그인 프로필, 운영 DB, 로그, 생성 보고서, 설치된 의존성과 빌드 결과는 `.gitignore`로 제외합니다. 다른 환경에서는 의존성을 설치하고 프론트엔드를 다시 빌드합니다.
