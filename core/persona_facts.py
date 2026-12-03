"""The editable role memory store and its legacy import."""

from contextlib import contextmanager
from copy import deepcopy
import json
from threading import RLock
from uuid import NAMESPACE_URL, uuid5

from core.json_store import atomic_write_json, atomic_write_text


_TITLE = '# 角色记忆'
_GUIDE = '<!-- 修改引用块正文。新增条目可另起一行写 - 记忆内容。删除条目时连同元数据行一起删。 -->'
_ENTRY = '<!-- islechain-memory '
_LOCK = RLock()


def facts_path(legacy_path):
    return legacy_path.parent / 'memory' / 'facts.md'


def _read_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _parse_facts(raw):
    entries = {}
    occurrences = {}
    metadata = None
    body = []

    def add(key, item):
        if key in entries:
            raise ValueError('facts.md 存在重复条目编号')
        entries[key] = item

    def finish():
        if metadata is not None:
            key, fields = metadata
            add(key, {**fields, 'text': '\n'.join(body)})
            body.clear()

    for line in raw.decode('utf-8-sig').split('\n'):
        line = line.removesuffix('\r')
        if metadata is not None and (line == '>' or line.startswith('> ')):
            body.append(line[2:])
            continue
        finish()
        metadata = None
        if not line.strip() or line in (_TITLE, _GUIDE):
            continue
        if line.startswith(_ENTRY) and line.endswith(' -->'):
            metadata = json.loads(line[len(_ENTRY):-4])
            if (not isinstance(metadata, list) or len(metadata) != 2
                    or not isinstance(metadata[0], str) or not metadata[0]
                    or not isinstance(metadata[1], dict)):
                raise ValueError('facts.md 的条目元数据格式无效')
        elif line.startswith('- ') and (text := line[2:].strip()):
            number = occurrences.get(text, 0) + 1
            prefix = 'islechain:role-memory:' + text
            key = str(uuid5(NAMESPACE_URL, f'{prefix}\0{number}'))
            while key in entries:
                number += 1
                key = str(uuid5(NAMESPACE_URL, f'{prefix}\0{number}'))
            occurrences[text] = number
            add(key, {'id': key, 'text': text, 'source': 'user', 'enabled': True, 'pinned': False})
        else:
            raise ValueError('facts.md 包含无法识别的行，请检查条目格式')
    finish()
    return entries


def _format_facts(entries):
    blocks = [_TITLE + '\n' + _GUIDE]
    for key, item in entries.items():
        fields = {field: value for field, value in item.items() if field != 'text'}
        metadata = json.dumps([key, fields], ensure_ascii=False).replace('-->', '--\\u003e')
        text = item['text'].replace('\r\n', '\n')
        body = '\n'.join('> ' + line for line in text.split('\n'))
        blocks.append(f'{_ENTRY}{metadata} -->\n{body}')
    return '\n\n'.join(blocks) + '\n'


def _read_snapshot(legacy_path):
    path = facts_path(legacy_path)
    raw = _read_bytes(path)
    if raw is not None:
        return path, raw, _parse_facts(raw)
    if legacy_path.with_suffix('.json.legacy.bak').exists():
        raise ValueError('已迁移的角色记忆缺少 facts.md，请恢复该文件')
    legacy = _read_bytes(legacy_path)
    entries = json.loads(legacy) if legacy is not None else {}
    if not isinstance(entries, dict) or any(
        not isinstance(item, dict) or not isinstance(item.get('text'), str)
        for item in entries.values()
    ):
        raise ValueError('旧角色记忆文件格式无效，请检查 memory.json')
    return legacy_path, legacy, entries


def read_persona_facts(legacy_path):
    with _LOCK:
        return _read_snapshot(legacy_path)[2]


@contextmanager
def edit_persona_facts(legacy_path):
    """Apply an in-process edit to a fresh snapshot and detect outside edits before publication."""
    with _LOCK:
        destination = facts_path(legacy_path)
        backup = legacy_path.with_suffix('.json.legacy.bak')
        source, raw, previous = _read_snapshot(legacy_path)
        entries = deepcopy(previous)
        yield entries
        if entries != previous or (source == legacy_path and raw is not None):
            if _read_bytes(source) != raw or (source != destination and destination.exists()):
                raise ValueError('角色记忆已更新，请重试')
            atomic_write_text(destination, _format_facts(entries))
        if source == legacy_path and raw is not None and _read_bytes(legacy_path) == raw:
            if not backup.exists():
                legacy_path.rename(backup)


def export_legacy_facts(legacy_path):
    """Export current facts for downgrade and keep both the original backup and Markdown."""
    with _LOCK:
        if legacy_path.exists():
            raise FileExistsError(f'已存在 {legacy_path}')
        raw = facts_path(legacy_path).read_bytes()
        atomic_write_json(legacy_path, _parse_facts(raw))


if __name__ == '__main__':
    from argparse import ArgumentParser
    from pathlib import Path

    parser = ArgumentParser(description='导出当前角色记忆，供旧版读取')
    parser.add_argument('legacy_path', type=Path, metavar='MEMORY_JSON')
    args = parser.parse_args()
    if args.legacy_path.name != 'memory.json':
        parser.error('请指定角色目录下的 memory.json 路径')
    try:
        export_legacy_facts(args.legacy_path)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
