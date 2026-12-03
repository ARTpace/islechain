from datetime import datetime

import pytest

from core.persona_memory_timeline import refresh_timeline, timeline_context, timeline_rows


def summary(text, time, **overrides):
    return {'text': text, 'created_at': time, 'source': 'role', 'enabled': True,
            'pinned': False, **overrides}


def test_memory_views_follow_the_four_am_boundary_and_refresh_idempotently(tmp_path):
    path = tmp_path / 'memory.json'
    root = tmp_path / 'memory'
    entries = [summary('夜间定稿', '2026-12-02T03:58:00'),
               summary('早上开始布光', '2026-12-02T04:10:00'),
               summary('窗口以外', '2026-11-25T12:00:00')]
    now = datetime(2026, 12, 2, 9)
    refresh_timeline(path, entries, now=now)
    today = root / 'today.md'
    daily = root / 'daily' / '2026-12-01.md'
    week = root / 'week.md'
    assert today.read_text(encoding='utf-8') == '早上开始布光'
    assert daily.read_text(encoding='utf-8') == '夜间定稿'
    assert week.read_text(encoding='utf-8') == '2026-12-01 夜间定稿'
    previous = week.stat().st_mtime_ns
    refresh_timeline(path, entries, now=now)
    assert week.stat().st_mtime_ns == previous

    refresh_timeline(path, entries[1:], now=now)
    assert daily.read_text(encoding='utf-8') == ''
    assert week.read_text(encoding='utf-8') == ''


def test_recent_context_preserves_full_entries_and_redacts_credentials():
    entries = [summary('重复结果', '2026-12-02T09:00:00'),
               summary('密钥 password=sample-key', '2026-12-02T08:00:00'),
               summary('过长' * 100, '2026-12-02T07:00:00'),
               summary('禁用记忆', '2026-12-02T06:00:00', enabled=False),
               summary('用户录入', '2026-12-02T05:00:00', source='user')]
    result = timeline_context(*timeline_rows(entries, now=datetime(2026, 12, 2, 10)),
                              excluded={'重复结果'}, limit=60)
    assert result == '今天 · 密钥 password=[隐藏]\n另有 1 条时间线记忆因长度限制未注入。'


def test_longterm_uses_aged_summaries_and_keeps_source_authoritative(tmp_path):
    source = tmp_path / 'memory.json'
    source.write_text('original data', encoding='utf-8')
    memory = tmp_path / 'memory'
    summaries = [summary('旧项目收尾', '2026-11-25T12:00:00'),
                 summary('近期方案', '2026-11-26T12:00:00'),
                 summary('禁用条目', '2026-11-25T09:00:00', enabled=False)]
    refresh_timeline(source, summaries, now=datetime(2026, 12, 1, 9))
    daily = memory / 'daily' / '2026-11-25.md'
    assert daily.read_text(encoding='utf-8') == '旧项目收尾'
    longterm = memory / 'longterm.md'
    assert not longterm.exists()

    refresh_timeline(source, summaries, now=datetime(2026, 12, 2, 9))
    assert daily.read_text(encoding='utf-8') == '旧项目收尾'
    assert longterm.read_text(encoding='utf-8') == '2026-11-25 · 旧项目收尾'
    assert '旧项目收尾' not in (memory / 'week.md').read_text(encoding='utf-8')
    assert source.read_text(encoding='utf-8') == 'original data'

    refresh_timeline(source, summaries[1:], now=datetime(2026, 12, 2, 9))
    assert longterm.read_text(encoding='utf-8') == ''


def test_timeline_context_trims_older_rows_before_recent_rows():
    entries = [summary('最新方案', '2026-12-02T09:00:00'),
               summary('旧项目' * 90, '2026-11-25T12:00:00')]
    result = timeline_context(*timeline_rows(entries, now=datetime(2026, 12, 2, 10)), limit=60)
    assert result == '今天 · 最新方案\n另有 1 条时间线记忆因长度限制未注入。'


def test_rollover_archives_before_derived_views_and_recovers_after_interruption(tmp_path, monkeypatch):
    from core import persona_memory_timeline as timeline

    source = tmp_path / 'memory.json'
    root = tmp_path / 'memory'
    summaries = [summary('昨夜最终稿', '2026-12-02T03:57:00'),
                 summary('今天的新稿', '2026-12-02T04:05:00'),
                 summary('需要滚入长期', '2026-11-25T12:00:00')]
    refresh_timeline(source, summaries, now=datetime(2026, 12, 2, 3, 59))
    actual_write = timeline.atomic_write_text
    writes = []

    def tracked_write(path, body):
        writes.append(path.relative_to(root).as_posix())
        actual_write(path, body)
        if path.name == 'longterm.md':
            raise OSError('simulated interruption after replacing output')

    monkeypatch.setattr(timeline, 'atomic_write_text', tracked_write)
    with pytest.raises(OSError):
        refresh_timeline(source, summaries, now=datetime(2026, 12, 2, 4, 6))
    assert writes == ['daily/2026-12-01.md', 'week.md', 'longterm.md']
    assert (root / writes[0]).read_text(encoding='utf-8') == '昨夜最终稿'
    assert (root / 'today.md').read_text(encoding='utf-8') == '昨夜最终稿'
    monkeypatch.setattr(timeline, 'atomic_write_text', actual_write)
    refresh_timeline(source, summaries, now=datetime(2026, 12, 2, 4, 6))
    assert (root / 'today.md').read_text(encoding='utf-8') == '今天的新稿'
    assert (root / 'longterm.md').read_text(encoding='utf-8') == '2026-11-25 · 需要滚入长期'
    stamps = {file: file.stat().st_mtime_ns for file in root.rglob('*') if file.is_file()}
    refresh_timeline(source, summaries, now=datetime(2026, 12, 2, 4, 6))
    assert {file: file.stat().st_mtime_ns for file in stamps} == stamps


def test_rollover_preserves_user_edited_views(tmp_path, caplog):
    source = tmp_path / 'memory.json'
    root = tmp_path / 'memory'
    summaries = [summary('昨天的原始事实', '2026-12-01T22:00:00'),
                 summary('今天的原始事实', '2026-12-02T09:00:00')]
    refresh_timeline(source, summaries, now=datetime(2026, 12, 1, 23))
    for name in ('today.md', 'week.md'):
        (root / name).write_text('手工编辑', encoding='utf-8')
    refresh_timeline(source, summaries, now=datetime(2026, 12, 2, 10))
    for name in ('today.md', 'week.md'):
        assert (root / name).read_text(encoding='utf-8') == '手工编辑'
    assert (root / 'daily' / '2026-12-01.md').read_text(encoding='utf-8') == '昨天的原始事实'
    assert '保留手工修改' in caplog.text
