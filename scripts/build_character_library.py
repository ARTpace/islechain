"""重建角色图库的元数据与头像缩略图（立绘本体不再复制）。

立绘唯一一份在 <用户数据根>/ability-library/thumbnails/，本脚本只做派生：
    thumbnails/avatars/<id>.png   160×240 头像
    gallery/index.json            图库数据
    gallery/library-data.js       图库页面数据
    gallery/contact-sheet.png     总览拼图

用法：
    python scripts/build_character_library.py
    python scripts/build_character_library.py --no-sheet
"""
import argparse
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
ability_packs = importlib.import_module("routers.ability_packs")  # noqa: E402
from core import portrait_library  # noqa: E402


def sync_personas(records) -> int:
    """把 avatar（160×240）和 head（160×160 头像）写回 personas.json。

    只补图片字段，不动 avatar_style —— 用户选了像素就继续用像素。
    """
    overrides = ability_packs._persona_overrides()
    rows = {item["id"]: item for item in ability_packs.personas(include_hidden=True)}
    touched = 0
    for row in records:
        identifier = row.get("id")
        base = overrides.get(identifier) or rows.get(identifier)
        if not base or not row.get("avatar"):
            continue
        head = "/character-library/media/heads/" + portrait_library.avatar_name(identifier)
        if base.get("avatar") == row["avatar"] and base.get("head") == head:
            continue
        overrides[identifier] = {**base, "avatar": row["avatar"], "head": head}
        touched += 1
    if touched:
        main.atomic_write_json(ability_packs._persona_file(), overrides, ensure_ascii=False, indent=2)
    return touched


def main_run(make_sheet: bool = True, write_personas: bool = False) -> None:
    library_root = ability_packs._library_dir()
    rows = list(ability_packs.personas(include_hidden=True))
    records = portrait_library.build(rows, library_root, make_sheets=make_sheet)
    gallery = portrait_library.gallery_dir(library_root)
    avatars = list(portrait_library.avatars_dir(library_root).glob("*.png"))
    size = sum(item.stat().st_size for item in avatars) / 1024 / 1024
    print(f"图库 {len(records)} 个角色，头像 {len(avatars)} 张（{size:.1f} MB）-> {gallery}")
    if write_personas:
        print(f"personas.json 同步 {sync_personas(records)} 条（avatar / head）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-sheet", action="store_true", help="跳过总览拼图，快一点")
    parser.add_argument("--sync-personas", action="store_true", help="把 avatar/head 字段写回 personas.json")
    args = parser.parse_args()
    main_run(not args.no_sheet, args.sync_personas)
