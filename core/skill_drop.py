"""拖拽导入技能包：把 ZIP 或文件夹条目整理成标准技能目录。

拖进来的东西有两种形态：
1. 一个文件夹 → 前端把目录摊平成「相对路径 + 文件」列表
2. 一个 ZIP 压缩包 → 后端在这里解开
3. 一个裸 SKILL.md → 直接当成最小技能包

三种最终都归一成 [(相对路径, 内容)]，走同一条校验与落盘路径。

校验规则与 routers/ability_packs.py 的 install_skill 保持一致：
路径不得越界或撞保留名、不得重名（大小写不敏感）、总量不超 64 MB、
根目录必须有非空 SKILL.md 且不超过 256 KB。
"""

from __future__ import annotations

import io
import re
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath

from core.persona_runtime import SKILL_NAME, parse_frontmatter

MAX_PACKAGE_BYTES = 64 * 1024 * 1024
MAX_SKILL_MD_BYTES = 256 * 1024
MAX_ENTRIES = 1024

# 压缩包里的这些目录是打包噪音，不属于技能内容
_IGNORED_PREFIXES = ('__MACOSX/', '.git/', 'node_modules/', '__pycache__/')
_IGNORED_NAMES = ('.DS_Store', 'Thumbs.db', 'desktop.ini')


def sanitize_name(raw: str) -> str:
    """把任意标题压成合法的技能目录名（与 SKILL_NAME 同款字符集）。"""
    slug = re.sub(r'[^a-z0-9-]+', '-', str(raw or '').strip().lower())
    return slug.strip('-')[:64].strip('-')


def _is_ignored(path: str) -> bool:
    if path.startswith(_IGNORED_PREFIXES):
        return True
    return path.rsplit('/', 1)[-1] in _IGNORED_NAMES


def decode_zip(raw: bytes) -> list[tuple[str, bytes]]:
    """ZIP 字节 → [(相对路径, 内容)]。解不开就当无效包，不猜。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            items = [item for item in bundle.infolist() if not item.is_dir()]
            if len(items) > MAX_ENTRIES:
                raise ValueError('技能包文件过多')
            files = []
            for item in items:
                path = item.filename.replace('\\', '/').lstrip('/')
                if not path or _is_ignored(path):
                    continue
                files.append((path, bundle.read(item)))
            return files
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError('技能包不是有效的 ZIP') from exc


def unpack(entries: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """把拖进来的条目归一成技能包条目。

    只有一个条目且是压缩包时先解开——不管它是叫 .zip 还是只是恰好是 zip 格式。
    """
    if len(entries) == 1:
        path, blob = entries[0]
        if path.lower().endswith('.zip') or blob[:2] == b'PK':
            return decode_zip(blob)
    return entries


def strip_root(files: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """剥掉最外层目录，让 SKILL.md 落到根。

    拖进来的文件夹本身常就叫技能名，ZIP 里也多包一层；两种都要归一。
    """
    paths = [path for path, _ in files]
    if 'SKILL.md' in paths:
        return files
    tops = {path.split('/', 1)[0] for path in paths if '/' in path}
    if len(tops) != 1:
        raise ValueError('技能包根目录找不到 SKILL.md')
    prefix = tops.pop() + '/'
    stripped = [(path[len(prefix):], blob) for path, blob in files if path.startswith(prefix)]
    if not any(path == 'SKILL.md' for path, _ in stripped):
        raise ValueError('技能包根目录找不到 SKILL.md')
    return stripped


def validate(files: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """路径合法、不重名、体量达标、根目录有合法 SKILL.md。"""
    if len(files) > MAX_ENTRIES:
        raise ValueError('技能包文件过多')
    cleaned: dict[str, bytes] = {}
    seen: set[str] = set()
    total = 0
    for relative, blob in files:
        if not isinstance(relative, str) or not relative or len(relative) > 240:
            raise ValueError('技能文件夹或文件路径无效')
        if _is_ignored(relative):
            continue
        parts = relative.split('/')
        if any(not re.fullmatch(r'[^<>:"\\|?*\x00-\x1f]+', part)
               or part.endswith(('.', ' ')) or part in ('.', '..')
               or PureWindowsPath(part).is_reserved() for part in parts):
            raise ValueError('技能文件夹或文件路径无效')
        key = relative.casefold()
        if key in seen:
            raise ValueError('技能包有重名文件')
        seen.add(key)
        total += len(blob)
        if total > MAX_PACKAGE_BYTES:
            raise ValueError('技能包超过 64 MB')
        cleaned[relative] = blob
    entry = cleaned.get('SKILL.md')
    if entry is None:
        raise ValueError('技能包根目录需要 SKILL.md')
    if len(entry) > MAX_SKILL_MD_BYTES:
        raise ValueError('SKILL.md 超过 256 KB')
    try:
        text = entry.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ValueError('SKILL.md 须为 UTF-8 文件') from exc
    if not text.strip():
        raise ValueError('SKILL.md 须为非空 UTF-8 文件')
    return list(cleaned.items())


def derive_name(files: list[tuple[str, bytes]], fallback: str = '') -> str:
    """技能目录名：优先用 SKILL.md 里写的 name，其次用来源文件夹或压缩包名。"""
    body = dict(files).get('SKILL.md', b'')
    meta, _ = parse_frontmatter(body.decode('utf-8-sig', errors='replace'))
    candidate = sanitize_name(meta.get('name') or '')
    if not candidate:
        candidate = sanitize_name(fallback)
    if not candidate:
        raise ValueError('无法确定技能名称')
    return candidate


def install(root: Path, files: list[tuple[str, bytes]], fallback: str = '') -> str:
    """把解好的条目装进技能目录，返回技能 id。

    先在临时目录里装好再改名，中途失败不会留下半个技能目录。
    """
    cleaned = validate(strip_root(unpack(files)))
    name = derive_name(cleaned, fallback)
    if not SKILL_NAME.match(name):
        raise ValueError('技能名称无效')
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    if target.exists():
        raise FileExistsError(name)
    with tempfile.TemporaryDirectory(dir=root) as staging:
        package = Path(staging) / name
        package.mkdir()
        for relative, blob in cleaned:
            path = package / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
        package.rename(target)
    return name
