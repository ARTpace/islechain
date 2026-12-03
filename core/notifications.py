"""通知中心：AI 主动提醒、定时任务结果的统一落点。

单个 JSON 文件、全局共用（ability-library/notifications.json），保留最近 200 条；
同一来源每分钟最多 3 条，防止模型刷屏。通知只是提示，不携带任何授权。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

MAX_ITEMS = 200
RATE_LIMIT = 3
RATE_WINDOW = 60
MAX_TITLE = 80
MAX_BODY = 600


def _root(library_root=None):
    if library_root:
        return Path(library_root)
    from routers.ability_packs import _library_dir

    return Path(_library_dir())


def _path(library_root=None):
    return _root(library_root) / 'notifications.json'


def _load(library_root=None):
    path = _path(library_root)
    if not path.exists():
        return {'items': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'items': []}
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        return {'items': []}
    data['items'] = [item for item in data['items']
                     if isinstance(item, dict) and item.get('id') and isinstance(item.get('title'), str)]
    return data


def _save(data, library_root=None):
    path = _path(library_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def push(title, body='', *, owner='', kind='info', link='', library_root=None):
    """写一条通知；标题必填，正文截 600 字，超过频率上限直接报错。"""
    clean_title = str(title or '').strip()
    if not clean_title:
        raise ValueError('通知标题不能为空')
    if len(clean_title) > MAX_TITLE:
        raise ValueError('通知标题最多 %d 字' % MAX_TITLE)
    clean_body = str(body or '').strip()
    if len(clean_body) > MAX_BODY:
        clean_body = clean_body[:MAX_BODY]
    now = time.time()
    data = _load(library_root)
    recent = [item for item in data['items']
              if item.get('owner', '') == owner and float(item.get('created_at') or 0) > now - RATE_WINDOW]
    if len(recent) >= RATE_LIMIT:
        raise ValueError('通知太频繁：同一会话每分钟最多 %d 条，请合并后再发' % RATE_LIMIT)
    item = {'id': uuid.uuid4().hex[:16], 'title': clean_title, 'body': clean_body,
            'kind': str(kind or 'info')[:20], 'link': str(link or '')[:500],
            'owner': owner, 'created_at': now, 'read': False}
    data['items'].insert(0, item)
    data['items'] = data['items'][:MAX_ITEMS]
    _save(data, library_root)
    return item


def list_items(owner=None, *, unread_only=False, limit=50, library_root=None):
    """按时间倒序列通知；owner 为空时返回全部（页面就是全部）。"""
    items = _load(library_root)['items']
    if owner:
        items = [item for item in items if item.get('owner', '') == owner]
    unread = sum(1 for item in items if not item.get('read'))
    if unread_only:
        items = [item for item in items if not item.get('read')]
    try:
        limit = max(1, min(MAX_ITEMS, int(limit)))
    except (TypeError, ValueError):
        limit = 50
    return {'items': items[:limit], 'unread': unread, 'total': len(items)}


def mark_read(owner=None, ids=None, library_root=None):
    """标记已读；ids 为 None 时把该 owner 的全部标为已读。"""
    data = _load(library_root)
    wanted = set(ids) if isinstance(ids, (list, tuple, set)) else None
    changed = 0
    for item in data['items']:
        if owner and item.get('owner', '') != owner:
            continue
        if wanted is not None and item.get('id') not in wanted:
            continue
        if not item.get('read'):
            item['read'] = True
            changed += 1
    _save(data, library_root)
    return {'updated': changed, 'unread': sum(1 for item in data['items']
                                              if not item.get('read') and (not owner or item.get('owner', '') == owner))}
