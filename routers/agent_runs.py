"""Owner-isolated queries and cancellation for persistent Agent runs."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.agent_contracts import RunStatus
from core.agent_store import StoreError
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


@router.get('')
async def list_runs(
    status: str = '',
    limit: int = Query(default=50, ge=1, le=200),
):
    statuses = None
    if status:
        try:
            statuses = {RunStatus(item) for item in status.split(',')}
        except ValueError:
            raise HTTPException(400, '运行状态无效') from None
    try:
        return {'runs': [record.to_dict() for record in
                         _manager().store.list_runs(_owner(), statuses=statuses, limit=limit)]}
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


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
):
    owner = _owner()
    try:
        _get_run(owner, run_id)
        return {'events': _manager().events(owner, run_id, after=after, limit=limit)}
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None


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
