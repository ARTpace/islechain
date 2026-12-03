"""工作区文件工具：给角色对话一套「被关在全局工作目录里」的读写能力。

对齐 openhanako 的思路（agent 直接用 Read/Write/Edit 改自己的记忆和项目文件），
但这里不暴露任意路径：所有操作都相对 `ability-library/workspace.json` 里的 workdir，
越界、绝对路径、盘符路径一律拒绝，`.git` / `node_modules` 这类目录不列不搜。
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

MAX_READ_BYTES = 512_000
MAX_WRITE_BYTES = 512_000
MAX_LIST = 300
MAX_GLOB = 200
MAX_GREP = 60
MAX_GREP_FILE_BYTES = 256_000
DEFAULT_READ_LINES = 400
MAX_READ_LINES = 2000
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', 'venv', 'dist', 'build', '.idea', '.vscode', '.mypy_cache'}


def workspace_root(root=None):
    """工作目录来自全局设置；没设置就明确报错，别偷偷退回到某个默认目录。"""
    if root is not None:
        return Path(root).resolve()
    from routers.ability_packs import read_workspace_settings

    workdir = str(read_workspace_settings().get('workdir') or '').strip()
    if not workdir:
        raise ValueError('还没有设置工作目录：在页面顶栏「全局规则」里填一个目录')
    base = Path(workdir).expanduser()
    if not base.is_dir():
        raise ValueError('工作目录不存在：%s' % workdir)
    return base.resolve()


def _resolve(rel, root=None):
    text = str(rel or '').strip().replace('\\', '/')
    if not text:
        raise ValueError('需要相对工作目录的路径，或开启完全访问后用绝对路径')
    if len(text) > 500:
        raise ValueError('路径过长')
    absolute = Path(text).is_absolute() or bool(re.match(r'^[A-Za-z]:', text))
    if absolute:
        if root is not None:
            raise ValueError('只接受相对工作目录的路径')
        from routers.ability_packs import access_level

        if access_level() != 'full':
            raise ValueError('当前是工作目录模式；要用绝对路径，先在「全局规则」里开启完全访问')
        return Path(text).expanduser().resolve()
    base = workspace_root(root)
    target = (base / text).resolve()
    if target != base and base not in target.parents:
        raise ValueError('路径越界：只能在工作目录内操作')
    return target


def _rel(path, base):
    try:
        return path.relative_to(base).as_posix() or '.'
    except ValueError:
        return path.as_posix()


def _inside(path, base):
    return path == base or base in path.parents


def _is_binary(path):
    with path.open('rb') as handle:
        return b'\x00' in handle.read(4096)


def _describe(path, base):
    stat = path.stat()
    item = {'path': _rel(path, base), 'name': path.name,
            'type': 'dir' if path.is_dir() else 'file'}
    if path.is_file():
        item['size'] = stat.st_size
        item['suffix'] = path.suffix.lower()
        item['mtime'] = int(stat.st_mtime * 1000)  # 文件桌面监听用：毫秒时间戳
    return item


def list_dir(path='.', depth=1, root=None):
    """列目录，最多两层、300 条；跳过依赖目录和隐藏的 .git。"""
    base = workspace_root(root)
    target = _resolve(path, root)
    if not target.exists():
        raise ValueError('路径不存在：%s' % path)
    if target.is_file():
        return {'root': str(base), 'path': _rel(target, base), 'items': [_describe(target, base)]}
    try:
        depth = max(1, min(2, int(depth)))
    except (TypeError, ValueError):
        depth = 1
    items, queue = [], [(target, 0)]
    while queue and len(items) < MAX_LIST:
        current, level = queue.pop(0)
        try:
            entries = sorted(current.iterdir(), key=lambda item: (item.is_file(), item.name.lower()))
        except OSError:
            continue
        for entry in entries:
            if len(items) >= MAX_LIST:
                break
            if entry.is_dir() and entry.name in SKIP_DIRS:
                continue
            if entry.name.startswith('.') and entry.name not in ('.env.example',):
                continue
            items.append(_describe(entry, base))
            if entry.is_dir() and level + 1 < depth:
                queue.append((entry, level + 1))
    return {'root': str(base), 'path': _rel(target, base), 'items': items, 'truncated': len(items) >= MAX_LIST}


def read_file(path, offset=0, limit=DEFAULT_READ_LINES, root=None):
    """按行读文本文件，带行号，方便模型精确改。"""
    base = workspace_root(root)
    target = _resolve(path, root)
    if not target.is_file():
        raise ValueError('文件不存在：%s' % path)
    size = target.stat().st_size
    if size > MAX_READ_BYTES:
        raise ValueError('文件太大（%d 字节），先用 fs_grep 定位再分段读' % size)
    if _is_binary(target):
        raise ValueError('这是二进制文件，不按文本读取')
    try:
        offset = max(0, int(offset))
        limit = max(1, min(MAX_READ_LINES, int(limit)))
    except (TypeError, ValueError):
        offset, limit = 0, DEFAULT_READ_LINES
    lines = target.read_text(encoding='utf-8', errors='replace').split('\n')
    chunk = lines[offset:offset + limit]
    body = '\n'.join('%6d\t%s' % (offset + index + 1, line) for index, line in enumerate(chunk))
    return {'path': _rel(target, base), 'total_lines': len(lines), 'offset': offset,
            'returned': len(chunk), 'text': body}


def write_file(path, content, root=None, *, checkpoint=True, owner='', tool='fs_write'):
    """新建或整体覆盖文本文件；覆盖前必须自己先读过。"""
    base = workspace_root(root)
    target = _resolve(path, root)
    if target == base or target.is_dir():
        raise ValueError('要写文件，不是目录')
    text = str(content or '')
    if not text:
        raise ValueError('内容为空')
    data = text.encode('utf-8')
    if len(data) > MAX_WRITE_BYTES:
        raise ValueError('内容太大（%d 字节），请拆成多个文件' % len(data))
    parts = target.relative_to(base).parts[:-1] if _inside(target, base) else ()
    if any(part in SKIP_DIRS for part in parts):
        raise ValueError('不能写进依赖或缓存目录')
    existed = target.exists()
    if checkpoint and root is None:
        from core import checkpoints

        checkpoints.snapshot(target, _rel(target, base), tool, owner=owner, base=base)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
    return {'path': _rel(target, base), 'bytes': len(data), 'created': not existed}


def edit_file(path, old, new, root=None, *, checkpoint=True, owner='', tool='fs_edit'):
    """精确替换：old 必须在文件里唯一出现，避免改错地方。"""
    base = workspace_root(root)
    target = _resolve(path, root)
    if not target.is_file():
        raise ValueError('文件不存在：%s' % path)
    if target.stat().st_size > MAX_READ_BYTES:
        raise ValueError('文件太大，先缩小再改')
    before = str(old or '')
    if not before:
        raise ValueError('old 不能为空')
    text = target.read_text(encoding='utf-8')
    count = text.count(before)
    if count == 0:
        raise ValueError('文件里没有这段原文，先 fs_read 确认')
    if count > 1:
        raise ValueError('这段原文出现 %d 次，需要带上更多上下文才能唯一匹配' % count)
    after = text.replace(before, str(new or ''), 1)
    if len(after.encode('utf-8')) > MAX_WRITE_BYTES:
        raise ValueError('改完超过大小上限')
    if checkpoint and root is None:
        from core import checkpoints

        checkpoints.snapshot(target, _rel(target, base), tool, owner=owner, base=base)
    target.write_text(after, encoding='utf-8')
    return {'path': _rel(target, base), 'replaced': len(before)}


def glob_files(pattern, root=None):
    """按 glob 找工作目录里的文件，最多 200 条。"""
    base = workspace_root(root)
    text = str(pattern or '').strip().replace('\\', '/')
    if not text:
        raise ValueError('需要 glob 模式，例如 **/*.py')
    if text.startswith('/') or re.match(r'^[A-Za-z]:', text):
        raise ValueError('只接受相对工作目录的模式')
    matches = []
    for candidate in base.rglob(text):
        if len(matches) >= MAX_GLOB:
            break
        if any(part in SKIP_DIRS or part.startswith('.') for part in candidate.relative_to(base).parts[:-1]):
            continue
        matches.append(_rel(candidate, base))
    return {'pattern': text, 'files': matches, 'truncated': len(matches) >= MAX_GLOB}


def grep_files(pattern, glob='', root=None):
    """正则搜索文本文件，返回 path:line:text，最多 60 条命中。"""
    base = workspace_root(root)
    expression = str(pattern or '').strip()
    if not expression:
        raise ValueError('需要搜索的正则')
    try:
        regex = re.compile(expression)
    except re.error as exc:
        raise ValueError('正则写错了：%s' % exc) from exc
    name_filter = str(glob or '').strip() or '*'
    hits = []
    for candidate in base.rglob('*'):
        if len(hits) >= MAX_GREP:
            break
        if not candidate.is_file():
            continue
        parts = candidate.relative_to(base).parts
        if any(part in SKIP_DIRS or part.startswith('.') for part in parts[:-1]):
            continue
        if not fnmatch.fnmatch(candidate.name, name_filter):
            continue
        try:
            if candidate.stat().st_size > MAX_GREP_FILE_BYTES or _is_binary(candidate):
                continue
            for number, line in enumerate(candidate.read_text(encoding='utf-8', errors='replace').split('\n'), 1):
                if regex.search(line):
                    hits.append('%s:%d:%s' % (_rel(candidate, base), number, line.strip()[:200]))
                    if len(hits) >= MAX_GREP:
                        break
        except OSError:
            continue
    return {'pattern': expression, 'glob': name_filter, 'hits': hits, 'truncated': len(hits) >= MAX_GREP}


PREVIEW_SUFFIXES = {'.html', '.htm', '.md', '.svg', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.txt'}


def preview_url(path, base_url='http://127.0.0.1:7000', root=None):
    """给文件生成站内预览链接；只允许能安全渲染的文本/图片类型。"""
    target = _resolve(path, root)
    if not target.is_file():
        raise ValueError('文件不存在：%s' % path)
    if target.suffix.lower() not in PREVIEW_SUFFIXES:
        raise ValueError('这个类型不支持预览：%s' % (target.suffix or '无后缀'))
    from urllib.parse import quote

    relative = _rel(target, workspace_root(root))
    return {'path': relative, 'url': '%s/static/app/workspace-preview.html?path=%s'
            % (base_url, quote(relative))}
