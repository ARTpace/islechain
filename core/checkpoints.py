"""文件检查点：AI 每次写工作区文件前留一份快照，支持按次撤销。

只接管 `fs_write` / `fs_edit` 这类由模型触发的写入，用户自己在编辑器里保存的文件不管。
快照按「角色 / 日期 / 运行段」落盘，撤销是纯文件操作，不需要 git。
"""

from __future__ import annotations

import contextvars
import difflib
import json
import re
import shutil
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

MAX_FILE_BYTES = 2 * 1024 * 1024
KEEP_DAYS = 7
MAX_TOTAL_BYTES = 500 * 1024 * 1024
RUN_WINDOW_SECONDS = 900
MAX_UNDO = 20
MAX_DIFF_LINES = 6000

# 对话一轮 = 一段运行：请求开头绑一次，工具里的快照自动落进这一段。
_TURN: contextvars.ContextVar[str] = contextvars.ContextVar('checkpoints_turn', default='')


def new_turn_id() -> str:
    """给对话的一轮生成运行段 id：时间 + 短随机，能当目录名。"""
    return 'turn-%s-%s' % (_now().strftime('%Y%m%d-%H%M%S'), uuid.uuid4().hex[:6])


def bind_turn(run_id: str):
    """在一轮对话里绑定运行段；返回值交给 unbind_turn 复原。"""
    return _TURN.set(str(run_id or ''))


def unbind_turn(token) -> None:
    try:
        _TURN.reset(token)
    except (ValueError, RuntimeError):
        pass


def current_turn() -> str:
    return _TURN.get()


def _now() -> datetime:
    return datetime.now()


def _stamp(value: datetime | None = None) -> str:
    return (value or _now()).strftime('%Y-%m-%dT%H:%M:%S')


def library_root(library_root: str | Path | None = None) -> Path:
    if library_root is not None:
        return Path(library_root).resolve()
    from routers.ability_packs import _library_dir

    return Path(_library_dir()).resolve()


def root(base_dir: str | Path | None = None) -> Path:
    return library_root(base_dir) / 'checkpoints'


def _owner_slug(owner: str) -> str:
    text = re.sub(r'[^0-9A-Za-z_\-\u4e00-\u9fff]+', '-', str(owner or '')).strip('-')
    return text[:64] or '_global'


def _manifest_path(run_dir: Path) -> Path:
    return run_dir / 'manifest.json'


def _load(run_dir: Path) -> dict:
    try:
        data = json.loads(_manifest_path(run_dir).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(run_dir: Path, data: dict) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    _manifest_path(run_dir).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def _owner_runs(owner: str, *, all_owners: bool = False) -> list[dict]:
    """该角色的所有运行段，最新的排前面；all_owners 时不限角色。"""
    base = root()
    if not base.is_dir():
        return []
    owners = [d for d in base.iterdir() if d.is_dir()] if all_owners else [base / _owner_slug(owner)]
    runs = []
    for owner_dir in owners:
        if not owner_dir.is_dir():
            continue
        for day in sorted(owner_dir.iterdir(), reverse=True):
            if not day.is_dir():
                continue
            for run_dir in sorted(day.iterdir(), reverse=True):
                if not run_dir.is_dir():
                    continue
                data = _load(run_dir)
                if not data:
                    continue
                data['dir'] = str(run_dir)
                runs.append(data)
    runs.sort(key=lambda item: str(item.get('updated_at') or item.get('created_at') or ''), reverse=True)
    return runs


def current_run(owner: str = '', *, run_id: str = '') -> tuple[Path, dict]:
    """拿到当前运行段：指定 run_id 就用那一段（没有就现建），否则 15 分钟内接着用。"""
    base = root()
    if run_id:
        for run in _owner_runs(owner):
            if run.get('run_id') == run_id:
                return Path(run['dir']), run
        stamp = _now()
        slug = re.sub(r'[^0-9A-Za-z_\-]+', '-', str(run_id)).strip('-')[:80] or 'run'
        run_dir = base / _owner_slug(owner) / stamp.strftime('%Y%m%d') / slug
        return run_dir, {'run_id': str(run_id), 'owner': str(owner or ''), 'created_at': _stamp(stamp),
                         'updated_at': _stamp(stamp), 'pinned': False, 'base': '', 'entries': []}
    runs = _owner_runs(owner)
    if runs:
        latest = runs[0]
        try:
            age = (_now() - datetime.fromisoformat(str(latest.get('updated_at')))).total_seconds()
        except (ValueError, TypeError):
            age = RUN_WINDOW_SECONDS + 1
        if age <= RUN_WINDOW_SECONDS and not latest.get('sealed'):
            return Path(latest['dir']), latest
    stamp = _now()
    new_id = '%s-%03d' % (stamp.strftime('%Y%m%d-%H%M%S'), int(time.time() * 1000) % 1000)
    run_dir = base / _owner_slug(owner) / stamp.strftime('%Y%m%d') / new_id
    data = {'run_id': new_id, 'owner': str(owner or ''), 'created_at': _stamp(stamp),
            'updated_at': _stamp(stamp), 'pinned': False, 'base': '', 'entries': []}
    return run_dir, data


def snapshot(target: Path, rel: str, tool: str, *, owner: str = '', run_id: str = '',
             base: Path | None = None) -> dict:
    """写之前调用：存在就备份，不存在就记一笔「原本没有」。"""
    run_id = str(run_id or '') or current_turn()
    target = Path(target)
    existed = target.is_file()
    run_dir, data = current_run(owner, run_id=run_id)
    if not data.get('base'):
        data['base'] = str(Path(base).resolve() if base else target.parent)
    index = len(data['entries']) + 1
    record = {'id': '%04d' % index, 'path': str(rel).replace('\\', '/'), 'existed': existed,
              'backup': '', 'bytes': 0, 'skipped': '', 'ruled': '', 'at': _stamp(),
              'tool': str(tool or ''), 'undone': False, 'undone_at': ''}
    if existed:
        try:
            size = target.stat().st_size
        except OSError:
            size = 0
        if size > MAX_FILE_BYTES:
            record['skipped'] = '文件超过 2 MB，没有备份'
            record['bytes'] = size
        else:
            run_dir.mkdir(parents=True, exist_ok=True)
            backup = run_dir / ('%s.bak' % record['id'])
            try:
                shutil.copy2(target, backup)
                record['backup'] = backup.name
                record['bytes'] = size
            except OSError as exc:
                record['skipped'] = '备份失败：%s' % exc
    data['entries'].append(record)
    data['updated_at'] = _stamp()
    _save(run_dir, data)
    return record


def recent(owner: str = '', *, limit: int = 40, path: str = '') -> dict:
    """最近的文件改动，最新在前；给前端列表和撤销按钮用。"""
    wanted = str(path or '').replace('\\', '/').strip('/')
    items = []
    for run in _owner_runs(owner, all_owners=not owner):
        for entry in reversed(run.get('entries') or []):
            if wanted and entry.get('path') != wanted:
                continue
            items.append({
                'path': entry.get('path', ''), 'existed': bool(entry.get('existed')),
                'tool': entry.get('tool', ''), 'at': entry.get('at', ''),
                'bytes': entry.get('bytes') or 0, 'skipped': entry.get('skipped') or '',
                'undone': bool(entry.get('undone')), 'undone_at': entry.get('undone_at') or '',
                'run_id': run.get('run_id', ''), 'owner': run.get('owner', ''),
                'entry_id': entry.get('id', ''),
            })
            if len(items) >= max(1, min(int(limit or 40), 200)):
                return {'items': items, 'total': len(items)}
    return {'items': items, 'total': len(items)}


def _read_text(path: Path | None, limit: int = 20000) -> tuple[str, bool]:
    if path is None or not path.is_file():
        return '', False
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return '', True
    return (text[:limit], len(text) > limit)


def detail(path: str, *, owner: str = '', run_id: str = '', entry_id: str = '') -> dict:
    """给撤销面板看的一版详情：快照内容（还原后会写回的）与当前内容。"""
    wanted = str(path or '').replace('\\', '/').strip('/')
    for run in _owner_runs(owner, all_owners=not owner):
        if run_id and run.get('run_id') != run_id:
            continue
        for entry in reversed(run.get('entries') or []):
            if wanted and entry.get('path') != wanted:
                continue
            if entry_id and entry.get('id') != entry_id:
                continue
            run_dir = Path(run['dir'])
            backup = run_dir / str(entry.get('backup') or '') if entry.get('backup') else None
            before, cut_before = _read_text(backup)
            after, cut_after = _read_text(_target_path(entry, run))
            info = diff_text(before, after)
            return {'path': entry.get('path', ''), 'at': entry.get('at', ''), 'tool': entry.get('tool', ''),
                    'existed': bool(entry.get('existed')), 'undone': bool(entry.get('undone')),
                    'skipped': entry.get('skipped') or '', 'bytes': entry.get('bytes') or 0,
                    'run_id': run.get('run_id', ''), 'entry_id': entry.get('id', ''),
                    'before': before, 'after': after, 'truncated': cut_before or cut_after,
                    'added': info['added'], 'removed': info['removed'], 'hunks': info['hunks'],
                    'truncated_diff': info['truncated']}
    raise ValueError('找不到这条文件改动')


def _whole_text(path: Path | None) -> tuple[str, bool]:
    """整份读文本；二进制、超大、读不到都算「没法逐行比」。"""
    if path is None or not path.is_file():
        return '', False
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return '', True
        return path.read_text(encoding='utf-8'), False
    except (OSError, UnicodeDecodeError):
        return '', True


def diff_text(before: str, after: str) -> dict:
    """两段文本的 unified diff：给前端渲染色块，也给卡片算 +N -M。"""
    old, new = before.splitlines(), after.splitlines()
    result = {'added': 0, 'removed': 0, 'hunks': [], 'binary': False, 'truncated': False}
    if len(old) + len(new) > MAX_DIFF_LINES:
        result['truncated'] = True
        return result
    hunk = None
    for line in difflib.unified_diff(old, new, lineterm='', n=3):
        if line.startswith('---') or line.startswith('+++'):
            continue
        if line.startswith('@@'):
            hunk = {'header': line, 'lines': []}
            result['hunks'].append(hunk)
            continue
        if hunk is None:
            continue
        if line.startswith('+'):
            result['added'] += 1
            hunk['lines'].append({'kind': '+', 'text': line[1:]})
        elif line.startswith('-'):
            result['removed'] += 1
            hunk['lines'].append({'kind': '-', 'text': line[1:]})
        else:
            hunk['lines'].append({'kind': ' ', 'text': line[1:]})
    return result


def turn(owner: str = '', run_id: str = '') -> dict:
    """一轮对话改过哪些文件：路径、行数增删、diff 片段、能不能撤销。

    同一个文件在这一轮里被改多次就合成一条，行数拿第一次改动前的快照比当前内容。
    """
    if not run_id:
        return {'run_id': '', 'items': []}
    for run in _owner_runs(owner, all_owners=not owner):
        if run.get('run_id') != run_id:
            continue
        run_dir = Path(run['dir'])
        order, groups = [], {}
        for entry in run.get('entries') or []:
            path = str(entry.get('path') or '')
            if not path:
                continue
            if path not in groups:
                groups[path] = []
                order.append(path)
            groups[path].append(entry)
        items = []
        for path in order:
            entries = groups[path]
            pending = [item for item in entries if not item.get('undone')]
            anchor = pending[0] if pending else entries[0]
            backup = run_dir / str(anchor.get('backup') or '') if anchor.get('backup') else None
            before, bad_before = _whole_text(backup)
            after, bad_after = _whole_text(_target_path(entries[-1], run))
            info = {'added': 0, 'removed': 0, 'hunks': [], 'binary': False, 'truncated': False}
            if bad_before or bad_after:
                info['binary'] = True
            else:
                info = diff_text(before, after)
            skipped = next((item.get('skipped') for item in reversed(entries) if item.get('skipped')), '')
            items.append({
                'path': path, 'existed': bool(anchor.get('existed')),
                'tool': entries[-1].get('tool', ''), 'at': entries[-1].get('at', ''),
                'skipped': skipped, 'undone': not pending,
                'steps': len(pending) or 1, 'entry_id': anchor.get('id', ''),
                'run_id': run.get('run_id', ''),
                'added': info['added'], 'removed': info['removed'],
                'hunks': info['hunks'], 'binary': info['binary'], 'truncated': info['truncated'],
            })
        return {'run_id': run_id, 'items': items}
    return {'run_id': run_id, 'items': []}


def _target_path(entry: dict, run: dict) -> Path:
    text = str(entry.get('path') or '')
    if Path(text).is_absolute() or re.match(r'^[A-Za-z]:', text):
        return Path(text).resolve()
    base = Path(str(run.get('base') or '')).resolve()
    return (base / text).resolve()


def _drop_empty_parents(target: Path, base: Path) -> None:
    parent = target.parent
    while parent != base and base in parent.parents:
        try:
            next(parent.iterdir())
            return
        except StopIteration:
            try:
                parent.rmdir()
            except OSError:
                return
        except OSError:
            return
        parent = parent.parent


def undo(path: str = '', *, owner: str = '', steps: int = 1, run_id: str = '') -> dict:
    """撤销：给了 path 就回退这个文件最近一次，没给就整段回滚最近一次运行。"""
    wanted = str(path or '').replace('\\', '/').strip('/')
    count = max(1, min(int(steps or 1), MAX_UNDO))
    done, skipped, failed, touched_runs = [], [], [], []
    for run in _owner_runs(owner, all_owners=not owner):
        if run_id and run.get('run_id') != run_id:
            continue
        run_dir = Path(run['dir'])
        base = Path(str(run.get('base') or '')).resolve()
        changed = False
        for entry in reversed(run.get('entries') or []):
            if entry.get('undone'):
                continue
            if wanted and entry.get('path') != wanted:
                continue
            if entry.get('skipped'):
                skipped.append({'path': entry.get('path'), 'reason': entry.get('skipped')})
                break
            target = _target_path(entry, run)
            backup = run_dir / str(entry.get('backup') or '') if entry.get('backup') else None
            try:
                if entry.get('existed'):
                    if not backup or not backup.is_file():
                        failed.append({'path': entry.get('path'), 'reason': '快照文件不见了'})
                        break
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(backup, target)
                    done.append({'path': entry.get('path'), 'restored': True})
                else:
                    if target.exists():
                        target.unlink()
                        if base.is_dir():
                            _drop_empty_parents(target, base)
                    done.append({'path': entry.get('path'), 'restored': False})
            except OSError as exc:
                failed.append({'path': entry.get('path'), 'reason': str(exc)})
                break
            entry['undone'] = True
            entry['undone_at'] = _stamp()
            changed = True
            if wanted and len(done) >= count:
                break
        if changed:
            run['updated_at'] = _stamp()
            _save(run_dir, run)
            touched_runs.append(run.get('run_id'))
        if not wanted and changed:
            break
        if wanted and len(done) + len(skipped) >= count:
            break
    return {'undone': done, 'skipped': skipped, 'failed': failed, 'runs': touched_runs}


def prune(*, days: int = KEEP_DAYS, max_bytes: int = MAX_TOTAL_BYTES) -> dict:
    """按天保留 7 天，再按总量兜底；pinned 的运行段不动。"""
    base = root()
    if not base.is_dir():
        return {'runs': 0, 'bytes': 0}
    cutoff = (_now() - timedelta(days=max(1, int(days)))).strftime('%Y%m%d')
    removed = 0
    total = 0
    kept = []
    for owner_dir in base.iterdir():
        if not owner_dir.is_dir():
            continue
        for day_dir in owner_dir.iterdir():
            if not day_dir.is_dir():
                continue
            for run_dir in day_dir.iterdir():
                if not run_dir.is_dir():
                    continue
                data = _load(run_dir)
                if data.get('pinned'):
                    kept.append((run_dir, _dir_size(run_dir)))
                    continue
                if day_dir.name < cutoff:
                    shutil.rmtree(run_dir, ignore_errors=True)
                    removed += 1
                    continue
                kept.append((run_dir, _dir_size(run_dir)))
    kept.sort(key=lambda pair: pair[0].stat().st_mtime if pair[0].exists() else 0)
    for run_dir, size in kept:
        if total + size <= max_bytes:
            total += size
            continue
        shutil.rmtree(run_dir, ignore_errors=True)
        removed += 1
    total = sum(_dir_size(run) for run, _ in kept if run.exists())
    return {'runs': removed, 'bytes': total}


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for child in path.rglob('*'):
            if child.is_file():
                try:
                    total += child.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def pin(owner: str, run_id: str, pinned: bool = True) -> dict:
    """固定某段快照，不在清理时被删。"""
    for run in _owner_runs(owner):
        if run.get('run_id') == run_id:
            run_dir = Path(run['dir'])
            run['pinned'] = bool(pinned)
            _save(run_dir, run)
            return {'run_id': run_id, 'pinned': bool(pinned)}
    raise ValueError('找不到这段快照')
