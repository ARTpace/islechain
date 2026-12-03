"""多通道会话 API：通道增删改、探测、手动拉取、会话列表与正文、手动发送。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import main as _main
from core import channels

router = APIRouter(prefix='/api/channels', tags=['channels'])


def _user(request: Request):
    _main.ensure_same_origin_request(request)
    return _main.require_valid_token(_main.request_auth_token(request))


class ChannelPayload(BaseModel):
    id: str = Field(default='', max_length=32)
    kind: str = Field(default='telegram', max_length=20)
    name: str = Field(default='', max_length=40)
    token: str = Field(default='', max_length=200)
    enabled: bool | None = None
    auto_reply: bool | None = None
    persona_id: str = Field(default='', max_length=200)
    clear_token: bool = False


class SendPayload(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def _sync_llm(channel):
    """给同步的 poll_once 用的同步包装：在线程里跑一次无工具对话。"""
    from routers.canvas_tasks import canvas_llm
    preferred = {}
    if channel.get('persona_id'):
        try:
            from routers.ability_packs import resolve_persona
            role = resolve_persona(channel['persona_id']) or {}
            preferred = role.get('preferred_chat_model') or {}
        except Exception:
            preferred = {}

    def call(messages, system_prompt):
        last = next((item['content'] for item in reversed(messages) if item['role'] == 'user'), '')
        request = _main.CanvasLLMRequest(
            message=(last or '在吗')[:20000], system_prompt=system_prompt,
            messages=messages[:-1] if messages else [],
            provider=preferred.get('provider') or 'comfly', model=preferred.get('model') or '',
        )
        reply = asyncio.run(canvas_llm(request))
        return str((reply or {}).get('text') or '')[:3900]

    return call


@router.get('')
async def list_channels(request: Request):
    _user(request)
    return {'channels': channels.list_channels(), 'kinds': sorted(channels.KINDS)}


@router.post('')
async def save_channel(request: Request, payload: ChannelPayload):
    _user(request)
    try:
        record = channels.save_channel(payload.model_dump(), channel_id=payload.id)
    except channels.ChannelError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'channel': record}


@router.delete('/{channel_id}')
async def remove_channel(request: Request, channel_id: str):
    _user(request)
    try:
        return channels.delete_channel(channel_id)
    except channels.ChannelError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post('/{channel_id}/probe')
async def probe(request: Request, channel_id: str):
    _user(request)
    try:
        result = await asyncio.to_thread(channels.telegram_probe, channel_id)
    except channels.ChannelError as exc:
        channels.set_error(channel_id, str(exc))
        raise HTTPException(422, str(exc)) from exc
    channels.set_error(channel_id, '')
    return result


@router.post('/{channel_id}/poll')
async def poll(request: Request, channel_id: str):
    _user(request)
    channel = channels.get_channel(channel_id)
    if channel is None:
        raise HTTPException(404, '通道不存在')
    llm = _sync_llm(channel) if channel.get('auto_reply') else None
    try:
        result = await asyncio.to_thread(channels.poll_once, channel_id, None, llm, False)
    except channels.ChannelError as exc:
        channels.set_error(channel_id, str(exc))
        raise HTTPException(422, str(exc)) from exc
    channels.set_error(channel_id, '')
    return result


@router.get('/{channel_id}/chats')
async def chats(request: Request, channel_id: str):
    _user(request)
    try:
        return {'chats': channels.list_chats(channel_id)}
    except channels.ChannelError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get('/{channel_id}/chats/{chat_id}')
async def chat_detail(request: Request, channel_id: str, chat_id: str):
    _user(request)
    if channels.get_channel(channel_id) is None:
        raise HTTPException(404, '通道不存在')
    return channels.read_chat(channel_id, chat_id)


@router.post('/{channel_id}/chats/{chat_id}/send')
async def send(request: Request, channel_id: str, chat_id: str, payload: SendPayload):
    _user(request)
    try:
        return await asyncio.to_thread(channels.send_text, channel_id, chat_id, payload.text)
    except channels.ChannelError as exc:
        raise HTTPException(422, str(exc)) from exc
