"""角色包：照 openhanako 的做法，把「一个角色」的全部资料收进它自己的目录。

目录结构（ability-library/personas/<sha256(id)>/）：

    card.json          角色卡（prompt、标准、技能绑定、外观设定…）
    avatar.png         头像（从 thumbnails/avatars 复制过来，只读镜像）
    head.png           头像特写（有就复制）
    memory/            记忆真相源（facts.md / today.md / week.md / daily/ …）
    revisions/         每次整理、删除前的快照

personas.json 仍然是运行时的卡片索引（和 openhanako 的 registry 一个角色），
目录里的 card.json 是同一份数据的镜像：好处是整个文件夹可以直接拷走 / 打包分享，
也能在没有 personas.json 的机器上看懂「这是谁」。
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
import zipfile
from hashlib import sha256
from pathlib import Path

CARD_FILE = 'card.json'
INDEX_FILE = '_index.json'
MIRROR_FILES = (('avatar', 'avatar.png'), ('head', 'head.png'))
_CJK = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]')


def _library(base=None):
    if base is not None:
        return Path(base)
    from core import user_paths  # noqa: F401  保持和主程序同一套路径规则

    import main as _main

    return Path(_main.ability_library_dir())


def _personas_root(base):
    from core import user_paths

    return Path(user_paths.ability_subpath(str(_library(base)), 'personas'))


def slugify(name):
    """顾临 → gu-lin；Anima → anima；混合名按词拼起来。"""
    text = str(name or '').strip()
    if not text:
        return 'persona'
    if _CJK.search(text):
        try:
            from pypinyin import lazy_pinyin

            text = '-'.join(part for part in lazy_pinyin(text) if part.strip())
        except ImportError:
            pass
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    text = re.sub(r'[^A-Za-z0-9]+', '-', text).strip('-').lower()
    return text[:60] or 'persona'


def _index_path(base):
    return _personas_root(base) / INDEX_FILE


def read_index(base=None):
    try:
        data = json.loads(_index_path(base).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_index(base, index):
    path = _index_path(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True), encoding='utf-8')


def _legacy_dir(base, persona_id):
    return _personas_root(base) / sha256(str(persona_id).encode()).hexdigest()


def _claim(base, persona_id, name, index):
    """给这个角色挑一个不撞车的目录名：撞了就在后面加 id 的短哈希。"""
    root = _personas_root(base)
    wanted = slugify(name)
    taken = {folder: pid for pid, folder in index.items() if pid != str(persona_id)}
    if wanted not in taken and not (root / wanted).is_dir():
        return wanted
    if taken.get(wanted) is None and (root / wanted).is_dir() and wanted not in index.values():
        return wanted
    return f'{wanted}-{sha256(str(persona_id).encode()).hexdigest()[:6]}'


def _move_into(source, target):
    """把旧目录里的东西并到新目录，冲突时以新目录已有的为准。"""
    if not source.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    for child in list(source.iterdir()):
        destination = target / child.name
        if child.is_dir() and destination.is_dir():
            _move_into(child, destination)
        elif not destination.exists():
            shutil.move(str(child), str(destination))
    try:
        source.rmdir()
    except OSError:
        pass


def persona_dir(persona_id, base=None, name=None):
    """这个角色的目录：personas/<可读目录名>/。

    传了 name 才会建档/改名（用户改名字时目录跟着改）；没传就查索引，
    索引里没有、又存在老的 sha256 目录时先用老目录，下次同步再迁。
    """
    pid = str(persona_id)
    index = read_index(base)
    root = _personas_root(base)
    current = index.get(pid)
    if name:
        desired = _claim(base, pid, name, index)
        if current == desired:
            return root / current
        target = root / desired
        if current:
            _move_into(root / current, target)
        else:
            _move_into(_legacy_dir(base, pid), target)
            _move_into(root / slugify(pid), target)
        index[pid] = desired
        write_index(base, index)
        return target
    if current:
        return root / current
    legacy = _legacy_dir(base, pid)
    if legacy.is_dir():
        return legacy
    return root / slugify(pid)


def _avatar_source(persona, base):
    """头像 URL 形如 /api/packs/persona-avatars/game-systems-designer.png。"""
    url = str(persona.get('avatar') or '')
    name = url.rsplit('/', 1)[-1]
    if not name:
        return None
    folder = 'avatars' if url.startswith('/api/packs/persona-avatars/') else 'heads'
    path = Path(base) / 'thumbnails' / folder / name
    return path if path.is_file() else None


def sync_persona(persona, base=None):
    """把卡片和头像镜像进角色目录；缺什么补什么，不删任何东西。

    传了名字就会顺带把目录改成可读名（顾临 → gu-lin），旧 sha256 目录里的东西一并搬过去。
    """
    if not isinstance(persona, dict) or not persona.get('id'):
        return None
    base_path = _library(base)
    target = persona_dir(persona['id'], base_path, name=persona.get('name') or persona['id'])
    target.mkdir(parents=True, exist_ok=True)
    card = {key: value for key, value in persona.items() if key not in ('thumbnail_data',)}
    text = json.dumps(card, ensure_ascii=False, indent=2)
    card_path = target / CARD_FILE
    try:
        if card_path.read_text(encoding='utf-8') != text:
            card_path.write_text(text, encoding='utf-8')
    except OSError:
        card_path.write_text(text, encoding='utf-8')
    for field, filename in MIRROR_FILES:
        source = _avatar_source({field: persona.get(field)}, base_path)
        if not source:
            continue
        destination = target / filename
        try:
            if not destination.exists() or destination.stat().st_size != source.stat().st_size:
                shutil.copyfile(source, destination)
        except OSError:
            pass
    return target


def sync_all(personas, base=None):
    count = 0
    for persona in personas or []:
        try:
            if sync_persona(persona, base):
                count += 1
        except (OSError, ValueError):
            continue
    return count


def export_zip(persona, base=None, destination=None):
    """把一个角色目录（卡片＋头像＋记忆＋快照）打成 zip，返回 zip 路径。"""
    base_path = _library(base)
    folder = sync_persona(persona, base_path)
    if folder is None:
        raise ValueError('角色不存在')
    name = str(persona.get('name') or persona.get('id')).replace('/', '_').replace('\\', '_')
    target = Path(destination) if destination else folder.parent / f'{name}-角色包.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(folder.rglob('*')):
            if file.is_file():
                bundle.write(file, file.relative_to(folder).as_posix())
    return target
