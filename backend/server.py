"""단일 작업 스레드가 Playwright와 Chromium을 소유하는 FastAPI 서버."""
import asyncio
import fcntl
import hmac
import json
import logging
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from typing import Literal
from zoneinfo import ZoneInfo

from dotenv import dotenv_values
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from playwright.sync_api import Error as PlaywrightError

from backend.devices.shoecare import (
    CDP, CDP_PORT, DEVICE_ID, ENV_CREDENTIALS, MODEL_JSON_URL, PROFILE,
    CommandUncertain, LoginRequired, ModelChanged, ShoeCDP, UpstreamError, find_chrome,
)
from backend.devices.winecellar import WineCellar
from backend.winecellar_routes import install_winecellar_routes

from backend.paths import PROJECT_ROOT
from backend.web_auth import AuthConfig

ROOT = PROJECT_ROOT
logger = logging.getLogger("shoecare")


class ServiceError(Exception):
    def __init__(self, code, message, status=503):
        super().__init__(message)
        self.code, self.status = code, status


@dataclass
class Settings:
    device_id: str = DEVICE_ID
    winecellar_device_id: str = ""
    headless: bool = True
    api_key: str = field(default="", repr=False)
    request_timeout: float = 180
    login_cooldown: float = 60
    web_auth: AuthConfig | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls):
        secure = os.environ.get('WEB_COOKIE_SECURE', 'true').lower()
        if secure not in ('true', 'false'):
            raise ValueError('WEB_COOKIE_SECURE는 true 또는 false여야 합니다.')
        mode = os.environ.get("SHOECARE_HEADLESS", "true").lower()
        if mode not in ("true", "false"):
            raise ValueError("SHOECARE_HEADLESS는 true 또는 false여야 합니다.")
        settings = cls(
            device_id=os.environ.get("SHOECARE_DEVICE_ID", DEVICE_ID),
            winecellar_device_id=os.environ.get("WINECELLAR_DEVICE_ID", ""),
            headless=mode == "true",
            api_key=os.environ.get("SHOECARE_API_KEY", ""),
            request_timeout=float(os.environ.get("SHOECARE_REQUEST_TIMEOUT", "180")),
            login_cooldown=float(os.environ.get("SHOECARE_LOGIN_COOLDOWN", "60")),
            web_auth=AuthConfig(os.environ.get('WEB_PASSWORD', ''),
                                os.environ.get('WEB_SESSION_SECRET', ''), secure == 'true'),
        )
        if not settings.device_id or not settings.api_key:
            raise ValueError(".env의 SHOECARE_DEVICE_ID와 SHOECARE_API_KEY가 필요합니다.")
        if not 1 <= settings.request_timeout <= 600 or not 10 <= settings.login_cooldown <= 3600:
            raise ValueError("요청 제한은 1~600초, 로그인 재시도 간격은 10~3600초여야 합니다.")
        return settings


class ManagedChrome:
    def __init__(self, headless):
        self.headless = headless
        self.process = None
        self._lock_file = None

    @staticmethod
    def _version():
        try:
            with urlopen(CDP + "/json/version", timeout=1) as response:
                return json.load(response)
        except (OSError, ValueError):
            return None

    def start(self):
        if self._lock_file is None:
            profile = Path(PROFILE)
            profile.mkdir(parents=True, exist_ok=True, mode=0o700)
            lock = (profile / "shoecare-server.lock").open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lock.close()
                raise ServiceError("PROFILE_IN_USE", "다른 슈케어 서버가 실행 중입니다. --workers 1로 실행하세요.")
            self._lock_file = lock
        version = self._version()
        if version:
            running_headless = "HeadlessChrome" in version.get("User-Agent", "")
            if running_headless != self.headless:
                raise ServiceError("BROWSER_MODE_MISMATCH", "기존 Chromium 창을 종료한 뒤 재연결하세요. 실행 모드가 다릅니다.")
            return
        args = [find_chrome(), f"--remote-debugging-port={CDP_PORT}",
                "--remote-debugging-address=127.0.0.1", f"--user-data-dir={PROFILE}",
                "--no-first-run", "--no-default-browser-check"]
        if self.headless:
            args.append("--headless=new")
        args.append("about:blank")
        with (ROOT / "chrome.log").open("a") as log:
            self.process = subprocess.Popen(args, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise ServiceError("BROWSER_START_FAILED", "Chromium 실행 실패. chrome.log와 프로필 사용 여부를 확인하세요.")
            if self._version():
                return
            time.sleep(0.2)
        self.stop_process()
        raise ServiceError("BROWSER_START_FAILED", "Chromium 디버깅 포트 연결 시간이 초과됐습니다.")

    def stop_process(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None

    def close(self):
        self.stop_process()
        if self._lock_file:
            self._lock_file.close()
            self._lock_file = None


class ShoeWorker:
    def __init__(self, settings, service_factory=ShoeCDP, host=None):
        self.settings = settings
        self._factory = service_factory
        self._host = host if host is not None else ManagedChrome(settings.headless)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shoecare")
        self._svc = None
        self._guard = threading.Lock()
        self._pending = 0
        self._closed = False
        self._state = {"state": "STARTING", "headless": settings.headless,
                       "device_id": settings.device_id, "last_error": None, "checked_at": None}
        self._retry_at = 0

    def snapshot(self):
        with self._guard:
            return dict(self._state, pending=self._pending)

    def _state_update(self, state, code=None):
        with self._guard:
            self._state.update(state=state, last_error=code,
                               checked_at=datetime.now(timezone.utc).isoformat())

    def submit(self, command, *args):
        with self._guard:
            if self._closed:
                raise ServiceError("SHUTTING_DOWN", "서버가 종료 중입니다.")
            if self._pending >= 4:
                raise ServiceError("BUSY", "처리 대기 중인 요청이 있습니다.", 429)
            self._pending += 1
        future = self._executor.submit(self._invoke, command, args)
        future.add_done_callback(self._finished)
        return future

    def _finished(self, future):
        with self._guard:
            self._pending -= 1

    @staticmethod
    def _credentials():
        # .env를 수정하고 reconnect를 호출하면 프로세스 재시작 없이 반영한다.
        values = dotenv_values(ROOT / ".env")
        return (ENV_CREDENTIALS[0] or values.get("LG_EMAIL", ""),
                ENV_CREDENTIALS[1] or values.get("LG_PASSWORD", ""))

    def _disconnect(self):
        if self._svc:
            try:
                self._svc.close()
            except Exception:
                pass
            self._svc = None

    def _connect(self):
        self._state_update("CONNECTING")
        self._host.start()
        self._svc = self._factory(device_id=self.settings.device_id, model_json_url=MODEL_JSON_URL)
        self._svc.credentials = self._credentials()
        self._svc.connect_raw()
        try:
            self._svc.ensure_token()
        except LoginRequired:
            self._svc.recover_session()

    def _invoke(self, command, args, reconnect_once=True):
        if command == "shutdown":
            self._disconnect()
            self._host.close()
            self._state_update("STOPPED")
            return None
        if command == "reconnect":
            self._disconnect()
            self._retry_at = 0
        if time.monotonic() < self._retry_at:
            raise ServiceError("LOGIN_REQUIRED", "로그인 재시도 대기 중입니다. 계정/추가 인증을 확인한 후 재연결하세요.")
        try:
            if self._svc is not None and (not self._svc.browser.is_connected() or self._svc.page.is_closed()):
                self._disconnect()
            if self._svc is None:
                self._connect()
            else:
                self._svc.credentials = self._credentials()
            if command in ("connect", "reconnect"):
                # 실제 조회를 통과해야 READY로 간주한다.
                self._svc.status()
                result = {"connected": True}
            elif command in ("wine_read", "wine_write"):
                if not self.settings.winecellar_device_id:
                    raise ServiceError("WINECELLAR_NOT_CONFIGURED", ".env의 WINECELLAR_DEVICE_ID가 필요합니다.")
                reads = {"status", "status_raw", "model", "check_model", "energy", "door_history", "firmware", "light_schedule", "wines", "notifications"}
                writes = {"control", "temperature", "set_light_schedule", "delete_light_schedule", "save_wines", "delete_wines", "set_notifications"}
                action, *params = args
                if action not in (reads if command == "wine_read" else writes):
                    raise ServiceError("INVALID_WINE_COMMAND", "지원하지 않는 와인셀러 작업입니다.", 422)
                try:
                    result = getattr(WineCellar(self._svc, self.settings.winecellar_device_id), action)(*params)
                except ValueError:
                    raise ServiceError("INVALID_WINE_VALUE", "와인셀러 제어 값 또는 현재 온도 단위를 확인하세요.", 422) from None
                if command == "wine_write":
                    self._check_control(result)
            elif command in ("status", "status_raw", "start", "set_power", "control_raw", "control_capability", "set_course_list", "refresh_model", "discover", "history"):
                result = getattr(self._svc, command)(*args)
            else:
                raise ValueError("지원하지 않는 작업입니다.")
            if command in ("start", "set_power", "control_raw", "control_capability", "set_course_list"):
                self._check_control(result, require_code=command not in ("set_power", "control_capability"))
            self._state_update("READY")
            self._retry_at = 0
            return result
        except LoginRequired as exc:
            self._state_update("LOGIN_REQUIRED", "LOGIN_REQUIRED")
            self._retry_at = time.monotonic() + self.settings.login_cooldown
            self._disconnect()
            raise ServiceError("LOGIN_REQUIRED", str(exc)) from None
        except CommandUncertain as exc:
            self._state_update("DEGRADED", "COMMAND_UNCERTAIN")
            self._disconnect()
            raise ServiceError("COMMAND_UNCERTAIN", str(exc), 502) from None
        except ServiceError as exc:
            self._state_update("DEGRADED", exc.code)
            raise
        except ModelChanged as exc:
            self._state_update("DEGRADED", "MODEL_CHANGED")
            raise ServiceError("MODEL_CHANGED", str(exc), 409) from None
        except UpstreamError as exc:
            self._state_update("DEGRADED", "LG_ERROR")
            raise ServiceError("LG_ERROR", str(exc), 502) from None
        except (PlaywrightError, OSError):
            self._state_update("DISCONNECTED", "BROWSER_ERROR")
            self._disconnect()
            if reconnect_once and command in (
                "connect", "reconnect", "status", "status_raw", "discover", "refresh_model", "history", "wine_read"
            ):
                return self._invoke(command, args, reconnect_once=False)
            raise ServiceError("BROWSER_ERROR", "브라우저 연결이 끊겼습니다. 다음 요청에서 재연결합니다.") from None
        except (ValueError, RuntimeError):
            # Playwright 오류에는 URL/헤더가 포함될 수 있어 원문을 API/로그에 노출하지 않는다.
            self._state_update("DISCONNECTED", "BROWSER_ERROR")
            self._disconnect()
            raise ServiceError("BROWSER_ERROR", "브라우저 연결 또는 LG 응답을 확인하지 못했습니다. 다음 요청에서 재연결합니다.") from None

    @staticmethod
    def _check_control(result, require_code=False):
        body = result.get("body")
        if result.get("status") != 200:
            code = body.get("resultCode") if isinstance(body, dict) else None
            suffix = f" (resultCode={code})" if isinstance(code, (str, int)) else ""
            raise ServiceError("LG_COMMAND_REJECTED", f"LG 제어 실패 HTTP {result.get('status')}{suffix}", 502)
        if not isinstance(body, dict):
            raise CommandUncertain("제어 응답 형식을 확인할 수 없습니다. 상태를 먼저 확인하세요.")
        # vtCtrl은 0000이 필수. 전원 응답은 code 없는 JSON도 반환할 수 있다.
        code = body.get("resultCode")
        if require_code and code is None:
            raise CommandUncertain("LG 제어 결과 코드가 없습니다. 상태를 먼저 확인하세요.")
        if code is not None and code != "0000":
            raise ServiceError("LG_COMMAND_REJECTED", f"LG 제어 거부: {code}", 502)
        def check_ack(value):
            if isinstance(value, dict):
                # 실기기에서 명시적 실패가 관측된 코드. 16은 비동기 적용 후 상태를 확인해야 한다.
                ack_code = str(value.get("returnCode"))
                if ack_code in ("1", "6", "11"):
                    raise ServiceError("DEVICE_COMMAND_REJECTED", f"LG 기기가 제어를 거부했습니다 (returnCode={ack_code}).", 502)
                for child in value.values():
                    check_ack(child)
            elif isinstance(value, list):
                for child in value:
                    check_ack(child)
        check_ack(body)

    async def close(self):
        with self._guard:
            self._closed = True
        await asyncio.wrap_future(self._executor.submit(self._invoke, "shutdown", ()))
        self._executor.shutdown(wait=True, cancel_futures=True)


class PowerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: StrictBool


class ControlBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    cmd: str = Field(min_length=1, max_length=100)
    value: str | int | float | bool

    @field_validator("value")
    @classmethod
    def validate_value(cls, value):
        if isinstance(value, str) and not 1 <= len(value) <= 200:
            raise ValueError("문자열 value는 1~200자여야 합니다.")
        return value


CourseName = Literal["DRY_TIME", "STYLING_SPEED", "STYLING_STANDARD", "SANITARY_POWER",
                     "SANITARY_LEATHER", "STYLING_LEATHER", "DRY_STANDARD", "STYLING_SUEDE",
                     "STYLING_GOLF", "STYLING_SOCCER", "TUBCLEAN"]


class CourseListBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    courses: list[CourseName] = Field(min_length=1, max_length=11)

    @field_validator("courses")
    @classmethod
    def unique_courses(cls, courses):
        if len(courses) != len(set(courses)):
            raise ValueError("코스 목록에 중복이 있습니다.")
        return courses


class CapabilityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9]*$")
    command: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9]*$")
    arguments: dict = Field(max_length=20)


def create_app(settings=None, worker_factory=ShoeWorker, *, enable_v1=True, backend_factory=None):
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app):
        worker = worker_factory(settings)
        app.state.worker = worker
        backend = None
        try:
            try:
                await asyncio.wrap_future(worker.submit("connect"))
            except ServiceError as exc:
                if exc.code == 'PROFILE_IN_USE':
                    raise
                logger.warning("슈케어 초기 연결 대기: %s", exc.code)
            if enable_v1:
                from backend.runtime import Backend
                factory = backend_factory or Backend
                backend = factory(worker, settings)
                app.state.backend = backend
                await backend.start()
            yield
        finally:
            if backend is not None:
                await backend.close()
            await worker.close()

    app = FastAPI(title="LG ShoeCare & WineCellar Backend", version="1.2.0", lifespan=lifespan)
    if settings.web_auth is not None:
        from backend.web_auth import WebAuthMiddleware
        app.add_middleware(WebAuthMiddleware, config=settings.web_auth, api_key=settings.api_key)
    key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

    async def authenticate(key=Depends(key_header)):
        if not key or not hmac.compare_digest(key, settings.api_key):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "X-API-Key가 필요합니다."})

    async def execute(command, *args):
        try:
            future = app.state.worker.submit(command, *args)
            wrapped = asyncio.wrap_future(future)
            # 요청 취소가 실행 중인 Playwright 작업을 중단시키지 않도록 보호한다.
            # 연결이 끊겨도 예외를 회수해 'Future exception was never retrieved'를 막는다.
            wrapped.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
            try:
                return await asyncio.wait_for(asyncio.shield(wrapped), settings.request_timeout)
            except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
                cancelled = future.cancel()  # 아직 큐에 있으면 뒤늦게 실행하지 않는다.
                if isinstance(exc, asyncio.CancelledError):
                    raise
                code = "REQUEST_EXPIRED" if cancelled else "RESULT_PENDING"
                raise HTTPException(504, detail={"code": code, "message":
                    "요청 시간이 초과됐습니다. 실행 중이던 제어 명령은 자동 재전송하지 말고 상태를 확인하세요."}) from None
        except ServiceError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code, "message": str(exc)}) from None

    auth = [Depends(authenticate)]

    @app.get("/health")
    async def health():
        return {"alive": True}

    @app.get("/shoecare/connection", dependencies=auth)
    async def connection():
        return app.state.worker.snapshot()

    @app.post("/shoecare/connection/reconnect", dependencies=auth)
    async def reconnect():
        return await execute("reconnect")

    @app.get("/shoecare/status", dependencies=auth)
    async def status():
        return {"status": await execute("status"), "fetched_at": datetime.now(timezone.utc).isoformat()}

    @app.get("/shoecare/status/raw", dependencies=auth)
    async def status_raw():
        return await execute("status_raw")

    @app.post("/shoecare/power", dependencies=auth)
    async def power(body: PowerBody):
        return await execute("set_power", body.on)

    @app.post("/shoecare/start", dependencies=auth)
    async def start():
        return await execute("start")

    @app.post("/shoecare/control", dependencies=auth,
              description="원시 vtCtrl 명령. 실제 검증 범위와 상태별 제약은 CONTROL_VALIDATION.md를 참조하세요. 비동기 수락 응답 뒤 상태 조회로 적용 여부를 확인하세요.")
    async def control(body: ControlBody):
        return await execute("control_raw", body.cmd, body.value)

    @app.put("/shoecare/courses", dependencies=auth)
    async def courses(body: CourseListBody):
        return await execute("set_course_list", body.courses)

    @app.post("/shoecare/capability", dependencies=auth)
    async def capability(body: CapabilityBody):
        return await execute("control_capability", body.capability_id, body.command, body.arguments)

    @app.post("/shoecare/model/refresh", dependencies=auth)
    async def refresh_model():
        return await execute("refresh_model")

    @app.get("/shoecare/devices", dependencies=auth)
    async def devices():
        return await execute("discover")

    @app.get("/shoecare/history", dependencies=auth)
    async def history(count: int = Query(default=10, ge=1, le=100),
                      since: int | None = Query(default=None, ge=0)):
        params = {"count": count}
        if since is not None:
            params["since"] = since
        return await execute("history", "used-history", params)

    @app.get("/shoecare/energy", dependencies=auth)
    async def energy(start_date: date | None = None, end_date: date | None = None,
                     period: Literal["hour", "day", "month"] = "month"):
        today = datetime.now(ZoneInfo("Asia/Seoul")).date()
        begin, end = start_date or today.replace(day=1), end_date or today
        if begin > end:
            raise HTTPException(422, detail={"code": "INVALID_DATE_RANGE", "message": "시작일은 종료일보다 늦을 수 없습니다."})
        return await execute("history", "energy-history", {
            "period": period, "startDate": begin.isoformat(), "endDate": end.isoformat()})

    @app.get("/shoecare/firmware", dependencies=auth)
    async def firmware():
        return await execute("history", "firmware")

    install_winecellar_routes(app, execute, auth)
    if enable_v1:
        from backend.routes import install_routes
        install_routes(app)
    frontend_dir = os.environ.get('BACKEND_FRONTEND_DIR')
    if frontend_dir:
        from fastapi.responses import FileResponse
        from fastapi.staticfiles import StaticFiles
        build = Path(frontend_dir).resolve()
        if not (build / 'index.html').is_file():
            raise ValueError('BACKEND_FRONTEND_DIR에 빌드된 index.html이 필요합니다.')

        @app.get('/dashboard', include_in_schema=False)
        @app.get('/concierge-client', include_in_schema=False)
        @app.get('/robot', include_in_schema=False)
        @app.get('/concierge', include_in_schema=False)
        @app.get('/control', include_in_schema=False)
        async def frontend():
            return FileResponse(build / 'index.html')

        app.mount('/', StaticFiles(directory=build, html=True), name='frontend')
    return app
