"""SQLite command journal: persist before dispatch, never replay after restart."""
import json
import os
import sqlite3
import fcntl
import time
from datetime import datetime, timezone
from pathlib import Path

from .schema import DomainError


class Journal:
    def __init__(self, path):
        self._lock = None
        if str(path) != ':memory:':
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor = os.open(target, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(descriptor)
            descriptor = os.open(str(target) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
            self._lock = os.fdopen(descriptor, 'r+')
            try:
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self._lock.close()
                self._lock = None
                raise RuntimeError('다른 백엔드가 같은 명령 저널을 사용 중입니다.') from None
        self.db = sqlite3.connect(str(path))
        self.db.execute('CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, request TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS screen_state (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS concierge_requests (id TEXT PRIMARY KEY, room TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, acknowledged_at TEXT)')
        self.db.execute('DELETE FROM commands WHERE created < ? AND json_extract(result,\'$.status\') IN (\'confirmed\',\'failed\',\'uncertain\')', (time.time() - 7 * 86400,))
        rows = self.db.execute('SELECT id,result FROM commands').fetchall()
        for request_id, raw in rows:
            result = json.loads(raw)
            updated = False
            if isinstance(result.get('created_at'), (int, float)):
                result['created_at'] = datetime.fromtimestamp(result['created_at'], timezone.utc).isoformat()
                updated = True
            if result['status'] in ('queued', 'executing'):
                result.update(status='uncertain', error={'code': 'COMMAND_UNCERTAIN',
                    'message': '서버 재시작 전 명령 결과를 확인할 수 없습니다. 상태를 확인하세요.',
                    'retryable': False, 'details': {} })
                updated = True
            if updated:
                self.db.execute('UPDATE commands SET result=? WHERE id=?', (json.dumps(result), request_id))
        self.db.commit()

    def get(self, request_id):
        row = self.db.execute('SELECT result FROM commands WHERE id=?', (request_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def concierge_list(self):
        cursor = self.db.execute('SELECT * FROM concierge_requests WHERE acknowledged_at IS NULL ORDER BY created_at')
        columns = [column[0] for column in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def concierge_create(self, request_id, room, kind):
        row = self.db.execute('SELECT room,kind FROM concierge_requests WHERE id=?', (request_id,)).fetchone()
        if row and row != (room, kind):
            raise DomainError('REQUEST_ID_CONFLICT', '같은 요청 ID에 다른 내용을 보낼 수 없습니다.', 409)
        self.db.execute('INSERT OR IGNORE INTO concierge_requests VALUES (?,?,?,?,NULL)',
                        (request_id, room, kind, datetime.now(timezone.utc).isoformat()))
        self.db.commit()
        return {'id': request_id}

    def concierge_acknowledge(self, request_id):
        cursor = self.db.execute('UPDATE concierge_requests SET acknowledged_at=COALESCE(acknowledged_at,?) WHERE id=?',
                                 (datetime.now(timezone.utc).isoformat(), request_id))
        if not cursor.rowcount:
            raise DomainError('NOT_FOUND', '요청을 찾을 수 없습니다.', 404)
        self.db.commit()
        return {'id': request_id}

    def insert(self, command):
        request = command.model_dump()
        fingerprint = json.dumps(request['payload'], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        row = self.db.execute('SELECT fingerprint,result FROM commands WHERE id=?', (command.request_id,)).fetchone()
        if row:
            if row[0] != fingerprint:
                raise DomainError('REQUEST_ID_CONFLICT', '같은 요청 ID에 다른 명령을 보낼 수 없습니다.', 409)
            return json.loads(row[1]), False
        result = {'request_id': command.request_id, 'device_id': command.payload.device_id,
                  'action': command.payload.action, 'status': 'queued', 'applied': {}, 'effects': [], 'steps': [],
                  'created_at': datetime.now(timezone.utc).isoformat(), 'error': None}
        self.db.execute('INSERT INTO commands VALUES (?,?,?,?,?)',
            (command.request_id, fingerprint, json.dumps(request, ensure_ascii=False), json.dumps(result, ensure_ascii=False), time.time()))
        self.db.commit()
        return result, True

    def put(self, result):
        self.db.execute('UPDATE commands SET result=? WHERE id=?', (json.dumps(result, ensure_ascii=False), result['request_id']))
        self.db.commit()

    def pending(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT result FROM commands WHERE json_extract(result,'$.status') IN ('queued','executing')")]

    def ui_state(self):
        row = self.db.execute('SELECT value FROM screen_state WHERE id=1').fetchone()
        return json.loads(row[0]) if row else None

    def put_ui_state(self, value):
        self.db.execute('INSERT INTO screen_state(id,value) VALUES (1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value',
                        (json.dumps(value, ensure_ascii=False, allow_nan=False),))
        self.db.commit()

    def recent(self, limit=10):
        return [json.loads(row[0]) for row in self.db.execute('SELECT result FROM commands ORDER BY created DESC LIMIT ?', (limit,))]

    def close(self):
        self.db.close()
        if self._lock is not None:
            self._lock.close()
            self._lock = None
