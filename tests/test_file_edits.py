"""本轮文件改动（core/checkpoints.py 的 turn / diff / 按轮绑定）单元测试。

只测纯文件逻辑，不启服务：绑定一轮、多文件、多次编辑合并、撤销后状态、二进制跳过。
"""
from pathlib import Path

import pytest

from core import checkpoints


@pytest.fixture
def store(tmp_path, monkeypatch):
    """把检查点根目录换到临时目录，工作区也放临时目录里。"""
    base = tmp_path / 'lib'
    base.mkdir()
    monkeypatch.setattr(checkpoints, 'library_root', lambda *args, **kwargs: base)
    work = tmp_path / 'work'
    work.mkdir()
    return work


def _write(work: Path, rel: str, text: str, *, owner='u1', tool='fs_write') -> dict:
    target = work / rel
    checkpoints.snapshot(target, rel, tool, owner=owner, base=work)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
    return target


def test_turn_groups_writes_by_bound_id(store):
    run = checkpoints.new_turn_id()
    token = checkpoints.bind_turn(run)
    try:
        _write(store, 'notes/a.md', 'line1\nline2\nline3\n')
    finally:
        checkpoints.unbind_turn(token)

    payload = checkpoints.turn(owner='u1', run_id=run)
    assert payload['run_id'] == run
    paths = [item['path'] for item in payload['items']]
    assert paths == ['notes/a.md']
    assert payload['items'][0]['added'] == 3
    assert payload['items'][0]['removed'] == 0
    assert payload['items'][0]['undone'] is False


def test_turn_merges_repeated_edits_with_line_counts(store):
    run = checkpoints.new_turn_id()
    _write(store, 'doc.md', 'a\nb\nc\nd\n', owner='u1')
    # 第二次改：把 b 换成 B，再补一行
    target = store / 'doc.md'
    checkpoints.snapshot(target, 'doc.md', 'fs_edit', owner='u1', run_id=run, base=store)
    target.write_text('a\nB\nc\nd\ne\n', encoding='utf-8')

    # 第一笔没带 run_id 的写入会落在 15 分钟窗口那段，独立于本轮，不该混进来
    payload = checkpoints.turn(owner='u1', run_id=run)
    assert len(payload['items']) == 1
    item = payload['items'][0]
    assert item['path'] == 'doc.md'
    assert item['added'] == 2
    assert item['removed'] == 1
    assert item['steps'] == 1


def test_turn_diff_hunks_carry_lines(store):
    run = checkpoints.new_turn_id()
    (store / 'code.py').write_text('def a():\n    return 1\n', encoding='utf-8')
    token = checkpoints.bind_turn(run)
    try:
        target = store / 'code.py'
        checkpoints.snapshot(target, 'code.py', 'fs_write', owner='u1', base=store)
        target.write_text('def a():\n    return 2\ndef b():\n    return 3\n', encoding='utf-8')
    finally:
        checkpoints.unbind_turn(token)

    item = checkpoints.turn(owner='u1', run_id=run)['items'][0]
    assert item['added'] == 3
    assert item['removed'] == 1
    hunks = item['hunks']
    assert hunks and hunks[0]['header'].startswith('@@')
    kinds = [line['kind'] for hunk in hunks for line in hunk['lines']]
    assert '-' in kinds and '+' in kinds


def test_turn_then_undo_marks_undone_and_restores(store):
    run = checkpoints.new_turn_id()
    token = checkpoints.bind_turn(run)
    try:
        _write(store, 'keep.txt', 'old\n')
    finally:
        checkpoints.unbind_turn(token)

    extra = checkpoints.new_turn_id()
    token = checkpoints.bind_turn(extra)
    try:
        _write(store, 'keep.txt', 'new\n')
        _write(store, 'fresh.txt', 'created\n')
    finally:
        checkpoints.unbind_turn(token)

    payload = checkpoints.turn(owner='u1', run_id=extra)
    assert {item['path'] for item in payload['items']} == {'keep.txt', 'fresh.txt'}

    result = checkpoints.undo('', owner='u1', run_id=extra)
    assert result['failed'] == []
    assert (store / 'keep.txt').read_text(encoding='utf-8') == 'old\n'
    assert not (store / 'fresh.txt').exists()

    after = checkpoints.turn(owner='u1', run_id=extra)
    assert all(item['undone'] for item in after['items'])


def test_turn_returns_empty_for_unknown_run(store):
    assert checkpoints.turn(owner='u1', run_id='turn-nope')['items'] == []
    assert checkpoints.turn(owner='u1', run_id='')['items'] == []


def test_turn_flags_binary_without_hunks(store, tmp_path):
    run = checkpoints.new_turn_id()
    token = checkpoints.bind_turn(run)
    try:
        target = store / 'blob.bin'
        checkpoints.snapshot(target, 'blob.bin', 'fs_write', owner='u1', base=store)
        target.write_bytes(bytes(range(256)) * 4)
    finally:
        checkpoints.unbind_turn(token)

    item = checkpoints.turn(owner='u1', run_id=run)['items'][0]
    assert item['binary'] is True
    assert item['hunks'] == []


def test_detail_includes_diff_counts(store):
    run = checkpoints.new_turn_id()
    token = checkpoints.bind_turn(run)
    try:
        _write(store, 'd.md', 'x\ny\n')
    finally:
        checkpoints.unbind_turn(token)

    detail = checkpoints.detail('d.md', owner='u1', run_id=run)
    assert detail['added'] == 2
    assert detail['removed'] == 0
    assert detail['hunks']


def test_binding_survives_task_creation(store):
    """对话流里就是这样：外层绑定，create_task 跑工具循环，快照照样落进这一轮。"""
    import asyncio

    run = checkpoints.new_turn_id()

    async def turn():
        token = checkpoints.bind_turn(run)

        async def work():
            await asyncio.sleep(0)
            _write(store, 'task.md', 'hello\n')

        task = asyncio.create_task(work())
        try:
            await task
        finally:
            checkpoints.unbind_turn(token)

    asyncio.run(turn())
    items = checkpoints.turn(owner='u1', run_id=run)['items']
    assert [item['path'] for item in items] == ['task.md']


def test_contextvar_isolation_between_turns(store):
    first = checkpoints.new_turn_id()
    second = checkpoints.new_turn_id()
    for run, text in ((first, 'one\n'), (second, 'two\n')):
        token = checkpoints.bind_turn(run)
        try:
            _write(store, 'r%s.md' % run[-3:], text)
        finally:
            checkpoints.unbind_turn(token)

    assert len(checkpoints.turn(owner='u1', run_id=first)['items']) == 1
    assert len(checkpoints.turn(owner='u1', run_id=second)['items']) == 1
    assert checkpoints.current_turn() == ''
