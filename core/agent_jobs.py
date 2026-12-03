"""Long-running capability jobs: one JSON per job under the owner's account.

Every job is scoped to an owner, so a job id never resolves across accounts.
Writes are atomic and guarded by a cross-process file lock, because the desktop
app and the LAN-shared instance can both touch the same job directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SCHEME = 'v1'
TTL_SECONDS = 1800
ACTIVE = {'queued', 'submitting', 'processing', 'needs_approval'}
TERMINAL = {'done', 'error', 'cancelled', 'superseded'}
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def account_name(owner: str) -> str:
    """Reuse the app's account directory so job output sits beside normal media."""
    try:
        import main
        return main.account_dirname(owner)
    except Exception:
        return re.sub(r'[^\w.-]', '_', str(owner or 'local'))[:64] or 'local'


def jobs_dir(owner: str) -> Path:
    from core.user_paths import user_data_dir
    path = Path(user_data_dir()) / 'accounts' / account_name(owner) / 'jobs'
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_path(owner: str, job_id: str) -> Path:
    return jobs_dir(owner) / (job_id + '.json')


def source_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def params_hash(params: dict) -> str:
    payload = json.dumps(params or {}, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:32]


def new_id(owner: str, source_digest: str, params_digest: str) -> str:
    raw = f'{owner}|{source_digest}|{params_digest}|{SCHEME}'
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def new_attempt() -> str:
    return os.urandom(16).hex()


def _write(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def _thread_lock(key: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


@contextmanager
def job_lock(owner: str, job_id: str):
    """Thread lock then OS file lock: one writer across threads and processes."""
    path = jobs_dir(owner) / (job_id + '.lock')
    local = _thread_lock(str(path))
    with local:
        handle = path.open('a+b')
        try:
            _lock_file(handle)
            yield
        finally:
            try:
                _unlock_file(handle)
            finally:
                handle.close()


def _lock_file(handle) -> None:
    if os.name == 'nt':
        import msvcrt
        handle.seek(0)
        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                return
            except OSError:
                time.sleep(0.05)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)


def _unlock_file(handle) -> None:
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def read(owner: str, job_id: str) -> dict | None:
    try:
        return json.loads(job_path(owner, job_id).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def write(owner: str, job_id: str, record: dict) -> dict:
    record = {**record, 'updated_at': time.time()}
    _write(job_path(owner, job_id), record)
    return record


def update(owner: str, job_id: str, **patch) -> dict | None:
    record = read(owner, job_id)
    if record is None:
        return None
    record.update(patch)
    return write(owner, job_id, record)


def expire(record: dict) -> dict:
    """A job stuck past the TTL becomes an error instead of hanging forever."""
    if record.get('status') in ACTIVE and time.time() - float(record.get('created_at') or 0) > TTL_SECONDS:
        record = {**record, 'status': 'error', 'error': '任务超过 30 分钟未完成，可能已中断，请重试'}
    return record


def artifact_path(owner: str, url: str) -> Path | None:
    """Resolve an /output/... URL to a file belonging to this account."""
    if not isinstance(url, str) or not url.startswith('/output/'):
        return None
    from core.user_paths import user_data_dir
    rel = url[len('/output/'):].lstrip('/')
    if not rel.startswith(account_name(owner) + '/'):
        return None  # other accounts' media never resolves
    root = (Path(user_data_dir()) / 'output').resolve()
    target = (root / rel).resolve()
    if root not in target.parents:
        return None
    return target if target.is_file() else None


def public(record: dict) -> dict:
    """Job view for tool results: no absolute paths, no internal server addresses."""
    keep = ('id', 'status', 'backend', 'engine', 'attempt', 'progress', 'artifacts', 'error', 'note')
    view = {key: record.get(key) for key in keep if record.get(key) not in (None, '', [])}
    view['status'] = record.get('status', 'unknown')
    return view
