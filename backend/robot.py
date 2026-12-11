"""RoboClaw 로봇 HTTP 채널 프록시. .env의 ROBOTS_JSON으로 다수 로봇을 구성한다.

keti-space 서버가 각 로봇의 RoboClaw HTTP 채널(/health, /status, /task)을 대신 호출한다.
로봇별 토큰은 서버 .env에만 두며 브라우저에는 id와 이름만 노출한다.
참조: A.RobotAI-Robot-RoboClaw docs/HTTP_API.md
"""
import asyncio
import base64
import binascii
import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .paths import PROJECT_ROOT
from .schema import DomainError

ROBOTS_ENV = 'ROBOTS_JSON'
HEALTH_TIMEOUT = 5.0
STATUS_TIMEOUT = 20.0
# 로봇 이동은 몇 분이 걸릴 수 있다. RoboClaw 문서의 클라이언트 권장 180초보다 여유를 둔다.
TASK_TIMEOUT = 190.0
# 스킬 응답의 image_base64는 원본이 그대로 실려온다. 화면 공유 동기화 메시지(64KB 제한)에
# 원본을 싣지 않도록 서버 data/에 파일로 저장하고 ID만 응답·공유 상태에 남긴다.
IMAGE_MAGIC = ((b'\x89PNG\r\n\x1a\n', 'png', 'image/png'), (b'\xff\xd8\xff', 'jpg', 'image/jpeg'))
IMAGE_ID = re.compile(r'^[0-9a-f]{32}\.(png|jpg)$')
MAX_IMAGE_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class Robot:
    id: str
    name: str
    url: str
    readonly_token: str = ''
    control_token: str = ''


class RobotHttpError(Exception):
    """로봇 HTTP 채널 오류. status 0은 연결 실패를 뜻한다."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def load_robots(environ=None):
    """ROBOTS_JSON을 파싱해 로봇 목록을 반환한다. 설정이 없으면 빈 목록."""
    environ = os.environ if environ is None else environ
    raw = environ.get(ROBOTS_ENV)
    if raw is None:
        # python 직접 실행에서도 compose env_file과 같게 프로젝트 .env을 읽는다.
        raw = dotenv_values(PROJECT_ROOT / '.env').get(ROBOTS_ENV)
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        raise ValueError(f'{ROBOTS_ENV}이(가) 올바른 JSON 목록이 아닙니다.') from None
    if not isinstance(items, list):
        raise ValueError(f'{ROBOTS_ENV}은(는) 로봇 객체의 JSON 목록이어야 합니다.')
    robots, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f'{ROBOTS_ENV}의 각 항목은 id, name, url을 가진 객체여야 합니다.')
        robot = Robot(
            id=str(item.get('id', '')).strip(),
            name=str(item.get('name', '')).strip(),
            url=str(item.get('url', '')).strip().rstrip('/'),
            readonly_token=str(item.get('readonly_token') or ''),
            control_token=str(item.get('control_token') or ''),
        )
        if not robot.id or not robot.name or not robot.url:
            raise ValueError(f'{ROBOTS_ENV}의 각 로봇에는 id, name, url이 모두 필요합니다.')
        if not robot.url.startswith(('http://', 'https://')):
            raise ValueError(f'로봇 {robot.id}의 url은 http:// 또는 https://로 시작해야 합니다.')
        if robot.id in seen:
            raise ValueError(f'{ROBOTS_ENV}에 중복된 로봇 id가 있습니다: {robot.id}')
        seen.add(robot.id)
        robots.append(robot)
    return robots


def http_json(robot, method, path, body=None, token='', timeout=STATUS_TIMEOUT):
    """RoboClaw HTTP 채널 하나를 호출하고 JSON 응답을 반환한다. 동기 함수다."""
    payload = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    headers = {'Accept': 'application/json'}
    if payload is not None:
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = Request(robot.url + path, data=payload, method=method, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            data = response.read().decode('utf-8')
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode('utf-8'))
        except (OSError, ValueError):
            detail = {}
        message = detail.get('error') or detail.get('message') or f'로봇이 요청을 거부했습니다 (HTTP {exc.code}).'
        raise RobotHttpError(exc.code, str(message)) from None
    except (URLError, OSError) as exc:
        raise RobotHttpError(0, f'로봇({robot.name}) 서버에 연결하지 못했어요.') from exc
    try:
        return json.loads(data)
    except ValueError:
        raise RobotHttpError(0, '로봇 응답을 해석하지 못했어요.') from None


def robot_domain_error(exc):
    if exc.status == 0:
        return DomainError('ROBOT_UNREACHABLE', exc.message, 502)
    if exc.status in (401, 403):
        # 403은 차단된 스킬일 수 있으므로 로봇이 보낸 사유를 그대로 전달한다.
        return DomainError('ROBOT_REJECTED', f'로봇이 요청을 거부했어요. {exc.message}', 502)
    if exc.status == 429:
        return DomainError('ROBOT_RATE_LIMITED', '로봇이 요청을 너무 많이 받았어요. 잠시 후 다시 시도해 주세요.', 429)
    return DomainError('ROBOT_ERROR', exc.message, 502)


class RobotTaskBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    instruction: str = Field(min_length=1, max_length=2000)
    context: str = Field(default='', max_length=4000)


def default_image_dir():
    return PROJECT_ROOT / 'data' / 'robot_images'


def _save_image(encoded, image_dir: Path):
    """base64 이미지를 검증해 저장하고 'hex32.ext' 파일명을 반환한다."""
    if not isinstance(encoded, str) or not encoded:
        return None
    try:
        data = base64.b64decode(encoded)
    except (ValueError, binascii.Error):
        return None
    if len(data) > MAX_IMAGE_BYTES:
        return None
    for magic, ext, _ in IMAGE_MAGIC:
        if data.startswith(magic):
            image_dir.mkdir(parents=True, exist_ok=True)
            image_id = f'{secrets.token_hex(16)}.{ext}'
            (image_dir / image_id).write_bytes(data)
            return image_id
    return None


def extract_images(result, image_dir: Path):
    """태스크 응답의 skill_results에서 이미지를 꺼내 저장하고 image_id로 바꾼다.

    RoboClaw 스킬(capture_camera_image, get_map_visual, annotate_image 등)은
    결과 JSON에 image_base64를 실어 보낸다. 원문은 응답에서 제거해 브라우저와
    화면 공유 상태가 가벼운 image_id만 다루게 한다.
    """
    if not isinstance(result, dict) or not isinstance(result.get('skill_results'), list):
        return result, []
    saved = []
    for item in result['skill_results']:
        if not isinstance(item, dict):
            continue
        payload = item.get('result_json')
        was_string = isinstance(payload, str)
        if was_string:
            try:
                payload = json.loads(payload)
            except ValueError:
                continue
        if not isinstance(payload, dict):
            continue
        image_id = _save_image(payload.get('image_base64'), image_dir)
        if not image_id:
            continue
        payload.pop('image_base64', None)
        payload['image_id'] = image_id
        saved.append(image_id)
        if was_string:
            item['result_json'] = json.dumps(payload, ensure_ascii=False)
    if saved:
        result = {**result, 'images': saved}
    return result, saved


def install_robot_routes(app: FastAPI, robots=None, fetch=None, image_dir=None):
    """/api/v1/robot 프록시 라우트를 추가한다. robots/fetch/image_dir는 테스트 주입용."""
    robots = load_robots() if robots is None else list(robots)
    by_id = {robot.id: robot for robot in robots}
    call = fetch or http_json
    image_dir = Path(image_dir) if image_dir is not None else default_image_dir()

    def find(robot_id):
        robot = by_id.get(robot_id)
        if robot is None:
            raise DomainError('ROBOT_NOT_FOUND', '등록되지 않은 로봇이에요.', 404)
        return robot

    @app.get('/api/v1/robot/robots', tags=['Robot'])
    async def robot_list():
        # 토큰과 url은 브라우저에 노출하지 않는다.
        return {'data': [{'id': robot.id, 'name': robot.name} for robot in robots]}

    @app.get('/api/v1/robot/robots/{robot_id}/health', tags=['Robot'])
    async def robot_health(robot_id: str):
        robot = find(robot_id)
        try:
            detail = await asyncio.to_thread(call, robot, 'GET', '/health', None,
                                             robot.readonly_token, HEALTH_TIMEOUT)
        except RobotHttpError as exc:
            return {'data': {'online': False, 'reason': exc.message}}
        return {'data': {'online': True, 'detail': detail}}

    @app.get('/api/v1/robot/robots/{robot_id}/status', tags=['Robot'])
    async def robot_status(robot_id: str):
        robot = find(robot_id)
        try:
            result = await asyncio.to_thread(call, robot, 'GET', '/status', None,
                                             robot.readonly_token, STATUS_TIMEOUT)
        except RobotHttpError as exc:
            raise robot_domain_error(exc) from None
        return {'data': result}

    @app.post('/api/v1/robot/robots/{robot_id}/task', tags=['Robot'])
    async def robot_task(robot_id: str, body: RobotTaskBody):
        robot = find(robot_id)
        payload = {'instruction': body.instruction}
        if body.context:
            payload['context'] = body.context
        try:
            result = await asyncio.to_thread(call, robot, 'POST', '/task', payload,
                                             robot.control_token, TASK_TIMEOUT)
        except RobotHttpError as exc:
            raise robot_domain_error(exc) from None
        result, _ = await asyncio.to_thread(extract_images, result, image_dir)
        return {'data': result}

    @app.get('/api/v1/robot/images/{image_id}', tags=['Robot'])
    async def robot_image(image_id: str):
        if not IMAGE_ID.fullmatch(image_id):
            raise DomainError('ROBOT_IMAGE_NOT_FOUND', '이미지를 찾을 수 없어요.', 404)
        path = image_dir / image_id
        if not path.is_file():
            raise DomainError('ROBOT_IMAGE_NOT_FOUND', '이미지를 찾을 수 없어요.', 404)
        media_type = dict((ext, mime) for _, ext, mime in IMAGE_MAGIC)[path.suffix[1:]]
        return FileResponse(path, media_type=media_type, headers={'Cache-Control': 'private, max-age=86400'})
