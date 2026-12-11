"""Exercise the real server gate with fake devices, without network access."""
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.runtime import Backend
from backend.server import Settings, create_app
from backend.web_auth import AuthConfig, COOKIE, YEAR
from test_backend import FakeWorker

PASSWORD = 'a-long-test-password'
SECRET = 'a-test-signing-secret-with-at-least-32-characters'
ORIGIN = {'Origin': 'https://testserver'}


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    build = tmp_path / 'frontend'
    build.mkdir()
    (build / 'index.html').write_text('PRIVATE APPLICATION SHELL')
    (build / 'private.js').write_text('PRIVATE APPLICATION CODE')
    monkeypatch.setenv('BACKEND_FRONTEND_DIR', str(build))
    clients = []

    def make(password=PASSWORD, secret=SECRET, secure=True):
        settings = Settings(device_id='test', api_key='legacy-key', web_auth=AuthConfig(password, secret, secure))
        app = create_app(settings, FakeWorker, backend_factory=lambda w, s: Backend(w, s, journal_path=':memory:', poll_interval=0))
        client = TestClient(app, base_url='https://testserver' if secure else 'http://testserver', follow_redirects=False)
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in reversed(clients):
        client.__exit__(None, None, None)


def login(client, password=PASSWORD):
    return client.post('/auth/login', data={'password': password}, headers=ORIGIN)


@pytest.mark.parametrize('path', ['/', '/control', '/dashboard', '/index.html', '/private.js', '/docs', '/openapi.json'])
def test_private_ui_and_assets_never_served_before_login(make_client, path):
    client = make_client()
    response = client.get(path)
    assert response.status_code == 303
    assert response.headers['location'] == '/auth/login'
    assert 'PRIVATE' not in response.text
    assert response.headers['cache-control'] == 'no-store'


def test_login_api_websocket_and_cookie_flags(make_client):
    client = make_client()
    assert client.get('/auth/login').status_code == 200
    assert client.get('/health').json() == {'alive': True}
    assert client.get('/api/v1/state').status_code == 401
    assert client.get('/auth/session').status_code == 401
    assert login(client, 'wrong').status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('wss://testserver/api/v1/ws', headers=ORIGIN):
            pass
    response = login(client)
    assert response.status_code == 303
    cookie = response.headers['set-cookie']
    for flag in ['HttpOnly', 'Secure', 'SameSite=lax', f'Max-Age={YEAR}', 'Path=/']:
        assert flag in cookie
    assert PASSWORD not in cookie
    assert client.get('/control').text == 'PRIVATE APPLICATION SHELL'
    assert client.get('/private.js').text == 'PRIVATE APPLICATION CODE'
    assert client.get('/api/v1/state').status_code == 200
    with client.websocket_connect('wss://testserver/api/v1/ws', headers=ORIGIN) as ws:
        assert ws.receive_json()['type'] == 'state.snapshot'


def test_sessions_survive_restart_and_rotate_with_password_or_key(make_client):
    first = make_client()
    login(first)
    token = first.cookies.get(COOKIE)
    for kwargs, expected in [({}, 200), ({'password': 'different-long-password'}, 401),
                             ({'secret': SECRET + '-rotated'}, 401)]:
        client = make_client(**kwargs)
        response = client.get('/api/v1/state', headers={'Cookie': f'{COOKIE}={token}'})
        assert response.status_code == expected


def test_tamper_expiry_and_rolling_extension(make_client, monkeypatch):
    client = make_client()
    login(client)
    token = client.cookies.get(COOKIE)
    client.cookies.clear()
    assert client.get('/api/v1/state', headers={'Cookie': f'{COOKIE}={token}x'}).status_code == 401
    now = time.time()
    monkeypatch.setattr('backend.web_auth.time.time', lambda: now + 86400)
    response = client.get('/auth/session', headers={'Cookie': f'{COOKIE}={token}'})
    assert response.status_code == 204
    renewed = client.cookies.get(COOKIE)
    assert int(renewed.split('.')[0]) > int(token.split('.')[0])
    client.cookies.clear()
    monkeypatch.setattr('backend.web_auth.time.time', lambda: now + YEAR + 1)
    assert client.get('/api/v1/state', headers={'Cookie': f'{COOKIE}={token}'}).status_code == 401


def test_cross_origin_login_writes_and_websocket_rejected(make_client):
    client = make_client()
    for origin in ({}, {'Origin': 'https://evil.example'}, {'Origin': 'http://testserver'}):
        assert client.post('/auth/login', data={'password': PASSWORD}, headers=origin).status_code == 403
    login(client)
    assert client.post('/api/v1/commands', json={}, headers={'Origin': 'https://evil.example'}).status_code == 403
    for origin in ({}, {'Origin': 'https://evil.example'}):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect('wss://testserver/api/v1/ws', headers=origin):
                pass


def test_legacy_key_does_not_bypass_ui_or_v1_gate(make_client):
    client = make_client()
    headers = {'X-API-Key': 'legacy-key'}
    assert client.get('/shoecare/connection', headers=headers).status_code == 200
    assert client.get('/shoecare/connection').status_code == 401
    assert client.get('/api/v1/state', headers=headers).status_code == 401
    assert client.get('/control', headers=headers).status_code == 303


def test_logout_clears_browser_login(make_client):
    client = make_client()
    login(client)
    assert client.post('/auth/logout', headers=ORIGIN).status_code == 303
    assert not client.cookies.get(COOKIE)
    assert client.get('/api/v1/state').status_code == 401


def test_failed_attempts_limited_and_recover(make_client, monkeypatch):
    client = make_client()
    for _ in range(10):
        assert login(client, 'wrong').status_code == 401
    response = login(client)
    assert response.status_code == 429
    assert response.headers['retry-after'] == '60'
    now = time.monotonic()
    monkeypatch.setattr('backend.web_auth.time.monotonic', lambda: now + 61)
    assert login(client).status_code == 303


def test_bounded_login_body_and_loopback_cookie(make_client):
    client = make_client(secure=False)
    origin = {'Origin': 'http://testserver'}
    assert client.post('/auth/login', content='x' * 4097, headers=origin).status_code == 413
    response = client.post('/auth/login', data={'password': PASSWORD}, headers=origin)
    assert response.status_code == 303
    assert 'Secure' not in response.headers['set-cookie']
    assert client.get('/api/v1/state').status_code == 200


def test_production_settings_require_secrets(monkeypatch):
    monkeypatch.setenv('WEB_PASSWORD', '')
    monkeypatch.setenv('WEB_SESSION_SECRET', '')
    with pytest.raises(ValueError, match='WEB_PASSWORD'):
        Settings.from_env()


def test_concierge_websocket_requires_login_and_same_origin(make_client):
    client = make_client()
    url = 'wss://testserver/api/v1/concierge/ws'
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(url, headers=ORIGIN):
            pass
    login(client)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(url, headers={'Origin': 'https://evil.example'}):
            pass
    with client.websocket_connect(url, headers=ORIGIN) as ws:
        assert ws.receive_json() == {'type': 'concierge.requests', 'data': []}
