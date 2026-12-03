"""设备配对：手机等设备用一次性配对码换一个长期设备令牌。

设计取向：配对码只在内存里活 5 分钟、一次性、错 5 次作废；设备令牌只存加盐哈希，
吊销立刻失效。设备令牌等价于一次登录，用 `find_user_by_token` 的钩子接进既有鉴权，
所以其它接口一行都不用改。
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from pathlib import Path

from core.json_store import atomic_write_json

CODE_TTL = 300
CODE_TRIES = 5
MAX_DEVICES = 20
MAX_NAME = 40

_CODES = {}      # code -> {'user','expires','tries'}
_FAILS = []      # [(ts, ip)] 简单限流


def _root(override=None):
    if override:
        return Path(override)
    from core import user_paths
    return Path(user_paths.user_data_dir()) / 'devices'


def _store_path(root=None):
    return _root(root) / 'devices.json'


def _load(root=None):
    path = _store_path(root)
    if not path.is_file():
        return {'devices': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'devices': []}
    if not isinstance(data, dict) or not isinstance(data.get('devices'), list):
        return {'devices': []}
    return data


def _save(data, root=None):
    path = _store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, data, ensure_ascii=False)


def _hash(token, salt):
    return hashlib.sha256((salt + token).encode('utf-8')).hexdigest()


def mask(token):
    text = str(token or '')
    return text[:8] + '…' if len(text) > 8 else '…'


def issue_code(username):
    """生成 6 位配对码；同一个账号旧码直接作废，避免码越堆越多。"""
    now = time.time()
    for code, item in list(_CODES.items()):
        if item['expires'] <= now or item['user'] == username:
            _CODES.pop(code, None)
    code = '%06d' % secrets.randbelow(1000000)
    while code in _CODES:
        code = '%06d' % secrets.randbelow(1000000)
    _CODES[code] = {'user': username, 'expires': now + CODE_TTL, 'tries': 0}
    return {'code': code, 'expires_in': CODE_TTL}


def _throttled(ip):
    now = time.time()
    _FAILS[:] = [item for item in _FAILS if now - item[0] < 60]
    return sum(1 for item in _FAILS if item[1] == ip) >= 10


def _too_many_misses(ip):
    """同一个来源 5 分钟内错 5 次，就先别再试了（配对码本身只有 6 位）。"""
    now = time.time()
    recent = [item for item in _FAILS if item[1] == ip and now - item[0] < 300]
    return len(recent) >= CODE_TRIES


def _note_fail(ip):
    _FAILS.append((time.time(), str(ip or '')))


def pair(code, name='', ip='', root=None):
    """用配对码换设备令牌。返回 (token, row)；失败抛 ValueError。"""
    if _throttled(ip):
        raise ValueError('尝试太频繁，等一分钟再试')
    if _too_many_misses(ip):
        raise ValueError('配对码接连出错，五分钟内先别试；到电脑上重新生成一个')
    text = str(code or '').strip()
    item = _CODES.get(text)
    if not item or item['expires'] <= time.time():
        _CODES.pop(text, None)
        _note_fail(ip)
        raise ValueError('配对码不对或已过期，在电脑上重新生成一个')
    item['tries'] = int(item.get('tries') or 0) + 1
    device_name = (str(name or '').strip() or '手机')[:MAX_NAME]
    token = 'dev_' + secrets.token_hex(16)
    salt = secrets.token_hex(8)
    data = _load(root)
    rows = [row for row in data['devices'] if row.get('user') == item['user']]
    if len(rows) >= MAX_DEVICES:
        rows.sort(key=lambda row: row.get('last_seen') or '')
        data['devices'] = [row for row in data['devices'] if row.get('id') != rows[0].get('id')]
    record = {'id': uuid.uuid4().hex[:12], 'user': item['user'], 'name': device_name,
              'salt': salt, 'token_hash': _hash(token, salt),
              'created_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'last_seen': ''}
    data['devices'].append(record)
    _save(data, root)
    _CODES.pop(text, None)          # 一次性
    return token, record


def resolve(token, root=None):
    """设备令牌 → (username, device)。每次解析顺手更新 last_seen（10 分钟节流）。"""
    text = str(token or '').strip()
    if not text.startswith('dev_') or len(text) < 20:
        return None, None
    data = _load(root)
    for row in data['devices']:
        if _hash(text, row.get('salt') or '') != row.get('token_hash'):
            continue
        stamp = time.strftime('%Y-%m-%d %H:%M:%S')
        if not row.get('last_seen') or time.time() - _stamp_ts(row['last_seen']) > 600:
            row['last_seen'] = stamp
            _save(data, root)
        return row.get('user') or '', row
    return None, None


def _stamp_ts(value):
    try:
        return time.mktime(time.strptime(value, '%Y-%m-%d %H:%M:%S'))
    except (TypeError, ValueError):
        return 0


def public(row):
    return {'id': row.get('id'), 'name': row.get('name') or '', 'created_at': row.get('created_at') or '',
            'last_seen': row.get('last_seen') or ''}


def list_devices(username, root=None):
    rows = [row for row in _load(root)['devices'] if row.get('user') == username]
    rows.sort(key=lambda row: row.get('last_seen') or row.get('created_at') or '', reverse=True)
    return [public(row) for row in rows]


def revoke(username, device_id, root=None):
    data = _load(root)
    before = len(data['devices'])
    data['devices'] = [row for row in data['devices']
                       if not (row.get('user') == username and row.get('id') == device_id)]
    if len(data['devices']) == before:
        raise ValueError('设备不存在')
    _save(data, root)
    return {'revoked': True, 'id': device_id}


def revoke_all(username, root=None):
    data = _load(root)
    kept = [row for row in data['devices'] if row.get('user') != username]
    removed = len(data['devices']) - len(kept)
    data['devices'] = kept
    _save(data, root)
    return {'revoked': removed}


def clear_codes():
    """测试与登出时清空待用的配对码。"""
    _CODES.clear()
