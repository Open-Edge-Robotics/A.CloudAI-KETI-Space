"""Server-side UI/API gate. Signed, rolling cookies survive process restarts."""
import asyncio
import hashlib
import hmac
import html
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

YEAR = 365 * 24 * 60 * 60
COOKIE = 'keti_session'


@dataclass
class AuthConfig:
    password: str = field(repr=False)
    secret: str = field(repr=False)
    secure: bool = True

    def __post_init__(self):
        if len(self.password) < 12 or len(self.secret) < 32:
            raise ValueError('WEB_PASSWORD는 12자 이상, WEB_SESSION_SECRET은 32자 이상이어야 합니다.')


def login_page(error=''):
    # Self-contained: no application bundle, private assets or device data before login.
    return HTMLResponse('''<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>KETI Space 로그인</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6f8;
font:16px system-ui,sans-serif;color:#172b45}main{width:min(360px,80vw);padding:36px;
background:white;border-radius:20px;box-shadow:0 12px 50px #172b4510}h1{font-size:26px}
label{display:block;margin-top:28px}input,button{box-sizing:border-box;width:100%;padding:14px;
margin-top:10px;border:1px solid #ccd3db;border-radius:9px;font:inherit}button{background:#174da1;
color:white;border:0;cursor:pointer}.error{color:#a92727}p{line-height:1.6;color:#526174}</style>
<main><h1>KETI Space</h1><p>접속 비밀번호를 입력해 주세요.<br>이 브라우저에서는 로그인이 유지됩니다.</p>
<p class="error" role="alert">''' + html.escape(error) + '''</p>
<form action="/auth/login" method="post"><label for="password">비밀번호</label>
<input id="password" name="password" type="password" autocomplete="current-password"
required maxlength="1024" autofocus><button type="submit">접속하기</button></form></main></html>''',
                        status_code=401 if error else 200)


class WebAuthMiddleware:
    def __init__(self, app, config, api_key=''):
        self.app, self.config, self.api_key = app, config, api_key
        # Changing either password or signing secret invalidates all issued sessions.
        self.key = hmac.digest(config.secret.encode(), config.password.encode(), 'sha256')
        self.password_digest = hashlib.sha256(config.password.encode()).digest()
        self.failures = deque()
        self.login_lock = asyncio.Lock()

    def token(self):
        payload = f'{int(time.time()) + YEAR}.{secrets.token_hex(16)}'
        signature = hmac.digest(self.key, payload.encode(), 'sha256').hex()
        return f'{payload}.{signature}'

    def valid(self, token):
        try:
            if not token or len(token) > 256:
                return False
            expiry, nonce, signature = token.split('.')
            expected = hmac.digest(self.key, f'{expiry}.{nonce}'.encode(), 'sha256').hex()
            return (hmac.compare_digest(expected, signature)
                    and time.time() < int(expiry) <= time.time() + YEAR + 60)
        except (ValueError, TypeError):
            return False

    def cookie(self, response):
        # Allow a saved session on top-level links from chat/email/other sites.
        # Mutations and WebSockets independently enforce same-origin requests.
        response.set_cookie(COOKIE, self.token(), max_age=YEAR, httponly=True,
                            secure=self.config.secure, samesite='lax', path='/')

    def same_origin(self, connection):
        try:
            origin = urlsplit(connection.headers.get('origin', ''))
            return (origin.scheme in ({'https'} if self.config.secure else {'http', 'https'})
                    and origin.netloc.lower() == connection.headers.get('host', '').lower()
                    and not origin.username and not origin.password and origin.path in ('', '/'))
        except ValueError:
            return False

    async def __call__(self, scope, receive, send):
        if scope['type'] not in ('http', 'websocket'):
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        path = scope['path']
        token = connection.cookies.get(COOKIE)
        authenticated = self.valid(token)

        async def respond(response):
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.headers['Referrer-Policy'] = 'same-origin'
            response.headers['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
            await response(scope, receive, send)

        if scope['type'] == 'websocket':
            if not authenticated or not self.same_origin(connection):
                return await send({'type': 'websocket.close', 'code': 4401})

            async def guarded_receive():
                message = await receive()
                if message['type'] == 'websocket.receive' and not self.valid(token):
                    await send({'type': 'websocket.close', 'code': 4401})
                    return {'type': 'websocket.disconnect', 'code': 4401}
                return message

            return await self.app(scope, guarded_receive, send)

        method = scope['method']
        if path == '/health' and method in ('GET', 'HEAD'):
            return await self.app(scope, receive, send)
        if path == '/auth/login' and method == 'GET':
            return await respond(RedirectResponse('/control', 303) if authenticated else login_page())
        if path == '/auth/login' and method == 'POST':
            if not self.same_origin(connection):
                return await respond(JSONResponse({'error': {'code': 'FORBIDDEN'}}, 403))
            # Bound the entire request body, including chunked uploads.
            body = bytearray()
            while True:
                message = await receive()
                if message['type'] == 'http.disconnect':
                    return
                body.extend(message.get('body', b''))
                if len(body) > 4096:
                    return await respond(Response(status_code=413))
                if not message.get('more_body'):
                    break
            try:
                password = parse_qs(body.decode('utf-8'), max_num_fields=4).get('password', [''])[0]
            except (UnicodeError, ValueError):
                password = ''
            # Global bound cannot be bypassed by spoofing forwarded client-IP headers.
            async with self.login_lock:
                now = time.monotonic()
                while self.failures and self.failures[0] < now - 60:
                    self.failures.popleft()
                if len(self.failures) >= 10:
                    response = login_page('시도가 너무 많습니다. 1분 후 다시 시도해 주세요.')
                    response.status_code = 429
                    response.headers['Retry-After'] = '60'
                    return await respond(response)
                supplied = hashlib.sha256(password.encode()).digest()
                if not hmac.compare_digest(supplied, self.password_digest):
                    self.failures.append(now)
                    return await respond(login_page('비밀번호를 확인해 주세요.'))
                response = RedirectResponse('/control', 303)
                self.cookie(response)
                return await respond(response)

        # Existing REST automation keeps its independent X-API-Key authentication.
        legacy = path.startswith(('/shoecare/', '/winecellar/'))
        legacy_key = connection.headers.get('x-api-key', '')
        api_authenticated = legacy and bool(self.api_key) and hmac.compare_digest(
            legacy_key.encode(), self.api_key.encode())
        if not authenticated and not api_authenticated:
            if method in ('GET', 'HEAD') and not path.startswith(('/api/', '/auth/', '/shoecare/', '/winecellar/')):
                return await respond(RedirectResponse('/auth/login', 303))
            return await respond(JSONResponse({'error': {'code': 'UNAUTHORIZED', 'message': '로그인이 필요합니다.'}}, 401))
        if authenticated and not api_authenticated and method not in ('GET', 'HEAD', 'OPTIONS'):
            if not self.same_origin(connection):
                return await respond(JSONResponse({'error': {'code': 'FORBIDDEN'}}, 403))
        if path == '/auth/logout' and method == 'POST':
            response = RedirectResponse('/auth/login', 303)
            response.delete_cookie(COOKIE, path='/', secure=self.config.secure, httponly=True, samesite='lax')
            return await respond(response)
        if path == '/auth/session' and method == 'GET':
            response = Response(status_code=204)
            self.cookie(response)
            return await respond(response)

        async def authenticated_send(message):
            if message['type'] == 'http.response.start' and authenticated:
                response = Response()
                self.cookie(response)
                headers = [(k, v) for k, v in message.get('headers', []) if k.lower() != b'cache-control']
                headers.extend([(b'cache-control', b'no-store'),
                                (b'x-frame-options', b'DENY')])
                headers.extend((k, v) for k, v in response.raw_headers if k == b'set-cookie')
                message = dict(message, headers=headers)
            await send(message)

        return await self.app(scope, receive, authenticated_send)
