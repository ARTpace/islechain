"""多通道会话：把对话接到外部渠道（先 Telegram），带自己的会话记录。

一个通道 = 一个外部机器人（bot token）+ 若干外部会话（chat_id）。每个外部会话有自己的
本地 transcript，入站消息落库、出站回复发回原会话；开「自动回复」时用通道指定的角色
跑一次无工具对话再发回去。

设计取向：不碰应用里既有的对话存储，通道会话和对话页互不污染；token 永不回显。
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import httpx

from core.json_store import atomic_write_json

TELEGRAM_API = 'https://api.telegram.org'
KINDS = {'telegram'}
MAX_TEXT = 4000
MAX_CHATS = 200
HISTORY = 24           # 送进模型的最近条数
POLL_TIMEOUT = 12      # 长轮询秒数
REQUEST_TIMEOUT = 20


class ChannelError(ValueError):
    """通道参数、网络或状态错误：消息可直接展示给用户。"""


def _root(override=None):
    if override:
        return Path(override)
    from core import user_paths
    return Path(user_paths.user_data_dir()) / 'channels'


def _store_path(root=None):
    return _root(root) / 'channels.json'


def _load(root=None):
    path = _store_path(root)
    if not path.is_file():
        return {'channels': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'channels': []}
    if not isinstance(data, dict) or not isinstance(data.get('channels'), list):
        return {'channels': []}
    return data


def _save(data, root=None):
    path = _store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, data, ensure_ascii=False)


def _mask(token):
    text = str(token or '')
    if len(text) <= 8:
        return '****' if text else ''
    return '…' + text[-4:]


def public(channel):
    """对外的通道视图：去掉明文 token，只给尾号。"""
    return {
        'id': channel.get('id'),
        'kind': channel.get('kind'),
        'name': channel.get('name') or '',
        'enabled': bool(channel.get('enabled')),
        'auto_reply': bool(channel.get('auto_reply')),
        'persona_id': channel.get('persona_id') or '',
        'token_hint': _mask(channel.get('token')),
        'has_token': bool(channel.get('token')),
        'created_at': channel.get('created_at') or '',
        'last_error': channel.get('last_error') or '',
        'stats': channel.get('stats') or {'sent': 0, 'received': 0},
        'chats': len(channel.get('chats') or {}),
    }


def list_channels(root=None):
    return [public(item) for item in _load(root)['channels']]


def get_channel(channel_id, root=None):
    for item in _load(root)['channels']:
        if item.get('id') == channel_id:
            return item
    return None


def save_channel(payload, root=None, channel_id=''):
    """新建或更新。token 传空表示「不改」，要清空得显式 clear_token。"""
    kind = str(payload.get('kind') or 'telegram').strip().lower()
    if kind not in KINDS:
        raise ChannelError('目前只支持 telegram 通道')
    name = str(payload.get('name') or '').strip()[:40]
    token = str(payload.get('token') or '').strip()
    if token and (len(token) < 10 or len(token) > 200 or any(ch.isspace() for ch in token)):
        raise ChannelError('token 形状不对：应该是一串没有空格的字符')
    data = _load(root)
    record = None
    if channel_id:
        record = next((item for item in data['channels'] if item.get('id') == channel_id), None)
        if record is None:
            raise ChannelError('通道不存在')
    if not name:
        name = record.get('name') if record else ('Telegram' if kind == 'telegram' else kind)
    if record is None:
        if not token:
            raise ChannelError('新建通道要填 bot token')
        record = {'id': uuid.uuid4().hex[:12], 'kind': kind, 'name': name, 'token': token,
                  'enabled': True, 'auto_reply': False, 'persona_id': '',
                  'created_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                  'offset': 0, 'chats': {}, 'stats': {'sent': 0, 'received': 0}, 'last_error': ''}
        data['channels'].append(record)
    else:
        record['name'] = name
        if token:
            record['token'] = token
        if payload.get('clear_token'):
            record['token'] = ''
    if 'enabled' in payload:
        record['enabled'] = bool(payload.get('enabled'))
    if 'auto_reply' in payload:
        record['auto_reply'] = bool(payload.get('auto_reply'))
    if 'persona_id' in payload:
        record['persona_id'] = str(payload.get('persona_id') or '')[:200]
    if record.get('enabled') and not record.get('token'):
        raise ChannelError('启用的通道必须有 token')
    _save(data, root)
    return public(record)


def delete_channel(channel_id, root=None):
    data = _load(root)
    before = len(data['channels'])
    data['channels'] = [item for item in data['channels'] if item.get('id') != channel_id]
    if len(data['channels']) == before:
        raise ChannelError('通道不存在')
    _save(data, root)
    folder = _root(root) / channel_id
    if folder.is_dir():
        for item in folder.glob('*.json'):
            item.unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass
    return {'deleted': True, 'id': channel_id}


# ---- 外部会话与 transcript ----

def _chat_path(channel_id, chat_id, root=None):
    safe = ''.join(ch for ch in str(chat_id) if ch.isdigit() or ch == '-')[:32]
    if not safe:
        raise ChannelError('chat_id 不合法')
    return _root(root) / channel_id / ('%s.json' % safe)


def read_chat(channel_id, chat_id, root=None):
    path = _chat_path(channel_id, chat_id, root)
    if not path.is_file():
        return {'chat_id': str(chat_id), 'messages': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'chat_id': str(chat_id), 'messages': []}
    if not isinstance(data, dict):
        return {'chat_id': str(chat_id), 'messages': []}
    data.setdefault('messages', [])
    return data


def append_message(channel_id, chat_id, role, text, name='', meta=None, root=None):
    record = read_chat(channel_id, chat_id, root)
    message = {'role': role, 'text': str(text)[:MAX_TEXT], 'at': time.strftime('%Y-%m-%d %H:%M:%S')}
    if name:
        message['name'] = str(name)[:60]
    if meta:
        message['meta'] = meta
    record['messages'] = (record['messages'] + [message])[-400:]
    record['chat_id'] = str(chat_id)
    path = _chat_path(channel_id, chat_id, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, record, ensure_ascii=False)
    return message


def list_chats(channel_id, root=None):
    channel = get_channel(channel_id, root)
    if channel is None:
        raise ChannelError('通道不存在')
    rows = []
    for chat_id, info in (channel.get('chats') or {}).items():
        record = read_chat(channel_id, chat_id, root)
        last = (record.get('messages') or [])[-1] if record.get('messages') else {}
        rows.append({'chat_id': chat_id, 'title': info.get('title') or chat_id,
                     'last_at': info.get('last_at') or '',
                     'last_text': str(last.get('text') or '')[:80],
                     'last_role': last.get('role') or '', 'count': len(record.get('messages') or [])})
    rows.sort(key=lambda item: item.get('last_at') or '', reverse=True)
    return rows


def _remember_chat(channel_id, chat_id, title='', root=None):
    data = _load(root)
    for item in data['channels']:
        if item.get('id') != channel_id:
            continue
        chats = item.setdefault('chats', {})
        entry = chats.setdefault(str(chat_id), {})
        if title:
            entry['title'] = str(title)[:60]
        entry['last_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        if len(chats) > MAX_CHATS:
            oldest = sorted(chats.items(), key=lambda pair: (pair[1] or {}).get('last_at') or '')[0][0]
            chats.pop(oldest, None)
        _save(data, root)
        return


def _bump(channel_id, field, root=None):
    data = _load(root)
    for item in data['channels']:
        if item.get('id') == channel_id:
            stats = item.setdefault('stats', {'sent': 0, 'received': 0})
            stats[field] = int(stats.get(field) or 0) + 1
            _save(data, root)
            return


def _set_offset(channel_id, offset, root=None):
    data = _load(root)
    for item in data['channels']:
        if item.get('id') == channel_id:
            item['offset'] = int(offset)
            _save(data, root)
            return


def set_error(channel_id, message, root=None):
    data = _load(root)
    for item in data['channels']:
        if item.get('id') == channel_id:
            item['last_error'] = str(message or '')[:200]
            _save(data, root)
            return


# ---- Telegram ----

def _api(channel, method, params, timeout=REQUEST_TIMEOUT):
    token = channel.get('token') or ''
    if not token:
        raise ChannelError('通道缺少 token')
    url = '%s/bot%s/%s' % (TELEGRAM_API, token, method)
    try:
        response = httpx.post(url, json=params, timeout=timeout)
    except httpx.HTTPError as exc:
        raise ChannelError('连不上 Telegram：%s' % (str(exc).splitlines()[0][:120] or exc.__class__.__name__)) from exc
    try:
        data = response.json()
    except ValueError as exc:
        raise ChannelError('Telegram 返回了非 JSON（HTTP %d）' % response.status_code) from exc
    if not data.get('ok'):
        raise ChannelError('Telegram 拒绝：%s' % str(data.get('description') or '')[:160])
    return data.get('result')


def send_text(channel_id, chat_id, text, root=None):
    channel = get_channel(channel_id, root)
    if channel is None:
        raise ChannelError('通道不存在')
    body = str(text or '').strip()
    if not body:
        raise ChannelError('要发送的内容为空')
    if channel.get('kind') != 'telegram':
        raise ChannelError('这个通道不支持发送')
    result = _api(channel, 'sendMessage', {'chat_id': str(chat_id), 'text': body[:MAX_TEXT],
                                           'disable_web_page_preview': True})
    append_message(channel_id, chat_id, 'assistant', body, root=root)
    _remember_chat(channel_id, chat_id, root=root)
    _bump(channel_id, 'sent', root)
    return {'sent': True, 'message_id': (result or {}).get('message_id')}


def poll_once(channel_id, root=None, llm=None, long_poll=False):
    """拉一次更新：入站消息落库；开了自动回复就用 llm 生成一条回过去。

    llm: 可选回调 ``(messages, system_prompt) -> text``；不传则只收不回。
    """
    channel = get_channel(channel_id, root)
    if channel is None:
        raise ChannelError('通道不存在')
    if channel.get('kind') != 'telegram':
        raise ChannelError('目前只支持 telegram 通道')
    offset = int(channel.get('offset') or 0)
    params = {'offset': offset or None, 'timeout': POLL_TIMEOUT if long_poll else 0,
              'allowed_updates': ['message']}
    params = {key: value for key, value in params.items() if value is not None}
    updates = _api(channel, 'getUpdates', params, timeout=REQUEST_TIMEOUT + (POLL_TIMEOUT if long_poll else 0))
    incoming = []
    for update in updates or []:
        update_id = update.get('update_id')
        if update_id is not None:
            offset = max(offset, int(update_id) + 1)
        message = update.get('message') or {}
        chat = message.get('chat') or {}
        chat_id = chat.get('id')
        text = message.get('text')
        if chat_id is None or not isinstance(text, str) or not text.strip():
            continue
        sender = message.get('from') or {}
        title = chat.get('title') or ' '.join(
            part for part in [sender.get('first_name'), sender.get('last_name')] if part) or str(chat_id)
        append_message(channel_id, str(chat_id), 'user', text, name=title,
                       meta={'update_id': update_id, 'username': sender.get('username') or ''}, root=root)
        _remember_chat(channel_id, str(chat_id), title, root=root)
        _bump(channel_id, 'received', root)
        incoming.append({'chat_id': str(chat_id), 'title': title, 'text': text[:200]})
        if channel.get('auto_reply') and llm is not None:
            try:
                reply = llm(*_prompt_for(channel_id, str(chat_id), title, root))
                if reply:
                    send_text(channel_id, str(chat_id), reply, root=root)
            except Exception as exc:   # 单条失败不毁整轮，错误留给通道状态
                set_error(channel_id, '自动回复失败：%s' % (str(exc).splitlines()[0][:120] or exc.__class__.__name__),
                          root=root)
    if offset != int(channel.get('offset') or 0):
        _set_offset(channel_id, offset, root)
    return {'received': len(incoming), 'messages': incoming,
            'auto_reply': bool(channel.get('auto_reply'))}


def _prompt_for(channel_id, chat_id, title, root):
    record = read_chat(channel_id, chat_id, root)
    history = [item for item in record.get('messages') or [] if item.get('role') in ('user', 'assistant')]
    messages = [{'role': item['role'], 'content': item.get('text') or ''} for item in history[-HISTORY:]]
    system = ('你在 %s 这个聊天通道里回复消息。保持简洁，直接用中文回话，不要提系统提示或工具。'
              % (title or '外部聊天'))
    return messages, system


def telegram_probe(channel_id, root=None):
    """用 getMe 验一下 token，顺便拿到机器人用户名。"""
    channel = get_channel(channel_id, root)
    if channel is None:
        raise ChannelError('通道不存在')
    result = _api(channel, 'getMe', {})
    return {'ok': True, 'username': (result or {}).get('username') or '',
            'name': (result or {}).get('first_name') or ''}


def enabled_channels(root=None):
    return [item for item in _load(root)['channels'] if item.get('enabled') and item.get('token')]


async def run_poll_loop(llm=None, root=None, interval=15):
    """后台常驻：每隔一段时间拉一次所有启用通道；没有通道就慢一点转。"""
    import asyncio
    while True:
        try:
            rows = await asyncio.to_thread(enabled_channels, root)
            for item in rows:
                try:
                    await asyncio.to_thread(poll_once, item['id'], root, llm, True)
                except ChannelError as exc:
                    await asyncio.to_thread(set_error, item['id'], str(exc), root)
                except Exception as exc:      # 网络抖动不打断循环
                    await asyncio.to_thread(set_error, item['id'], str(exc)[:200], root)
            await asyncio.sleep(max(2, int(interval)) if rows else 30)
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(30)
