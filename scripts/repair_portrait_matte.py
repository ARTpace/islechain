"""清理已落盘立绘里残留的背景色碎块（发丝缝隙、手臂与身体之间的空隙）。

历史立绘的老抠图只删「与画布边缘连通」的底色，封闭小块会原样留下，
放大看就是角色身上有几块白色/浅色补丁。本脚本用 core/portrait_matte
的残留清理重跑一遍，原地覆盖（PNG），personas.json 引用不变。

用法:
    python scripts/repair_portrait_matte.py --dry-run   # 只统计
    python scripts/repair_portrait_matte.py             # 直接修（自动备份原图）
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
from core import portrait_matte  # noqa: E402

PATTERN = __import__("re").compile(r"[0-9a-f]{32}\.(?:png|jpe?g|webp)")


def thumbnails_dir() -> Path:
    return Path(main.ability_library_dir()) / "thumbnails"


def main_flow():
    parser = argparse.ArgumentParser(description="清理立绘残留背景色")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写文件")
    parser.add_argument("--backup-dir", default="", help="备份目录，默认 artifacts/portraits-<时间>")
    args = parser.parse_args()

    files = sorted(p for p in thumbnails_dir().glob("*") if PATTERN.fullmatch(p.name))
    if not files:
        print("没有找到立绘文件")
        return
    backup = Path(args.backup_dir) if args.backup_dir else (
        ROOT / "artifacts" / f"portraits-matte-backup-{time.strftime('%Y%m%d-%H%M%S')}")
    print(f"共 {len(files)} 张，备份到 {backup}")
    if not args.dry_run:
        backup.mkdir(parents=True, exist_ok=True)

    changed = 0
    for path in files:
        if args.dry_run:
            continue
        shutil.copy2(path, backup / path.name)
        before = path.read_bytes()
        portrait_matte.refine_file(path)
        if path.read_bytes() != before:
            changed += 1
            print("  已清理", path.name)
    print(f"完成：{changed}/{len(files)} 张有改动")


if __name__ == "__main__":
    main_flow()
