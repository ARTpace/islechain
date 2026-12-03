"""把已有的人设立绘重新贴到统一画布上（不重新生成、不花额度）。

用途：`core/sprite_frame.py` 的身高档位改过之后，老图还停在旧比例，
在卡片里会一大一小。这个脚本只做几何处理：裁到内容 → 按档位缩放 → 贴到基线。

    python scripts/reframe_persona_thumbnails.py --dry-run
    python scripts/reframe_persona_thumbnails.py
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
import importlib  # noqa: E402

ability_packs = importlib.import_module("routers.ability_packs")
from core.persona_look import normalize_look  # noqa: E402
from core.persona_template import apply_role  # noqa: E402
from core.sprite_frame import normalize  # noqa: E402
from PIL import Image  # noqa: E402


def thumbnails_dir() -> Path:
    return ability_packs._library_dir() / "thumbnails"


def main_cli() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    personas = json.loads(ability_packs._persona_file().read_text(encoding="utf-8"))
    rows = [item for item in personas.values() if item.get("thumbnail")]
    done, missing = 0, []
    for item in rows:
        name = item["thumbnail"].rsplit("/", 1)[-1]
        path = thumbnails_dir() / name
        if not path.is_file():
            missing.append(name)
            continue
        look = apply_role(normalize_look(item.get("look"),
                                         item.get("id") or item.get("name") or "persona"), item)
        tier = look.get("height") or "mid"
        if args.dry_run:
            print(f"[{tier:5s}] {item.get('name')}  {name}")
            continue
        with Image.open(path) as opened:
            image = opened.convert("RGBA")
        box = image.getbbox()
        if box:
            image = image.crop(box)
        framed = normalize(image, tier)
        framed.thumbnail((512, 768), Image.Resampling.LANCZOS)
        framed.save(path, "PNG")
        done += 1
        print(f"重新排版 {item.get('name')} ({tier})")

    print(f"\n完成 {done} 张，缺失文件 {len(missing)} 个")
    for name in missing:
        print("  缺失:", name)


if __name__ == "__main__":
    main_cli()
