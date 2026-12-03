"""Persist the bounded text history for a canvas persona delegation."""

import json
import re
import uuid
from hashlib import sha256
from pathlib import Path
from threading import Lock

from core.generation_data import sanitize
from core.json_store import atomic_write_json


MAX_TURNS = 6
MAX_TEXT_CHARS = 2000
_MAX_SESSION_BYTES = 160 * 1024
_SESSION_ID = re.compile(r'[a-f0-9]{32}')


class DelegationError(ValueError):
    pass


class DelegatedSession:
    _active = set()
    _lock = Lock()

    def __init__(self, root, *, owner, canvas, parent, member, session_id=None, latest=False, readonly=False):
        scope = json.dumps([owner, canvas, parent, member], ensure_ascii=False)
        key = sha256(scope.encode('utf-8')).hexdigest()
        directory = Path(root).resolve() / 'agent-delegations' / key
        self._latest = directory / 'latest.json'
        if latest:
            if session_id is not None:
                raise DelegationError('请选择按子会话 ID 续聊或继续最近的子会话')
            try:
                with self._latest.open('rb') as stream:
                    session_id = json.loads(stream.read(128))
                if not isinstance(session_id, str):
                    raise ValueError
            except (OSError, ValueError):
                raise DelegationError('没有可继续的子会话') from None
        if session_id is not None and (not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id)):
            raise DelegationError('子会话不存在或无权访问')
        self.session_id = session_id or uuid.uuid4().hex
        self.readonly = bool(readonly)
        self.history = []
        self._closed = False
        self._entered = False
        self._resume = session_id is not None
        self._path = directory / f'{self.session_id}.json'

    def __enter__(self):
        # One turn at a time per child within the local FastAPI process.
        with self._lock:
            if self._path in self._active:
                raise DelegationError('该子会话正在执行，请等待当前轮结束')
            self._active.add(self._path)
            self._entered = True
        try:
            if not self._resume:
                return self
            with self._path.open('rb') as stream:
                raw = stream.read(_MAX_SESSION_BYTES + 1)
            if len(raw) > _MAX_SESSION_BYTES:
                raise ValueError
            state = json.loads(raw)
            readonly, history = state['readonly'], state['history']
            if not isinstance(readonly, bool) or not isinstance(history, list) or len(history) % 2:
                raise ValueError
            if state.get('closed') is True:
                raise DelegationError('子会话已结束，请新建委派')
            if readonly and not self.readonly:
                raise DelegationError('只读子会话可以继续回答，写入任务请新建委派')
            for index, item in enumerate(history[-2 * MAX_TURNS:]):
                role, content = item['role'], item['content']
                if role != ('assistant' if index % 2 else 'user') or not isinstance(content, str):
                    raise ValueError
                self.history.append({'role': role, 'content': content[:MAX_TEXT_CHARS]})
            return self
        except DelegationError:
            self.__exit__()
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.__exit__()
            raise DelegationError('子会话不存在或无权访问') from None

    def __exit__(self, *_):
        with self._lock:
            self._active.discard(self._path)
            self._entered = False

    def append(self, task, reply, *, secrets=()):
        if self._closed:
            raise DelegationError('子会话已结束，请新建委派')
        def safe_text(text):
            for secret in secrets:
                if isinstance(secret, str) and len(secret) >= 8:
                    text = text.replace(secret, '[隐藏]')
            return sanitize(text)[:MAX_TEXT_CHARS]

        history = [*self.history,
                   {'role': 'user', 'content': safe_text(task)},
                   {'role': 'assistant', 'content': safe_text(reply)}]
        atomic_write_json(self._path, {'readonly': self.readonly, 'history': history[-2 * MAX_TURNS:]})
        atomic_write_json(self._latest, self.session_id)

    def close(self):
        """Keep the bounded history and end future turns in this session."""
        if not self._resume or not self._entered:
            raise DelegationError('子会话不存在或无权访问')
        atomic_write_json(self._path, {'readonly': self.readonly, 'history': self.history, 'closed': True})
        self._closed = True
