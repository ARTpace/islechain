"""Build dated memory views from the existing role summary records."""

from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import tempfile
from threading import RLock

from core.generation_data import sanitize
from core.json_store import atomic_write_json, atomic_write_text
from core.persona_facts import read_persona_facts
from core.persona_memory_index import is_expired, safe_memory_entries


RECENT_DAYS = 6
DAY_LIMIT = 60
TODAY_LIMIT = 300
WEEK_LIMIT = 1200
LONGTERM_LIMIT = 400
TIMELINE_CONTEXT_LIMIT = 400
DAY_BOUNDARY_HOUR = 4
_TIMELINE_LOCK = RLock()


def logical_day(stamp):
    if stamp.tzinfo:
        stamp = stamp.astimezone().replace(tzinfo=None)
    return (stamp - timedelta(hours=DAY_BOUNDARY_HOUR)).date()


def timeline_rows(entries, *, now=None):
    """Collect enabled, non-pinned summaries by logical date."""
    now = now or datetime.now()
    day = logical_day(now)
    groups = {}
    for item in entries:
        if not isinstance(item, dict) or item.get('source') != 'role' or not item.get('enabled') or item.get('pinned'):
            continue
        if is_expired(item, now):
            continue
        try:
            stamp = datetime.fromisoformat(item.get('created_at') or '')
            if stamp.tzinfo:
                stamp = stamp.astimezone().replace(tzinfo=None)
        except (TypeError, ValueError, OverflowError):
            continue
        date = logical_day(stamp)
        if date <= day:
            text = ' '.join(sanitize(str(item.get('text') or '')).split())
            if text:
                groups.setdefault(date, []).append((stamp, text))
    return day, {date: list(dict.fromkeys(text for _, text in sorted(rows, reverse=True)))
                 for date, rows in groups.items()}


def refresh_timeline(path, entries, *, now=None):
    """Finalize today's draft before rotating generated views."""
    day, groups = timeline_rows(entries, now=now)
    root = Path(path).parent / 'memory'
    with _TIMELINE_LOCK:
        _rotate_views(root, day, groups)


def _rotate_views(root, day, groups):
    state_path = root / 'timeline-state.json'
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.is_file() else {}
    fingerprints = state.setdefault('fingerprints', {})
    finalized = state.setdefault('finalized', [])

    def write_view(name, body):
        view = root / name
        previous = view.read_text(encoding='utf-8') if view.is_file() else None
        old_hash = _fingerprint(previous) if previous is not None else None
        new_hash = _fingerprint(body)
        known = fingerprints.get(name, [])
        if previous is not None and previous != body and old_hash not in known:
            logging.getLogger(__name__).warning('保留手工修改的角色记忆视图 %s', view)
            return False
        if previous == body:
            if known != [new_hash]:
                fingerprints[name] = [new_hash]
                atomic_write_json(state_path, state)
            return True
        if previous is None and not body:
            return True
        # Both hashes remain valid if the process stops immediately after replacing the view.
        fingerprints[name] = [value for value in (old_hash, new_hash) if value is not None]
        atomic_write_json(state_path, state)
        atomic_write_text(view, body)
        fingerprints[name] = [new_hash]
        atomic_write_json(state_path, state)
        return True

    previous_day = date.fromisoformat(state['day']) if state.get('day') else day
    if previous_day > day:
        return
    if previous_day < day and previous_day.isoformat() not in finalized:
        today = root / 'today.md'
        draft = today.read_text(encoding='utf-8') if today.is_file() else ''
        if _fingerprint(draft) in fingerprints.get('today.md', []):
            archived = draft
        else:
            archived = '\n'.join(groups.get(previous_day, ()))[:TODAY_LIMIT]
        if archived:
            write_view(f'daily/{previous_day.isoformat()}.md', archived)
            finalized.append(previous_day.isoformat())
            atomic_write_json(state_path, state)

    for stamp in finalized:
        archived_day = date.fromisoformat(stamp)
        if archived_day not in groups:
            continue
        name = f'daily/{archived_day.isoformat()}.md'
        projection = root / name
        if projection.is_file():
            content = projection.read_text(encoding='utf-8')
            if _fingerprint(content) in fingerprints.get(name, []):
                current = groups[archived_day]
                kept = [line for line in content.splitlines() if line in current]
                groups[archived_day] = list(dict.fromkeys([*kept, *current]))
    recent_days = [day - timedelta(days=offset) for offset in range(1, RECENT_DAYS + 1)]
    days = {date: '\n'.join(groups.get(date, ()))[:DAY_LIMIT] for date in recent_days}
    for stamp, body in days.items():
        if stamp.isoformat() not in finalized:
            write_view(f'daily/{stamp.isoformat()}.md', body)
    week = '\n'.join(f'{date.isoformat()} {text}' for date, text in days.items() if text)
    archive = {date: texts for date, texts in groups.items() if date < recent_days[-1]}
    write_view('week.md', week[:WEEK_LIMIT])
    write_view('longterm.md', timeline_context(day, archive, limit=LONGTERM_LIMIT, label='长期'))
    write_view('today.md', '\n'.join(groups.get(day, ()))[:TODAY_LIMIT])
    if state.get('day') != day.isoformat():
        state['day'] = day.isoformat()
        atomic_write_json(state_path, state)


def _fingerprint(body):
    return sha256(body.encode('utf-8')).hexdigest()


def _active_source_groups(path, now):
    entries = read_persona_facts(path)
    _, groups = timeline_rows(safe_memory_entries(entries).values(), now=now)
    return {day.isoformat(): texts for day, texts in groups.items()}


def _verified_distillation(root, name, record, groups):
    if not isinstance(record, dict) or not (sources := record.get('sources')):
        return None
    if any(not groups.get(day) or _fingerprint('\n'.join(groups[day])) != expected
           for day, expected in sources.items()):
        return None
    output = root / name
    if not output.is_file():
        return None
    text = output.read_text(encoding='utf-8')
    if _fingerprint(text) == record.get('output_hash') and sanitize(text) == text:
        return text
    return None


def recall_distillations(path, groups):
    """Return verifiable outputs and the exact dates they can replace."""
    root = path.parent / 'memory'
    indexed = {day.isoformat(): texts for day, texts in groups.items()}
    try:
        with _TIMELINE_LOCK:
            state_path = root / 'timeline-state.json'
            if not state_path.is_file():
                return []
            state = json.loads(state_path.read_text(encoding='utf-8'))
            results = []
            completed = state.get('longterm_distilled', {})
            through = completed.get('through', '')
            if through in indexed:
                text = _verified_distillation(root, f'longterm-distilled/{through}.md', completed, indexed)
                if text:
                    results.append(('长期摘要', tuple(completed['sources']), text))
            for day, record in state.get('daily_distilled_outputs', {}).items():
                if day in indexed:
                    text = _verified_distillation(root, f'daily-distilled/{day}.md', record, indexed)
                    if text:
                        results.append((day, (day,), text))
            return results
    except (OSError, ValueError, TypeError, AttributeError):
        logging.getLogger(__name__).warning('角色记忆蒸馏视图无法验证，使用原时间线', exc_info=True)
        return []


def pending_daily_distillation(path, *, now=None):
    day = (logical_day(now or datetime.now()) - timedelta(days=1)).isoformat()
    root = Path(path).parent / 'memory'
    with _TIMELINE_LOCK:
        state_path = root / 'timeline-state.json'
        if not state_path.is_file():
            return None
        state = json.loads(state_path.read_text(encoding='utf-8'))
        if day not in state.get('finalized', []):
            return None
        source = root / 'daily' / f'{day}.md'
        output = root / 'daily-distilled' / f'{day}.md'
        if not source.is_file() or output.exists():
            return None
        archive = source.read_text(encoding='utf-8')
        fingerprint = _fingerprint(archive)
        if fingerprint not in state.get('fingerprints', {}).get(f'daily/{day}.md', []):
            return None
        material = '\n'.join(line for line in archive.splitlines() if line.strip() and sanitize(line) == line)
        if not material:
            return None
        key = (day, fingerprint)
        if state.get('daily_distilled') == list(key):
            return None
        current = _active_source_groups(path, now).get(day, [])
        if not current or archive.splitlines() != current:
            return None
        return key, material, {day: _fingerprint('\n'.join(current))}


def save_daily_distillation(path, key, text, *, now=None):
    root = Path(path).parent / 'memory'
    day, _ = key
    with _TIMELINE_LOCK:
        pending = pending_daily_distillation(path, now=now)
        if not pending or pending[0] != key:
            return False
        output = root / 'daily-distilled' / f'{day}.md'
        if not _write_distillation(output, text):
            return False
        state_path = root / 'timeline-state.json'
        state = json.loads(state_path.read_text(encoding='utf-8'))
        state['daily_distilled'] = list(key)
        daily_outputs = state.setdefault('daily_distilled_outputs', {})
        daily_outputs[day] = {'output_hash': _fingerprint(text), 'sources': pending[2]}
        for old_day in sorted(daily_outputs)[:-32]:
            del daily_outputs[old_day]
        atomic_write_json(state_path, state)
        return True


def pending_longterm_distillation(path, *, now=None):
    cutoff = (logical_day(now or datetime.now()) - timedelta(days=RECENT_DAYS)).isoformat()
    root = Path(path).parent / 'memory'
    with _TIMELINE_LOCK:
        state_path = root / 'timeline-state.json'
        if not state_path.is_file():
            return None
        state = json.loads(state_path.read_text(encoding='utf-8'))
        completed = state.get('longterm_distilled', {})
        watermark = completed.get('through', '')
        # Existing dated outputs count as handled even if the final state write was interrupted.
        for output in (root / 'longterm-distilled').glob('????-??-??.md'):
            try:
                stamp = date.fromisoformat(output.stem).isoformat()
            except ValueError:
                continue
            if output.is_file() and stamp < cutoff:
                watermark = max(watermark, stamp)

        material = []
        groups = _active_source_groups(path, now)
        sources = {}
        traceable = True
        for projection in sorted((root / 'daily').glob('????-??-??.md')):
            stamp = projection.stem
            if not watermark < stamp < cutoff:
                continue
            archived = projection.read_text(encoding='utf-8')
            if _fingerprint(archived) not in state.get('fingerprints', {}).get(f'daily/{stamp}.md', []):
                continue
            current = groups.get(stamp, [])
            if not current:
                continue
            if archived.splitlines() != current:
                archived = '\n'.join(current)
            sources[stamp] = _fingerprint('\n'.join(current))
            record = state.get('daily_distilled_outputs', {}).get(stamp)
            distilled = _verified_distillation(root, f'daily-distilled/{projection.name}', record, groups)
            if distilled:
                archived = distilled
            body = ' '.join(line for line in archived.splitlines() if line.strip() and sanitize(line) == line)
            if body:
                material.append((stamp, body[:TODAY_LIMIT]))
            if len(material) >= RECENT_DAYS:
                break
        if not material:
            return None

        lines = [f'{stamp} · {body}' for stamp, body in material]
        previous_day = completed.get('through')
        if previous_day in groups:
            previous = _verified_distillation(root, f'longterm-distilled/{previous_day}.md', completed, groups)
            if previous:
                lines.insert(0, '已有长期摘要：\n' + previous[:LONGTERM_LIMIT])
                sources.update(completed['sources'])
        prompt = '\n'.join(lines)
        return (material[-1][0], _fingerprint(prompt)), prompt, sources


def save_longterm_distillation(path, key, text, *, now=None):
    root = Path(path).parent / 'memory'
    through, source_hash = key
    with _TIMELINE_LOCK:
        pending = pending_longterm_distillation(path, now=now)
        if not pending or pending[0] != key:
            return False
        if not _write_distillation(root / 'longterm-distilled' / f'{through}.md', text):
            return False
        state_path = root / 'timeline-state.json'
        state = json.loads(state_path.read_text(encoding='utf-8'))
        state['longterm_distilled'] = {'through': through, 'source_hash': source_hash, 'output_hash': _fingerprint(text),
                                       'sources': pending[2]}
        atomic_write_json(state_path, state)
        return True


def _write_distillation(output, text):
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive atomic publication preserves a user's concurrent edit or new output.
    descriptor, temporary = tempfile.mkstemp(prefix='.distilled-', dir=output.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            if os.name == 'nt':
                os.rename(temporary, output)
            else:
                os.link(temporary, output)
        except FileExistsError:
            return False
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def timeline_context(day, groups, *, excluded=(), limit=TIMELINE_CONTEXT_LIMIT, label='时间线'):
    limit = min(limit, TIMELINE_CONTEXT_LIMIT)
    lines = []
    omitted = 0
    used = 0
    for date, texts in sorted(groups.items(), reverse=True):
        for text in texts:
            if text in excluded:
                continue
            date_label = '今天' if date == day else date.isoformat()
            line = f'{date_label} · {text}'
            if used + len(line) + 1 <= limit:
                lines.append(line)
                used += len(line) + 1
            else:
                omitted += 1
    while omitted:
        note = f'另有 {omitted} 条{label}记忆因长度限制未注入。'
        if used + len(note) <= limit:
            lines.append(note)
            break
        if not lines:
            break
        used -= len(lines.pop()) + 1
        omitted += 1
    return '\n'.join(lines)
