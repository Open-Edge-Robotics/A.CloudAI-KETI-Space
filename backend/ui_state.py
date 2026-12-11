"""Shared screen state. UI patches never enter the physical-command queue."""
import copy
import json
import re
from uuid import UUID

from .schema import DomainError

DEFAULT_UI = {'shell.path': '/control', 'control.device': 'shoecare'}
KEY = re.compile(r'^(shell|control|shoe|wine|settings|records|pages|toast|robot)\.[A-Za-z0-9_.-]{1,110}$')


def apply_patch(current, message):
    def invalid():
        raise DomainError('INVALID_ARGUMENT', '화면 동기화 메시지를 확인하세요.')
    if not isinstance(message, dict) or set(message) - {'type', 'client_id', 'mutation_id', 'changes', 'remove_prefixes'}:
        invalid()
    if message.get('type') != 'ui.patch':
        invalid()
    for key in ('client_id', 'mutation_id'):
        try:
            UUID(message[key])
        except (KeyError, ValueError, TypeError, AttributeError):
            invalid()
    changes = message.get('changes', {})
    prefixes = message.get('remove_prefixes', [])
    if not isinstance(changes, dict) or len(changes) > 100 or not isinstance(prefixes, list) or len(prefixes) > 10:
        invalid()
    if any(not isinstance(key, str) or not KEY.fullmatch(key) for key in changes):
        invalid()
    if any(not isinstance(prefix, str) or not prefix.endswith('.') or not KEY.fullmatch(prefix + 'reset') for prefix in prefixes):
        invalid()
    result = {key: copy.deepcopy(value) for key, value in current.items() if not any(key.startswith(prefix) for prefix in prefixes)}
    result.update(copy.deepcopy(changes))
    for key, value in DEFAULT_UI.items():
        result.setdefault(key, value)
    path = result.get('shell.path', '/control')
    if not isinstance(path, str) or len(path) > 200 or path.split('?')[0] not in ('/dashboard', '/control', '/concierge', '/robot'):
        invalid()
    if result.get('control.device', 'shoecare') not in ('shoecare', 'winecellar'):
        invalid()
    try:
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        invalid()
    if len(result) > 300 or len(encoded.encode('utf-8')) > 256000:
        invalid()
    return result
