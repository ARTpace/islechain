"""一次性把立绘收进唯一位置，并把头像缩略图补齐。

背景：立绘曾经存三份——项目里的 artifacts/character-library/characters（512×768 归一化版）、
用户数据里的 ability-library/thumbnails（768×1152 原版）、生成原图在 output/。
现在只认 ability-library/thumbnails/ 这一份：

1. 用图库里那张归一化好的 512×768 覆盖主图（构图统一、体积更小），旧主图先备份到临时目录；
2. 生成 160×240 头像到 thumbnails/avatars/；
3. 重建 gallery/ 元数据（index.json / library-data.js / contact-sheet.png）；
4. 把 avatar 字段写回 personas.json（先备份）。

用法：
    python scripts/unify_portrait_storage.py --dry-run
    python scripts/unify_portrait_storage.py
"""
import argparse
import importlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
ability_packs = importlib.import_module("routers.ability_packs")  # noqa: E402
from core import portrait_library  # noqa: E402
from PIL import Image  # noqa: E402

OLD_LIBRARY = ROOT / "artifacts" / "character-library"


def old_records() -> dict:
    path = OLD_LIBRARY / "index.json"
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {row["id"]: row for row in rows if row.get("id")}


def folder_size(path: Path) -> int:
    if not path.is_dir():
        return 0
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def run(args):
    library_root = ability_packs._library_dir()
    thumbs = portrait_library.thumbnails_dir(library_root)
    personas = list(ability_packs.personas(include_hidden=True))
    by_id = {item["id"]: item for item in personas}
    legacy = old_records()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = Path(tempfile.gettempdir()) / f"islechain-portraits-backup-{stamp}"

    before = folder_size(thumbs)
    replaced, missing = [], []
    for identifier, row in legacy.items():
        item = by_id.get(identifier)
        source = OLD_LIBRARY / str(row.get("file") or "")
        if not item or not source.is_file():
            missing.append(identifier)
            continue
        master = portrait_library.master_name(item)
        if not master:
            missing.append(identifier)
            continue
        target = thumbs / master
        if target.is_file():
            keep = backup / "thumbnails" / master
            keep.parent.mkdir(parents=True, exist_ok=True)
            if not args.dry_run and not keep.exists():
                shutil.copy2(target, keep)
        if args.dry_run:
            replaced.append((identifier, master))
            continue
        with Image.open(source) as opened:
            art = opened.convert("RGBA")
        art.save(target, "PNG", optimize=True)
        replaced.append((identifier, master))

    if args.dry_run:
        print(f"将替换主图 {len(replaced)} 张，缺源 {len(missing)} 个")
        return

    records = portrait_library.build(personas, library_root)
    avatar_of = {row["id"]: row["avatar"] for row in records}

    backup_file = OLD_LIBRARY.parent / f"personas-backup-{stamp}.json"
    persona_file = ability_packs._persona_file()
    backup_file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(persona_file, backup_file)

    overrides = ability_packs._persona_overrides()
    touched = 0
    for identifier, avatar in avatar_of.items():
        item = by_id.get(identifier) or {}
        if not avatar:
            continue
        records_now = overrides.get(identifier) or item
        if records_now.get("avatar") == avatar:
            continue
        overrides[identifier] = {**records_now, "avatar": avatar, "avatar_style": "portrait"}
        touched += 1
    main.atomic_write_json(persona_file, overrides, ensure_ascii=False, indent=2)

    after = folder_size(thumbs)
    print(f"替换主图 {len(replaced)} 张，缺源 {len(missing)} 个")
    print(f"头像 + 元数据 {len(records)} 条；personas.json 更新 {touched} 条（备份 {backup_file.name}）")
    print(f"旧主图备份在 {backup}")
    print(f"thumbnails 体积 {before / 1024 / 1024:.1f} MB -> {after / 1024 / 1024:.1f} MB")
    print(f"图库元数据 -> {portrait_library.gallery_dir(library_root)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="统一立绘存储 + 生成头像缩略图")
    parser.add_argument("--dry-run", action="store_true")
    run(parser.parse_args())
