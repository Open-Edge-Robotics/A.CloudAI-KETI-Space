"""RoboClaw 프록시 라우트와 ROBOTS_JSON 구성 파싱 테스트."""
import base64
import json

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

import backend.robot as robot_module
from backend.robot import Robot, RobotHttpError, install_robot_routes, load_robots
from backend.schema import DomainError

ROBOTS = [
    Robot(id='butler1', name='1호 로봇', url='http://192.168.0.10:8080',
          readonly_token='read-token', control_token='write-token'),
    Robot(id='butler2', name='2호 로봇', url='http://192.168.0.11:8080'),
]

PNG_BYTES = b'\x89PNG\r\n\x1a\n' + b'fake-pixel-data'


def make_client(fetch, image_dir=None):
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse(status_code=exc.status, content={'error': exc.public()})

    install_robot_routes(app, robots=ROBOTS, fetch=fetch, image_dir=image_dir)
    return TestClient(app)


def test_robot_list_exposes_only_id_and_name():
    client = make_client(lambda *args, **kwargs: {})
    data = client.get('/api/v1/robot/robots').json()['data']
    assert data == [{'id': 'butler1', 'name': '1호 로봇'}, {'id': 'butler2', 'name': '2호 로봇'}]


def test_task_forwards_instruction_with_control_token_and_returns_payload():
    calls = []

    def fetch(robot, method, path, body=None, token='', timeout=0):
        calls.append({'robot': robot.id, 'method': method, 'path': path, 'body': body, 'token': token})
        return {'success': True, 'message': '거실에 도착했습니다'}

    client = make_client(fetch)
    response = client.post('/api/v1/robot/robots/butler1/task', json={'instruction': '거실로 이동해'})
    assert response.status_code == 200
    assert response.json()['data'] == {'success': True, 'message': '거실에 도착했습니다'}
    assert calls == [{'robot': 'butler1', 'method': 'POST', 'path': '/task',
                      'body': {'instruction': '거실로 이동해'}, 'token': 'write-token'}]


def test_health_offline_robot_reports_reason_without_error_status():
    def fetch(robot, method, path, body=None, token='', timeout=0):
        raise RobotHttpError(0, '로봇(1호 로봇) 서버에 연결하지 못했어요.')

    client = make_client(fetch)
    response = client.get('/api/v1/robot/robots/butler1/health')
    assert response.status_code == 200
    assert response.json()['data'] == {'online': False,
                                       'reason': '로봇(1호 로봇) 서버에 연결하지 못했어요.'}


def test_status_uses_readonly_token():
    calls = []

    def fetch(robot, method, path, body=None, token='', timeout=0):
        calls.append(token)
        return {'battery': 88}

    client = make_client(fetch)
    assert client.get('/api/v1/robot/robots/butler1/status').json()['data'] == {'battery': 88}
    assert calls == ['read-token']


def test_task_errors_map_to_domain_errors():
    def fetch(robot, method, path, body=None, token='', timeout=0):
        raise RobotHttpError(403, '차단된 스킬입니다')

    client = make_client(fetch)
    response = client.post('/api/v1/robot/robots/butler1/task', json={'instruction': 'x'})
    assert response.status_code == 502
    error = response.json()['error']
    assert error['code'] == 'ROBOT_REJECTED'
    assert '차단된 스킬입니다' in error['message']


def test_unknown_robot_returns_404():
    client = make_client(lambda *args, **kwargs: {})
    response = client.post('/api/v1/robot/robots/ghost/task', json={'instruction': 'x'})
    assert response.status_code == 404
    assert response.json()['error']['code'] == 'ROBOT_NOT_FOUND'


def test_task_rejects_empty_instruction():
    client = make_client(lambda *args, **kwargs: {})
    assert client.post('/api/v1/robot/robots/butler1/task', json={'instruction': ''}).status_code == 422


def test_task_extracts_images_and_serves_them_by_id(tmp_path):
    encoded = base64.b64encode(PNG_BYTES).decode()
    skill_result = {'success': True, 'message': '캡처했습니다', 'image_base64': encoded}

    def fetch(robot, method, path, body=None, token='', timeout=0):
        return {'success': True, 'message': '사진을 찍었습니다',
                'skill_results': [{'skill_name': 'capture_camera_image',
                                   'result_json': json.dumps(skill_result, ensure_ascii=False)}]}

    client = make_client(fetch, image_dir=tmp_path)
    response = client.post('/api/v1/robot/robots/butler1/task', json={'instruction': '사진 찍어줘'})
    data = response.json()['data']
    assert len(data['images']) == 1
    image_id = data['images'][0]
    assert image_id.endswith('.png')
    stored = json.loads(data['skill_results'][0]['result_json'])
    # 원본 base64는 응답에서 제거되고 image_id만 남는다.
    assert 'image_base64' not in stored and stored['image_id'] == image_id
    assert 'image_base64' not in json.dumps(data)
    assert (tmp_path / image_id).read_bytes() == PNG_BYTES
    image = client.get(f'/api/v1/robot/images/{image_id}')
    assert image.status_code == 200
    assert image.headers['content-type'].startswith('image/png')
    assert image.content == PNG_BYTES


def test_task_without_images_returns_untouched_payload(tmp_path):
    def fetch(robot, method, path, body=None, token='', timeout=0):
        return {'success': True, 'message': '상태입니다', 'skill_results': [
            {'skill_name': 'get_status', 'result_json': '{"success": true, "message": "ok"}'}]}

    client = make_client(fetch, image_dir=tmp_path)
    data = client.post('/api/v1/robot/robots/butler1/task', json={'instruction': '상태'}).json()['data']
    assert 'images' not in data
    assert not list(tmp_path.iterdir())


def test_image_endpoint_rejects_unknown_and_invalid_ids(tmp_path):
    client = make_client(lambda *args, **kwargs: {}, image_dir=tmp_path)
    assert client.get('/api/v1/robot/images/00000000000000000000000000000000.png').status_code == 404
    assert client.get('/api/v1/robot/images/../../etc/passwd').status_code == 404
    assert client.get('/api/v1/robot/images/not-a-uuid.png').status_code == 404


def test_load_robots_parses_env_json():
    raw = json.dumps([{'id': 'a', 'name': '로봇 A', 'url': 'http://10.0.0.1:8080/',
                       'readonly_token': 'r', 'control_token': 'w'}], ensure_ascii=False)
    robots = load_robots({'ROBOTS_JSON': raw})
    assert robots == [Robot('a', '로봇 A', 'http://10.0.0.1:8080', 'r', 'w')]


def test_load_robots_without_config_reads_project_env_file(tmp_path, monkeypatch):
    monkeypatch.setattr(robot_module, 'PROJECT_ROOT', tmp_path)
    (tmp_path / '.env').write_text(
        'ROBOTS_JSON=[{"id":"b","name":"로봇 B","url":"http://10.0.0.2:8080"}]\n', encoding='utf-8')
    assert load_robots({}) == [Robot('b', '로봇 B', 'http://10.0.0.2:8080', '', '')]


def test_load_robots_absent_config_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(robot_module, 'PROJECT_ROOT', tmp_path)
    assert load_robots({}) == []


@pytest.mark.parametrize('raw, reason', [
    ('{', 'JSON'),
    ('{"id":"a"}', '목록'),
    ('[{"id":"a","name":"n","url":"ftp://x"}]', 'http'),
    ('[{"name":"n","url":"http://x"}]', '필요'),
    ('[{"id":"a","name":"n","url":"http://x"},{"id":"a","name":"m","url":"http://y"}]', '중복'),
])
def test_load_robots_rejects_invalid_config(raw, reason, tmp_path, monkeypatch):
    monkeypatch.setattr(robot_module, 'PROJECT_ROOT', tmp_path)
    with pytest.raises(ValueError, match=reason):
        load_robots({'ROBOTS_JSON': raw})


def test_install_routes_wires_robot_proxy(monkeypatch):
    """/api/v1 라우트 설치 시 로봇 프록시가 함께 마운트되는지 확인한다."""
    monkeypatch.setattr(robot_module, 'load_robots', lambda environ=None: ROBOTS)
    monkeypatch.setattr(robot_module, 'http_json',
                        lambda robot, method, path, body=None, token='', timeout=0: {'success': True})
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse(status_code=exc.status, content={'error': exc.public()})

    from backend.routes import install_routes
    install_routes(app)
    client = TestClient(app)
    assert [robot['id'] for robot in client.get('/api/v1/robot/robots').json()['data']] == ['butler1', 'butler2']
    assert client.post('/api/v1/robot/robots/butler1/task',
                       json={'instruction': '거실로 이동해'}).json()['data'] == {'success': True}
