"""
슈케어 상태 수신 + 제어 서비스 (최종, 토큰 포착 방식)
- 로그인된 크롬(포트 9222)에 CDP로 붙음.
- 홈 대시보드가 보내는 인증 요청에서 Bearer 토큰을 실시간 포착 → 상태/제어에 재사용.
  (상세 페이지로 이동할 필요 없음. 토큰이 갱신돼도 항상 최신값.)
- 모든 요청은 로그인된 페이지 컨텍스트 안에서 실행(브라우저가 세션/쿠키 처리).

엣지 연동:
    from backend.devices.shoecare import ShoeCDP, launch_chrome
    launch_chrome()
    svc = ShoeCDP().connect_raw()
    svc.login("이메일", "비번")   # 이미 로그인돼 있으면 건너뜀
    svc.ensure_token()            # 토큰 포착
    svc.status(); svc.set_power(True); svc.start(); svc.set_power(False)
    svc.close()
"""
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright
from dotenv import load_dotenv

from backend.paths import PROJECT_ROOT

ENV_CREDENTIALS = (os.environ.get("LG_EMAIL"), os.environ.get("LG_PASSWORD"))
load_dotenv(PROJECT_ROOT / ".env")


class LoginRequired(RuntimeError):
    """저장된 세션 복구나 사용자 인증이 필요하다."""


class UpstreamError(RuntimeError):
    """LG 서버가 요청을 거부했거나 응답을 확인할 수 없다."""


class CommandUncertain(UpstreamError):
    """전송 뒤 응답 유실 가능성이 있어 제어 명령을 재전송하면 안 된다."""


class ModelChanged(UpstreamError):
    """현재 기기가 검증된 모델 정의와 일치하지 않는다."""

# 기기 설정은 .env에서 읽는다. MODEL_JSON_URL은 대시보드 응답으로 자동 갱신된다.
DEVICE_ID = os.environ.get("SHOECARE_DEVICE_ID", "")
MODEL_JSON_URL = os.environ.get("SHOECARE_MODEL_JSON_URL", "")
# ===========================================================================

CDP_PORT = int(os.environ.get("SHOECARE_CDP_PORT", "9222"))
CDP = f"http://127.0.0.1:{CDP_PORT}"
URL = "https://my.lgthinq.com/"
SVC = "https://kic-service.lgthinq.com:46030"
API = "https://kic-api.lgthinq.com"
PROFILE = str((PROJECT_ROOT / os.environ.get(
    "SHOECARE_PROFILE", "chrome_cdp_profile")).resolve())

KIC_SERVICE_KEY = "VGhpblEyLjAgU0VSVklDRQ=="          # 상태조회/control-sync
KIC_API_KEY = "3e68705e-1f99-4a57-834f-1d714d8d2836"  # convert/control(전원)


def find_chrome():
    """설치된 크롬을 찾는다(PC마다 경로가 달라서)."""
    cands = [
        os.environ.get("SHOECARE_CHROME", ""),
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or shutil.which("chromium-browser") or "",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    # WSL에서도 GUI로 실행 가능한, 이미 설치된 Chromium을 마지막으로 사용한다.
    for c in sorted((Path.home() / ".cache/ms-playwright").glob("chromium-*/chrome-linux*/chrome"), reverse=True):
        if c.is_file():
            return str(c)
    raise RuntimeError("크롬을 찾지 못했습니다. chrome.exe 경로를 CHROME 에 직접 지정하세요.")


CHROME = None   # launch_chrome() 에서 처음 필요할 때 찾는다

# 홈/어느 페이지든 인증 요청에서 토큰을 포착 → window.__tok = {auth, cid, uno}
_WRAP = r"""() => {
  window.__tok = window.__tok || null;
  const isApi = u => /kic-service\.lgthinq\.com|kic-api\.lgthinq\.com/.test(String(u));
  const grab = hh => { const h={}; if(hh){ if(hh.forEach) hh.forEach((v,k)=>h[k]=v); else Object.assign(h,hh);} return h; };
  const save = h => { const low={}; for(const k in h) low[k.toLowerCase()]=h[k];
    if(low['authorization'] && low['x-user-no'] && low['authorization'].length>20)
      window.__tok={auth:low['authorization'], cid:low['x-client-id']||'', uno:low['x-user-no']}; };
  if(!window.__ww){
    const of=window.fetch;
    window.fetch=function(i,n){ try{ const u=(typeof i==='string')?i:i.url; if(isApi(u)) save(grab((n&&n.headers)||(i&&i.headers))); }catch(e){} return of.apply(this,arguments); };
    const oo=XMLHttpRequest.prototype.open, os=XMLHttpRequest.prototype.setRequestHeader, on=XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open=function(m,u){this.__u=u;this.__h={};return oo.apply(this,arguments);};
    XMLHttpRequest.prototype.setRequestHeader=function(k,v){try{this.__h[k]=v;}catch(e){}return os.apply(this,arguments);};
    XMLHttpRequest.prototype.send=function(){try{if(isApi(this.__u))save(this.__h);}catch(e){}return on.apply(this,arguments);};
    window.__ww=true;
  }
  return !!window.__tok;
}"""


def _mid():
    return base64.urlsafe_b64encode(uuid.uuid4().bytes).decode().rstrip("=")


def chrome_running(port=CDP_PORT):
    s = socket.socket(); s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port)); return True
    except OSError:
        return False
    finally:
        s.close()


def launch_chrome(headless=False):
    global CHROME
    if chrome_running():
        return
    if CHROME is None:
        CHROME = find_chrome()
    args = [CHROME, "--remote-debugging-address=127.0.0.1", f"--remote-debugging-port={CDP_PORT}", f"--user-data-dir={PROFILE}"]
    if headless:
        args.append("--headless=new")
    args.append("about:blank")
    subprocess.Popen(args)
    for _ in range(30):
        if chrome_running():
            time.sleep(1); return
        time.sleep(0.5)
    raise RuntimeError("크롬을 띄우지 못했습니다.")


def _try_json(t):
    try:
        return json.loads(t)
    except Exception:
        return t[:300]


class ShoeCDP:
    def __init__(self, device_id=DEVICE_ID, model_json_url=MODEL_JSON_URL):
        self.device_id = device_id
        self.model_json_url = model_json_url
        self.credentials = None
        self._rejected_auth = None
        self._devices = {}
        self._model_refreshed_at = 0
        self._pw = None
        self.browser = None
        self.page = None
        self._ctx = None
        self._tok = None             # 네트워크에서 포착한 토큰
        self._seen_ids = set()       # 네트워크에서 본 deviceId 후보
        self._seen_model_url = None  # 네트워크에서 본 modelJsonUrl

    # ---- 토큰 포착(네트워크 레벨) ----
    def _sniff(self, req):
        """페이지가 보내는 요청 헤더에서 토큰을 저장.
        JS 훅과 달리 네비게이션/컨텍스트 파괴에 영향받지 않는다."""
        try:
            u = req.url
            if "kic-service.lgthinq.com" not in u and "kic-api.lgthinq.com" not in u:
                return
            h = req.headers
            if not isinstance(h, dict):
                h = req.all_headers()
            h = {k.lower(): v for k, v in h.items()}
            auth, uno = h.get("authorization"), h.get("x-user-no")
            if auth and uno and len(auth) > 20 and auth != self._rejected_auth:
                self._tok = {"auth": auth, "cid": h.get("x-client-id") or "", "uno": uno}
            # 기기 값 수집(내 기기 값 찾기용)
            m = re.search(r"/v1/service/devices/([0-9a-fA-F-]{20,})", u)
            if m:
                self._seen_ids.add(m.group(1))
            if "convert/control" in u:
                try:
                    body = json.loads(req.post_data or "{}")
                    if body.get("modelJsonUrl"):
                        self._seen_model_url = body["modelJsonUrl"]
                    if body.get("deviceId"):
                        self._seen_ids.add(body["deviceId"])
                except Exception:
                    pass
        except Exception:
            pass

    def _observe_response(self, response):
        """대시보드 응답의 기기 ID와 서명된 모델 URL을 읽는다."""
        if urlparse(response.url).hostname not in (
            "kic-service.lgthinq.com", "kic-api.lgthinq.com"
        ):
            return
        try:
            data = response.json()
        except Exception:
            return
        self._record_devices(data)

    def _record_devices(self, data):
        def walk(value):
            if isinstance(value, dict):
                did = value.get("deviceId")
                if did and ("modelName" in value or "modelJsonUri" in value):
                    info = {k: value[k] for k in (
                        "deviceId", "deviceType", "alias", "modelName", "modelJsonUri", "modelJsonVer"
                    ) if k in value}
                    self._devices[did] = info
                    self._seen_ids.add(did)
                    if did == self.device_id and value.get("modelJsonUri"):
                        self.model_json_url = value["modelJsonUri"]
                        self._seen_model_url = self.model_json_url
                        self._model_refreshed_at = time.time()
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)
        walk(data)

    def clear_token(self, rejected=False):
        """Python과 페이지 양쪽의 토큰을 지우고, 거부된 토큰은 재사용하지 않는다."""
        if rejected:
            self._rejected_auth = (self._tok or self._js_tok() or {}).get("auth")
        self._tok = None
        self._eval("() => { window.__tok = null; }", soft=True)

    def recover_session(self, rejected=False):
        self.clear_token(rejected=rejected)
        self._goto_home()
        state = self.wait_login_state()
        if state == "signin":
            if not self.credentials or not all(self.credentials):
                raise LoginRequired("LG_EMAIL과 LG_PASSWORD 설정 후 재연결이 필요합니다.")
            self.login(*self.credentials)
        self.ensure_token()

    def _eval(self, js, arg=None, tries=3, soft=False):
        """네비게이션 중 컨텍스트가 날아가도 재시도하는 evaluate."""
        last = None
        for _ in range(tries):
            try:
                return self.page.evaluate(js, arg) if arg is not None else self.page.evaluate(js)
            except Exception as e:
                last = e
                msg = str(e)
                if "Execution context was destroyed" in msg or "navigating" in msg:
                    try:
                        self.page.wait_for_load_state("domcontentloaded", timeout=10000)
                    except Exception:
                        pass
                    self.page.wait_for_timeout(1000)
                    continue
                break
        if soft:
            return None
        raise last

    def _js_tok(self):
        tok = self._eval("() => window.__tok || null", soft=True)
        return tok if tok and tok.get("auth") != self._rejected_auth else None

    def _goto_home(self):
        last = None
        for _ in range(2):
            try:
                self.page.goto(URL, wait_until="domcontentloaded", timeout=30000)
                return
            except Exception as exc:
                last = exc
                self.page.wait_for_timeout(2000)
        raise UpstreamError("ThinQ 홈에 연결하지 못했습니다.") from last

    # ---- 연결/로그인 ----
    def connect_raw(self):
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.connect_over_cdp(CDP)
        self._ctx = self.browser.contexts[0]
        self.page = next((p for p in self._ctx.pages if "lgthinq.com" in p.url), None)
        if self.page is None:
            self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._ctx.on("request", self._sniff)                  # 주 포착 경로
        self._ctx.on("response", self._observe_response)
        self.page.set_default_timeout(15000)
        try:
            self.page.add_init_script("(" + _WRAP + ")();")   # 보조 포착 경로
        except Exception:
            pass
        self._eval(_WRAP, soft=True)
        return self

    def connect(self):
        self.connect_raw()
        self.ensure_token()
        return self

    _SIGNIN_HOSTS = ("lgemembers", "keycloak", "signin", "accounts.lge")

    def _on_signin_page(self):
        """메인 프레임이 로그인 도메인이거나, 로그인 폼이 실제로 보이면 True.
        (로그인된 홈이 숨은 인증 iframe을 가진 경우를 오판하지 않도록)"""
        u = (self.page.url or "").lower()
        if any(k in u for k in self._SIGNIN_HOSTS):
            return True
        try:
            for fr in self.page.frames:
                fu = (fr.url or "").lower()
                if any(k in fu for k in self._SIGNIN_HOSTS) and fr.locator("#signinId").is_visible():
                    return True
        except Exception:
            pass
        return False

    def wait_login_state(self, timeout=35):
        """리다이렉트가 끝날 때까지 기다려 'home'(로그인됨) / 'signin'(로그인 필요) 판정.

        홈 URL만으로는 판정하지 않는다: 세션이 만료되면 홈이 먼저 뜨고
        5~10초 뒤에야 로그인 페이지로 튕기기 때문. 토큰 포착을 로그인 증거로 쓴다."""
        end = time.time() + timeout
        while time.time() < end:
            if self._on_signin_page():
                return "signin"
            if self._tok or self._js_tok():   # 보이는 로그인 폼이 없을 때만 토큰을 로그인 증거로 사용
                return "home"
            self.page.wait_for_timeout(500)
        return "unknown"

    def is_logged_in(self):
        return self.wait_login_state() == "home"

    def _login_frame(self, timeout=30):
        """로그인 폼이 있는 프레임을 찾는다(메인/아이프레임 모두 탐색)."""
        end = time.time() + timeout
        while time.time() < end:
            try:
                frames = list(self.page.frames)
            except Exception:
                frames = []
            for fr in frames:
                try:
                    if fr.locator("#signinId").is_visible():
                        return fr
                except Exception:
                    continue
            self.page.wait_for_timeout(1000)
        return None

    def login(self, email, password, timeout=60):
        """이메일/비번 자동 로그인. 이미 로그인돼 있으면 'already'.
        실패/캡챠/2차인증 시 RuntimeError(앱이 크롬 창을 띄워 수동 처리)."""
        self._goto_home()
        if self.wait_login_state() == "home":
            return "already"
        fr = self._login_frame()
        if fr is None:
            if self.wait_login_state(5) == "home":
                return "already"
            raise LoginRequired("로그인 폼을 찾지 못했습니다(페이지 구조 변경 가능).")
        # 실제 타이핑처럼 입력(검증 통과 + 봇 느낌 완화)
        try:
            fr.fill("#signinId", "")
            fr.type("#signinId", email, delay=25)
            fr.fill("#signinPw", "")
            fr.type("#signinPw", password, delay=25)
            fr.click("#btn-submit")
        except Exception as e:
            raise LoginRequired("로그인 폼 입력에 실패했습니다.") from e
        # 홈 복귀 + 토큰 포착까지 기다림(폼 오류 메시지가 뜨면 즉시 중단)
        end = time.time() + timeout
        while time.time() < end:
            if self._tok or self._js_tok():
                return "ok"
            err = self._form_error(fr)
            if err:
                raise LoginRequired("LG 로그인이 거부됐습니다. 계정 정보와 추가 인증을 확인하세요.")
            self.page.wait_for_timeout(1000)
        raise LoginRequired("자동 로그인 미완료: 계정 정보, 캡챠 또는 추가 인증을 확인하세요.")

    def _form_error(self, fr):
        """로그인 폼의 오류 메시지를 읽어 타임아웃까지 기다리지 않게 한다."""
        try:
            return fr.evaluate("""() => {
              const els = document.querySelectorAll('.error, .err_msg, [class*=error], [role=alert]');
              for (const e of els) { const t = (e.innerText || '').trim();
                if (t && e.offsetParent !== null) return t.slice(0, 80); }
              return null; }""")
        except Exception:
            return None

    def ensure_token(self, timeout=35):
        """인증 토큰 확보. 없으면 홈을 새로 열어 대시보드 요청에서 포착."""
        if self._tok:
            return
        self._tok = self._js_tok() or None
        if self._tok:
            return
        # 이미 열려 있는 페이지는 요청을 더 보내지 않으므로(유휴 상태)
        # 토큰이 없으면 반드시 홈을 새로 열어 대시보드 요청을 유발해야 한다.
        for _ in range(2):
            self._goto_home()
            if self.wait_login_state(timeout) == "signin":
                raise LoginRequired("세션이 만료되어 로그인이 필요합니다.")
            self._tok = self._tok or self._js_tok() or None
            if self._tok:
                return
        raise LoginRequired("인증 토큰을 포착하지 못했습니다. 로그인 상태를 확인하세요.")

    # ---- 창 제어 ----
    def _set_window_state(self, state):
        try:
            s = self.page.context.new_cdp_session(self.page)
            wid = s.send("Browser.getWindowForTarget")["windowId"]
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": state}})
            if state == "normal":
                self.page.bring_to_front()
        except Exception:
            pass

    def minimize(self): self._set_window_state("minimized")
    def show(self): self._set_window_state("normal")

    # ---- 헤더/요청 ----
    def _token(self):
        if self._on_signin_page():
            raise LoginRequired("브라우저 세션이 만료되어 재로그인이 필요합니다.")
        self.ensure_token()
        tok = dict(self._tok or self._js_tok() or {})
        if not tok.get("cid"):
            tok["cid"] = self._eval(
                "() => { try { return JSON.parse(localStorage.getItem('clientId')); } catch(e){ return ''; } }",
                soft=True) or ""
        return tok

    def _svc_headers(self, tok):
        return {
            "accept": "application/json", "x-api-key": KIC_SERVICE_KEY,
            "x-app-version": "LG ThinQ/5.2.12w710", "x-client-id": tok["cid"],
            "x-country-code": "KR", "x-language-code": "ko-KR", "x-message-id": _mid(),
            "x-origin": "app-web-browser", "x-service-code": "SVC202", "x-service-phase": "OP",
            "x-thinq-app-level": "PRD", "x-thinq-app-logintype": "LGE", "x-thinq-app-os": "browser",
            "x-thinq-app-type": "WEB", "x-thinq-app-ver": "5.2.1200", "x-thinq-segment-id": "",
            "x-user-no": tok["uno"], "authorization": tok["auth"],
        }

    def _api_headers(self, tok):
        return {
            "accept": "application/json", "x-api-key": KIC_API_KEY, "x-app-level": "PRD",
            "x-client-id": tok["cid"], "x-country-code": "KR", "x-lang-code": "ko-KR",
            "x-message-id": _mid(), "x-service-code": "SVC202", "x-service-phase": "OP",
            "x-thinq-app-os": "browser", "x-thinq-app-type": "WEB", "x-thinq-app-ver": "5.2.1200",
            "x-thinq-segment-id": "", "x-user-no": tok["uno"], "authorization": tok["auth"],
        }

    def _fetch(self, method, url, headers, body=None):
        # 요청은 로그인된 lgthinq 페이지 컨텍스트에서만 유효(CORS/쿠키)
        if urlparse(self.page.url or "").hostname != "my.lgthinq.com":
            self._goto_home()
            if self.wait_login_state() == "signin":
                raise LoginRequired("세션이 만료되어 로그인이 필요합니다.")
        js = """
        async ({method, url, headers, body}) => {
          const opt = {method, headers, credentials:'include'};
          if (body){ headers['content-type']='application/json;charset=UTF-8'; opt.body=JSON.stringify(body); }
          const controller = new AbortController();
          opt.signal = controller.signal;
          const timer = setTimeout(() => controller.abort(), 25000);
          try { const r = await fetch(url, opt); return {status:r.status, body:(await r.text())}; }
          catch(e){ return {status:-1, body:String(e)}; }
          finally { clearTimeout(timer); }
        }"""
        try:
            return self._eval(js, {"method": method, "url": url, "headers": headers, "body": body},
                              tries=1 if method != "GET" else 3)
        except Exception as exc:
            if method != "GET":
                raise CommandUncertain("제어 응답을 확인하지 못했습니다. 상태 확인 전 재전송하지 마세요.") from exc
            raise

    @staticmethod
    def _authentication_rejected(response):
        if response['status'] in (401, 403):
            return True
        # LG web TCM's refresh interceptor also handles 400/resultCode=0102.
        # Check only explicit authentication codes, never retry generic 400s.
        data = _try_json(response.get('body', ''))
        if not isinstance(data, dict):
            return False
        legacy = data.get('lgedmRoot')
        code = data.get('resultCode') or (legacy.get('returnCd') if isinstance(legacy, dict) else None)
        return str(code) in ('0102', '102')

    def _request(self, method, url, headers_fn, body=None):
        """토큰이 만료(401/403)되면 새로 포착해 한 번 재시도한다."""
        try:
            tok = self._token()
            res = self._fetch(method, url, headers_fn(tok), body)
        except LoginRequired:
            self.recover_session()
            tok = self._token()
            res = self._fetch(method, url, headers_fn(tok), body)
        if self._authentication_rejected(res):
            self.recover_session(rejected=True)
            res = self._fetch(method, url, headers_fn(self._token()), body)
        if self._authentication_rejected(res):
            self.clear_token(rejected=True)
            raise LoginRequired("LG 인증 복구에 실패했습니다. 재로그인이 필요합니다.")
        if res["status"] == -1 and method != "GET":
            raise CommandUncertain("제어 요청의 처리 결과가 불명확합니다. 상태를 먼저 확인하세요.")
        return res

    # ---- 공개 API ----
    def status_raw(self):
        res = self._request("GET", f"{SVC}/v1/service/devices/{self.device_id}", self._svc_headers)
        if res["status"] != 200:
            raise UpstreamError(f"상태 조회 실패 HTTP {res['status']}")
        data = json.loads(res["body"])
        if data.get("resultCode") not in (None, "0000"):
            raise UpstreamError(f"LG 상태 조회 실패: {data.get('resultCode')}")
        return data

    def status(self):
        d = self.status_raw()
        snap = (d.get("result") or {}).get("snapshot", {})
        s = snap.get("shoeStyler", {})
        return {
            "online": snap.get("online"), "상태": s.get("currentState"), "코스": s.get("courseTop"),
            "진행단계": s.get("processTop"), "남은시간_분": s.get("remainTimeTop"),
            "전체시간_분": s.get("initialTimeTop"), "문": s.get("door"),
            "에러": s.get("error"), "에너지": s.get("energyMonitoring"),
        }

    def _vt(self, cmd, value, ctype="ABSOLUTE"):
        body = {"ctrlKey": "vtCtrl", "command": "Set", "dataKey": None, "dataValue": None,
                "dataSetList": {"vtData": {"UNDEFINE": [{"cmd": cmd, "value": value, "type": ctype}]},
                                "ctrlTarget": ["UNDEFINE"], "reqDevType": "APP", "productType": "NORMAL"},
                "dataGetList": None}
        res = self._request("POST", f"{SVC}/v1/service/devices/{self.device_id}/control-sync",
                            self._svc_headers, body)
        return {"status": res["status"], "body": _try_json(res["body"])}

    def start(self): return self._vt("command", "START")
    def control_raw(self, cmd, value): return self._vt(cmd, value)

    def set_course_list(self, courses):
        """웹의 코스 관리 화면과 같은 courseSetting 요청을 보낸다."""
        body = {"ctrlKey": "courseSetting", "command": "Set", "dataKey": None,
                "dataValue": None, "dataSetList": {"shoeStyler": {
                    "settingType": "COURSE_LIST_CHANGE", "courseNum": str(len(courses)),
                    "courseList": [{"courseType": "course", "courseValue": course} for course in courses]}},
                "dataGetList": None}
        res = self._request("POST", f"{SVC}/v1/service/devices/{self.device_id}/control-sync",
                            self._svc_headers, body)
        return {"status": res["status"], "body": _try_json(res["body"])}

    def set_power(self, on: bool):
        return self.control_capability("onOff", "setOnOff", {"onOff": "on" if on else "off"})

    def control_capability(self, capability_id, command, arguments):
        """ThinQ 웹의 capability 변환 제어 경로를 사용한다."""
        exp = re.search(r"(?:exp=)(\d+)", self.model_json_url or "")
        if not self._model_refreshed_at or (exp and int(exp.group(1)) < time.time() + 300):
            self.refresh_model()
        body = {"deviceId": self.device_id, "modelJsonUrl": self.model_json_url, "unit": "main",
                "capabilityId": capability_id, "capabilityCommand": {command: arguments}}
        res = self._request("POST", f"{API}/dataops/v1/s2p/backend/convert/control",
                            self._api_headers, body)
        return {"status": res["status"], "body": _try_json(res["body"])}

    def refresh_model(self):
        self._model_refreshed_at = 0
        self.discover()
        if not self._model_refreshed_at:
            raise UpstreamError("대시보드에서 슈케어 모델 URL을 찾지 못했습니다.")
        return {"updated": True, "deviceId": self.device_id}

    def history(self, kind, params=None):
        if kind not in ("used-history", "energy-history", "firmware"):
            raise ValueError("지원하지 않는 조회입니다.")
        query = {}
        if kind == "used-history":
            query = {"count": 10, "conditionKey": "shoeStyler.courseTop", "periodicDataYn": "Y",
                     "since": int((time.time() - 90 * 86400) * 1000)}
        elif kind == "energy-history":
            today = datetime.now(ZoneInfo("Asia/Seoul")).date()
            query = {"type": "period", "period": "month",
                     "startDate": today.replace(day=1).isoformat(), "endDate": today.isoformat()}
        query.update(params or {})
        url = f"{SVC}/v1/service/devices/{self.device_id}/{kind}"
        if query:
            url += "?" + urlencode(query)
        res = self._request("GET", url, self._svc_headers)
        if res["status"] != 200:
            raise UpstreamError(f"LG 조회 실패 HTTP {res['status']}")
        data = json.loads(res["body"])
        if data.get("resultCode") not in (None, "0000"):
            raise UpstreamError(f"LG 조회 실패: {data.get('resultCode')}")
        return data

    # ---- 내 기기 값 찾기 ----
    def discover(self, wait_power=False, timeout=15):
        """웹과 같은 homes 조회로 검색한다. 화면 재로딩·기기 조작은 없다."""
        self._devices.clear()

        def get(path):
            response = self._request('GET', SVC + '/v1/service/' + path, self._svc_headers)
            data = _try_json(response['body'])
            if response['status'] != 200 or not isinstance(data, dict) or data.get('resultCode') not in (None, '0000'):
                raise UpstreamError('LG 홈/기기 목록 조회에 실패했습니다.')
            self._record_devices(data)
            return data

        data = get('homes')
        home_ids = set()

        def collect(value):
            if isinstance(value, dict):
                home = value.get('homeId')
                if home is not None and re.fullmatch(r'[A-Za-z0-9_-]+', str(home)):
                    home_ids.add(str(home))
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)

        collect(data)
        for home_id in sorted(home_ids):
            get('homes/' + home_id)
        if not self._devices:
            raise UpstreamError("대시보드에서 기기 목록을 찾지 못했습니다.")
        devices = []
        for info in self._devices.values():
            item = {k: v for k, v in info.items() if k != "modelJsonUri"}
            item["슈케어"] = str(info.get("deviceType")) == "205"
            devices.append(item)
        return {"devices": devices, "modelJsonUrl": self.model_json_url or None}

    def close(self):
        try:
            if self._ctx:
                self._ctx.remove_listener("request", self._sniff)
                self._ctx.remove_listener("response", self._observe_response)
            if self.browser:
                self.browser.close()
        finally:
            if self._pw:
                self._pw.stop()


if __name__ == "__main__":
    import sys
    svc = ShoeCDP().connect()
    try:
        cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
        if cmd == "status": print(json.dumps(svc.status(), ensure_ascii=False, indent=2))
        elif cmd == "start": print(json.dumps(svc.start(), ensure_ascii=False, indent=2)[:400])
        elif cmd == "off": print(json.dumps(svc.set_power(False), ensure_ascii=False, indent=2)[:400])
        elif cmd == "on": print(json.dumps(svc.set_power(True), ensure_ascii=False, indent=2)[:400])
        elif cmd == "find":
            print(json.dumps(svc.discover(), ensure_ascii=False, indent=2))
        elif cmd == "cmd" and len(sys.argv) >= 4:
            print(json.dumps(svc.control_raw(sys.argv[2], sys.argv[3]), ensure_ascii=False, indent=2)[:400])
        else: print("사용법: python -m backend.devices.shoecare [status|start|on|off|find|cmd <key> <value>]")
    finally:
        svc.close()
