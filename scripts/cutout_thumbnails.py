"""把人设库 thumbnails 目录里已落盘的立绘批量抠成透明背景。

后端新生成的立绘会在落盘时自动抠背景；本脚本用于回填历史已生成的实底图。
同名覆盖为 PNG，personas.json 里的引用路径保持不变。

用法:
    python scripts/cutout_thumbnails.py            # 处理全部
    python scripts/cutout_thumbnails.py --dry-run  # 只列出不处理
"""
import argparse
import importlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
ability_packs = importlib.import_module("routers.ability_packs")  # noqa: E402


def main_async_flow():
    parser = argparse.ArgumentParser(description="批量抠除人设立绘背景")
    parser.add_argument("--dry-run", action="store_true", help="只列出待处理文件")
    args = parser.parse_args()

    thumb_dir = ability_packs._library_dir() / "thumbnails"
    files = [f for f in thumb_dir.iterdir() if f.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}]
    print(f"待处理 {len(files)} 张")
    ok, failed = 0, []
    for f in files:
        try:
            if args.dry_run:
                print("  [dry-run]", f.name)
                continue
            with tempfile.NamedTemporaryFile(suffix='.png', delete=False, dir=thumb_dir) as tmp:
                tmp_path = Path(tmp.name)
            ability_packs._cutout_background(f, tmp_path)
            # 统一替换为 .png，更新 JSON 引用由调用目录保持同名时处理；这里同名覆盖
            if f.suffix.lower() != '.png':
                f.unlink()
                f = f.with_suffix('.png')
            tmp_path.replace(f)
            ok += 1
            print("  已抠除", f.name)
        except Exception as exc:  # 单张失败不中断
            failed.append((f.name, str(exc)))
            print("  失败", f.name, exc)

    print(f"\n完成 {ok} 张，失败 {len(failed)} 张")
    for name, err in failed:
        print(f"  - {name}: {err}")


if __name__ == "__main__":
    main_async_flow()
