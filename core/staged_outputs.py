"""产物暂存：把工作目录里的文件复制到 ability-library/outputs/<日期>/，给一个能直接打开的站内链接。

不移动、不改动原文件；重名自动加序号；单文件 20MB 上限。
暂存区不在工作目录里，预览走 /api/packs/outputs/file 这条独立只读路由。
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

MAX_BYTES = 20 * 1024 * 1024
MAX_NAME = 120


def _root(library_root=None):
    if library_root:
        return Path(library_root)
    from routers.ability_packs import _library_dir

    return Path(_library_dir())


def outputs_root(library_root=None):
    return _root(library_root) / 'outputs'


def _relative(path, library_root=None):
    try:
        return path.relative_to(_root(library_root)).as_posix()
    except ValueError:
        return path.as_posix()


def _unique(folder, name):
    """同名文件加 -2 / -3 后缀，不覆盖任何已有产物。"""
    stem, dot, suffix = name.rpartition('.')
    if not dot:
        stem, suffix = name, ''
    candidate = name
    index = 2
    while (folder / candidate).exists():
        candidate = '%s-%d%s' % (stem, index, ('.' + suffix) if suffix else '')
        index += 1
        if index > 999:
            raise ValueError('同名文件太多，请换个名字')
    return candidate


def stage(path, name='', *, base_url='http://127.0.0.1:7000', library_root=None):
    """复制一份到暂存区，返回相对路径、字节数和预览链接。"""
    from core import workspace_files

    source = workspace_files._resolve(path)
    if not source.is_file():
        raise ValueError('文件不存在：%s' % path)
    size = source.stat().st_size
    if size > MAX_BYTES:
        raise ValueError('文件太大（%.1f MB），暂存上限 20 MB' % (size / 1048576))
    wanted = str(name or '').strip() or source.name
    wanted = Path(wanted.replace('\\', '/')).name[:MAX_NAME]
    if not wanted or wanted in ('.', '..'):
        raise ValueError('文件名无效')
    folder = outputs_root(library_root) / datetime.now().strftime('%Y%m%d')
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / _unique(folder, wanted)
    shutil.copy2(source, target)
    relative = _relative(target, library_root)
    return {'path': relative, 'name': target.name, 'bytes': size,
            'folder': str(folder),
            'url': '%s/static/app/workspace-preview.html?output=%s'
                   % (base_url.rstrip('/'), quote(relative))}


def resolve(relative, library_root=None):
    """解析暂存区内的路径（形如 outputs/20261202/a.md）；越界和目录外一律拒绝。"""
    text = str(relative or '').strip().replace('\\', '/')
    if not text or text.startswith('/') or '..' in text.split('/'):
        raise ValueError('需要暂存区内的相对路径')
    root = _root(library_root).resolve()
    target = (root / text).resolve()
    area = outputs_root(library_root).resolve()
    if target != area and area not in target.parents:
        raise ValueError('路径越界：只能读暂存区里的产物')
    return target


def recent(limit=20, library_root=None):
    """列最近的暂存产物，给页面做「产物」一栏。"""
    root = outputs_root(library_root)
    if not root.is_dir():
        return []
    rows = [item for item in root.rglob('*') if item.is_file()]
    rows.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    try:
        limit = max(1, min(200, int(limit)))
    except (TypeError, ValueError):
        limit = 20
    return [{'path': _relative(item, library_root), 'name': item.name,
             'bytes': item.stat().st_size, 'modified_at': int(item.stat().st_mtime * 1000)}
            for item in rows[:limit]]
