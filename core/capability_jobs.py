"""Job records for capabilities that run in-process.

Cutout needs its own service because several backends arbitrate; the rest only
need the same store, lock and TTL, so this module keeps them from each
re-inventing `_finish`. One JSON per job under the owner's account, same as
`core.agent_jobs`: a job id never resolves across accounts.
"""
from __future__ import annotations

import time

from core import agent_jobs


def submit(owner: str, capability: str, source, params: dict | None = None,
           ref: str = '', retry: bool = False) -> tuple[dict, bool]:
    """Create or reuse a job. Returns (record, created)."""
    payload = params or {}
    raw = source if isinstance(source, bytes) else str(source or '').encode('utf-8')
    digest = agent_jobs.source_hash(raw)
    params_digest = agent_jobs.params_hash(payload)
    job_id = agent_jobs.new_id(owner, digest, params_digest)
    with agent_jobs.job_lock(owner, job_id):
        record = agent_jobs.read(owner, job_id)
        if record is not None:
            record = agent_jobs.expire(record)
            if record.get('status') in (agent_jobs.ACTIVE | agent_jobs.TERMINAL) and not retry:
                return record, False
        record = {
            'id': job_id,
            'owner': owner,
            'capability': capability,
            'status': 'submitting',
            'attempt': agent_jobs.new_attempt(),
            'progress': {'stage': 'submitting', 'label': '已排队'},
            'artifacts': [],
            'error': '',
            'created_at': time.time(),
            'source_digest': digest,
            'params_digest': params_digest,
            'ref': ref,
            'params': payload,
        }
        agent_jobs.write(owner, job_id, record)
        return record, True


def mark(owner: str, job_id: str, attempt: str, status: str, label: str = '', **extra) -> dict | None:
    """Move a job to a non-terminal state without clobbering a newer attempt."""
    with agent_jobs.job_lock(owner, job_id):
        current = agent_jobs.read(owner, job_id) or {}
        if current.get('attempt') not in (None, attempt):
            return current
        progress = {'stage': status, 'label': label or status}
        return agent_jobs.write(owner, job_id, {**current, **extra, 'status': status, 'progress': progress})


def finish(owner: str, job_id: str, attempt: str, artifacts: list[dict] | None = None,
           label: str = '完成', **extra) -> dict:
    with agent_jobs.job_lock(owner, job_id):
        current = agent_jobs.read(owner, job_id) or {}
        if current.get('attempt') not in (None, attempt):
            # A newer attempt is running: keep this attempt's files, do not overwrite state.
            return agent_jobs.write(owner, job_id, {**current,
                                                    'status': current.get('status') or 'superseded'})
        return agent_jobs.write(owner, job_id, {
            **current, 'id': job_id, 'owner': owner, 'attempt': attempt, 'status': 'done',
            'error': '', 'artifacts': artifacts or [], 'progress': {'stage': 'done', 'label': label, 'value': 100},
            **extra,
        })


def fail(owner: str, job_id: str, attempt: str, message: str, code: str = '') -> dict:
    with agent_jobs.job_lock(owner, job_id):
        current = agent_jobs.read(owner, job_id) or {}
        if current.get('attempt') not in (None, attempt):
            return current
        record = agent_jobs.write(owner, job_id, {
            **current, 'status': 'error', 'error': str(message)[:500],
            'progress': {'stage': 'error', 'label': '失败'},
        })
    if code:
        record['code'] = code
    return record
