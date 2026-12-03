"""设备配对 API：电脑上出码看设备，手机上凭码换令牌。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import main as _main
from core import devices, lan_sharing

router = APIRouter(prefix='/api/devices', tags=['devices'])


def _user(request: Request):
    _main.ensure_same_origin_request(request)
    return _main.require_valid_token(_main.request_auth_token(request))


class PairPayload(BaseModel):
    code: str = Field(min_length=1, max_length=12)
    name: str = Field(default='', max_length=40)


def _urls(request: Request):
    port = request.url.port or 7000
    rows = []
    try:
        for item in lan_sharing.network_addresses():
            address = item.get('address') if isinstance(item, dict) else str(item)
            if address:
                rows.append('http://%s:%d/static/app/mobile.html' % (address, port))
    except Exception:
        rows = []
    return rows[:6]


@router.get('')
async def list_devices(request: Request):
    username = _user(request)
    return {'devices': devices.list_devices(username)}


@router.post('/pair-code')
async def pair_code(request: Request):
    username = _user(request)
    code = devices.issue_code(username)
    return {**code, 'urls': _urls(request),
            'local_url': 'http://127.0.0.1:%d/static/app/mobile.html' % (request.url.port or 7000)}


@router.post('/pair')
async def pair(request: Request, payload: PairPayload):
    # 手机在局域网里，Origin 和主机不同；这里靠一次性配对码 + 频率限制把关
    ip = (request.client.host if request.client else '') or ''
    try:
        token, row = devices.pair(payload.code, payload.name, ip=ip)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'token': token, 'username': row.get('user') or '',
            'device': devices.public(row)}


@router.delete('/{device_id}')
async def revoke(request: Request, device_id: str):
    username = _user(request)
    try:
        return devices.revoke(username, device_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post('/revoke-all')
async def revoke_all(request: Request):
    username = _user(request)
    return devices.revoke_all(username)
