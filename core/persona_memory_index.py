"""Search projection of the editable role memory file."""

import hashlib
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timedelta

from core.generation_data import sanitize

TRACKS = ('profile', 'work')
SCOPES = ('image', 'video', 'model3d', 'game', 'global')
WORK_KINDS = ('param', 'style', 'project', 'ban', 'workflow')
_WORK_TERMS = re.compile(r'参数|尺寸|步数|模型|工具|工作流|文件名|项目|交付|禁止|\b(?:lora|cfg|steps|workflow)\b|\d{2,5}\s*[x×]\s*\d{2,5}', re.I)
_CJK = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]+')


def _search_tokens(value):
    # HanaAgent fact-store approach: Unicode lexical terms plus CJK bigrams and trigrams.
    value = unicodedata.normalize('NFKC', value).casefold()
    tokens = re.findall(r'[^\W_]+', value)
    tokens.extend(re.findall(r'(?<!\d)\d{1,5}(?=x\d)|(?<=\dx)\d{1,5}(?!\d)', value))
    for run in _CJK.findall(value):
        for width in (2, 3):
            tokens.extend(run[i:i + width] for i in range(len(run) - width + 1))
    return list(dict.fromkeys(tokens))


def safe_memory_entries(memory, *, include_disabled=False):
    return {
        key: item for key, item in memory.items()
        if isinstance(item, dict) and (include_disabled or item.get('enabled', True)) and isinstance(item.get('text'), str)
        and item['text'] and sanitize(item['text']) == item['text']
        and sanitize(item.get('value')) == item.get('value')
    }


def memory_metadata(item):
    """Accept schema-checked facts alongside text-only history and manual notes."""
    if item.get('track') == 'profile':
        return {'track': 'profile'}
    if item.get('track') == 'work':
        kind, value, scope = item.get('kind'), item.get('value'), item.get('scope')
        ttl, confidence = item.get('ttl_days', 90), item.get('confidence')
        valid_ttl = kind == 'ban' or (type(ttl) is int and 1 <= ttl <= 365)
        if (kind in WORK_KINDS and isinstance(value, str) and 0 < len(value.strip()) <= 240
                and scope in SCOPES and valid_ttl and confidence in ('explicit', 'inferred')
                and sanitize(value) == value):
            return {'track': 'work', 'kind': kind, 'value': value.strip(), 'scope': scope,
                    'ttl_days': None if kind == 'ban' else ttl, 'confidence': confidence}
        return None
    if 'track' in item:
        return None
    return {}


def _age_days(item, now):
    try:
        created = datetime.fromisoformat(item.get('created_at') or '').timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return 0
    return max(0, (now.timestamp() - created) / timedelta(days=1).total_seconds())


def is_expired(item, now):
    ttl = item.get('ttl_days')
    return type(ttl) is int and not item.get('pinned') and _age_days(item, now) > ttl


def _project(entry_id, item, now):
    text = item['text']
    metadata = memory_metadata(item) or {}
    if not metadata:
        metadata['track'] = 'work' if _WORK_TERMS.search(text) else 'profile'
    return {'id': entry_id, 'text': text, 'pinned': bool(item.get('pinned')),
            **metadata, 'expired': is_expired(item, now), 'age_days': _age_days(item, now)}


def search_memory(path, memory, query, *, scope=None, track=None, limit=8, now=None, manage=False, read_only=False):
    """Synchronize a disposable FTS index and rank within the same transaction."""
    now = now or datetime.now()
    entries = safe_memory_entries(memory, include_disabled=manage)
    items = [_project(key, item, now) for key, item in entries.items()]
    location = path.parent / 'memory' / 'facts.db'
    if not items and not location.exists():
        return []
    rows = [(item['id'], ' '.join(_search_tokens(item['text'] + ' ' + item.get('value', ''))))
            for item in items]
    fingerprint = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    terms = _search_tokens(query[:512])[:128]
    expression = ' OR '.join(f'"{term}"' for term in terms)
    transient = manage or read_only
    if not transient:
        location.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(':memory:' if transient else location, timeout=1)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS source (fingerprint TEXT)')
        db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(entry_id UNINDEXED, search_text)')
        if db.execute('SELECT fingerprint FROM source').fetchone() != (fingerprint,):
            db.execute('DELETE FROM facts_fts')
            db.executemany('INSERT INTO facts_fts VALUES (?, ?)', rows)
            db.execute('DELETE FROM source')
            db.execute('INSERT INTO source VALUES (?)', (fingerprint,))
        ranks = dict(db.execute('SELECT entry_id, -bm25(facts_fts) FROM facts_fts WHERE facts_fts MATCH ?',
                                (expression,))) if expression else {}
    results = []
    for item in items:
        priority = 2 if item['pinned'] else int(item.get('kind') == 'ban')
        if manage:
            if ((track and item['track'] != track) or (scope and item.get('scope') != scope)
                    or (query.strip() and item['id'] not in ranks)):
                continue
            original = entries[item['id']]
            item.update(enabled=original.get('enabled', True), source=original.get('source', 'user'),
                        created_at=original.get('created_at', ''))
        elif not priority and (track and item['track'] != track or item['id'] not in ranks):
            continue
        score = ranks.get(item['id'], 0) / (1 + item.pop('age_days') / 90)
        score *= 1.5 if scope and item.get('scope') == scope else 1
        score *= 1.3 if item.get('confidence') == 'explicit' else 1
        score *= 0.4 if item['expired'] else 1
        results.append((priority, score, {**item, 'score': score}))
    results.sort(key=lambda row: row[:2], reverse=True)
    return [row[2] for row in results[:limit]]
