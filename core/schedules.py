"""计划任务：AI 可创建的定时任务（全局设置目录 schedules/*.json）。

复用 `core/agent_schedule` 的 cron 解析与调度循环，这里只管增删改查与参数校验。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

DEFAULT_UTC_OFFSET = 480  # Asia/Shanghai
MAX_TASK = 4000
MAX_TITLE = 80


def folder(root: str | Path | None = None) -> Path:
    if root is not None:
        path = Path(root)
        return path if path.name == 'schedules' else path / 'schedules'
    from core import user_paths

    return Path(user_paths.ability_path(user_paths.user_data_dir(), 'schedules'))


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, record: dict) -> None:
    from core.json_store import atomic_write_json

    atomic_write_json(path, record, ensure_ascii=False)


def _title(task: str) -> str:
    first = next((line.strip() for line in str(task or '').splitlines() if line.strip()), '')
    return first[:MAX_TITLE] or '定时任务'


def create(task: str, cron: str, *, persona_id: str = '', enabled: bool = True,
           utc_offset_minutes: int = DEFAULT_UTC_OFFSET, root: str | Path | None = None) -> dict:
    from core.agent_schedule import next_cron_run

    text = str(task or '').strip()
    if not text:
        raise ValueError('任务内容不能为空')
    if len(text) > MAX_TASK:
        raise ValueError('任务内容太长（最多 %d 字）' % MAX_TASK)
    expression = str(cron or '').strip()
    if not expression:
        raise ValueError('请给出 cron 表达式，例如 0 9 * * *')
    try:
        following = next_cron_run(expression, time.time(), utc_offset_minutes)
    except ValueError as exc:
        raise ValueError('cron 表达式无效：%s' % exc) from exc
    key = uuid.uuid4().hex
    record = {'id': key, 'persona_id': str(persona_id or ''), 'task': text, 'title': _title(text),
              'in_list': True, 'interval_minutes': 0, 'cron': expression,
              'utc_offset_minutes': int(utc_offset_minutes), 'enabled': bool(enabled),
              'status': 'pending', 'result': '', 'next_run': following, 'fail_streak': 0}
    target = folder(root)
    target.mkdir(parents=True, exist_ok=True)
    _write(target / (key + '.json'), record)
    return record


def list_items(*, persona_id: str = '', enabled_only: bool = False,
               root: str | Path | None = None) -> list[dict]:
    items = []
    for path in sorted(folder(root).glob('*.json')):
        record = _read(path)
        if not record or record.get('desk_trigger'):
            continue
        if persona_id and record.get('persona_id') != persona_id:
            continue
        if enabled_only and not record.get('enabled'):
            continue
        items.append(dict(record, key=path.stem))
    items.sort(key=lambda item: (not item.get('enabled'), item.get('next_run') or 0))
    return items


def _locate(key: str, root: str | Path | None) -> Path:
    text = str(key or '').strip()
    if len(text) != 32 or any(ch not in '0123456789abcdef' for ch in text):
        raise ValueError('任务 ID 无效')
    path = folder(root) / (text + '.json')
    if not path.is_file():
        raise ValueError('定时任务不存在')
    return path


def toggle(key: str, enabled: bool, *, root: str | Path | None = None) -> dict:
    path = _locate(key, root)
    record = _read(path)
    if record.get('status') == 'running':
        raise ValueError('任务正在执行，稍后再改')
    record['enabled'] = bool(enabled)
    if enabled:
        record.pop('paused_reason', None)
        record['fail_streak'] = 0
    _write(path, record)
    return record


def remove(key: str, *, root: str | Path | None = None) -> dict:
    path = _locate(key, root)
    record = _read(path)
    if record.get('status') == 'running':
        raise ValueError('任务正在执行，完成后可删除')
    path.unlink(missing_ok=True)
    return {'deleted': True, 'key': key}


def describe(record: dict) -> str:
    """给模型看的一句话摘要：什么时候、做什么、状态。"""
    cron = record.get('cron') or ''
    minutes = record.get('interval_minutes') or 0
    when = 'cron %s' % cron if cron else ('每 %d 分钟' % minutes if minutes else '一次性')
    state = '启用' if record.get('enabled') else '已暂停'
    return '%s｜%s｜%s｜%s' % (record.get('key') or record.get('id') or '', _title(record.get('task') or ''),
                              when, state)
