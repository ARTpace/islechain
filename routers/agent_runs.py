"""Owner-isolated queries and cancellation for persistent Agent runs."""
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.agent_contracts import RunStatus
from core.agent_event_bus import stream_events
from core.agent_store import StoreError
from core.agent_usage import usage_summary
from core import party_engine
from routers.mcp_tools import _canvas_fingerprint, local_request


router = APIRouter(prefix='/api/agent/runs', tags=['agent-runs'], dependencies=[Depends(local_request)])


class CancelRunRequest(BaseModel):
    reason: str = Field(default='', max_length=500)
    canvasFingerprint: str = Field(default='', max_length=180000)


def _manager():
    import main
    return main.AGENT_RUN_MANAGER


def _owner():
    import main
    return main.account_dirname()


def _get_run(owner, run_id):
    record = _manager().get(owner, run_id)
    if record is None:
        raise HTTPException(404, '运行不存在')
    return record


def _party_row(run):
    status = run['status']
    if run.get('cancel_requested') and status != 'cancelled':
        status = 'cancelling'
    return {'run_id': run['id'], 'entry': 'party', 'created_at': (run.get('created_at') or 0) / 1000,
            'status': {'planning': 'running', 'waiting': 'needs_approval', 'done': 'succeeded',
                       'partial': 'failed', 'review_failed': 'failed'}.get(status, status)}


@router.get('')
async def list_runs(
    status: str = '',
    limit: int = Query(default=50, ge=1, le=200),
    include_party: bool = False,
):
    statuses = None
    if status:
        try:
            statuses = {RunStatus(item) for item in status.split(',')}
        except ValueError:
            raise HTTPException(400, '运行状态无效') from None
    try:
        owner = _owner()
        rows = [record.to_dict() for record in _manager().store.list_runs(owner, statuses=statuses, limit=limit)]
        if include_party:
            import main
            party = await asyncio.to_thread(lambda: [_party_row(run) for run in party_engine.owned_runs(main, owner)])
            rows.extend(row for row in party if not statuses or row['status'] in statuses)
            rows.sort(key=lambda row: (-row['created_at'], row['run_id']))
        return {'runs': rows[:limit]}
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/usage')
def get_agent_usage(
    session: str = Query(default='', max_length=160),
    persona: str = Query(default='', max_length=160),
    tool: str = Query(default='', max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    days: int = Query(default=14, ge=1, le=90),
    username: str = Depends(local_request),
):
    import main
    try:
        return usage_summary(main.USER_DATA_DIR, main.account_dirname(username),
                             session=session, persona=persona, tool=tool, limit=limit, days=days)
    except (OSError, ValueError):
        raise HTTPException(503, '暂时无法读取 Agent 用量账本') from None


@router.get('/{run_id}')
async def get_run(run_id: str):
    owner = _owner()
    try:
        return _get_run(owner, run_id).to_dict()
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/{run_id}/events')
async def get_run_events(
    run_id: str,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    source: Literal['agent', 'party'] = 'agent',
):
    owner = _owner()
    if source == 'party':
        import main
        try:
            run = party_engine.load_run(main, run_id)
        except (OSError, ValueError, party_engine.PartyError):
            raise HTTPException(404, '运行不存在') from None
        if run.get('options', {}).get('account') != owner:
            raise HTTPException(404, '运行不存在')
        row = _party_row(run)
        events = [{'type': 'party_status', 'status': row['status'], 'created_at': row['created_at'], 'cursor': 1}]
        events.extend({'type': 'party_step', 'step_id': step['id'], 'name': step['title'],
                       'status': step['status'], 'cursor': cursor}
                      for cursor, step in enumerate(run.get('steps', ()), 2))
        return {'events': events[after:after + limit]}
    try:
        _get_run(owner, run_id)
        return {'events': _manager().events(owner, run_id, after=after, limit=limit)}
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/events/stream')
async def stream_agent_events(username: str = Depends(local_request)):
    import main

    owner = main.account_dirname(username)
    event_bus = _manager().store.event_bus

    return StreamingResponse(stream_events(event_bus, owner, include_shared=True), media_type='text/event-stream', headers={
        'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no',
    })


@router.post('/{run_id}/cancel')
async def cancel_run(run_id: str, payload: CancelRunRequest):
    owner = _owner()
    try:
        _get_run(owner, run_id)
        record = _manager().cancel(owner, run_id, payload.reason.strip())
        result = record.to_dict()
        expected = record.target.get('canvas_fingerprint')
        try:
            supplied = _canvas_fingerprint(payload.canvasFingerprint) if payload.canvasFingerprint else ''
        except ValueError:
            supplied = ''
        result['canvas_matches'] = bool(expected and supplied and supplied == expected)
        return result
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/{run_id}/report')
async def get_run_report(run_id: str):
    owner = _owner()
    try:
        record = _get_run(owner, run_id)
        return {'run': record.to_dict(), 'report': _manager().report(owner, run_id)}
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/{run_id}/recovery')
async def get_run_recovery(run_id: str):
    owner = _owner()
    try:
        _get_run(owner, run_id)
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None
    try:
        _manager().store.assert_resumable(run_id, owner)
        return {'resumable': True, 'reason': ''}
    except StoreError as exc:
        return {'resumable': False, 'reason': str(exc)}
