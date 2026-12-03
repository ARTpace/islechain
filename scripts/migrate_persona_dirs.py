"""把角色目录从 sha256(id) 迁成可读名：顾临 → gu-lin，Anima → anima。

一次性迁移 + 以后可重复跑（已迁的会跳过）。用法：

    python scripts/migrate_persona_dirs.py           # 真实库
    python scripts/migrate_persona_dirs.py --root D:\\tmp\\lib

迁移只做「搬」：memory/、revisions/、card.json、avatar.png 原样进新目录，
旧空目录删掉；名字撞车时在目录名后加 id 的 6 位短哈希。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import persona_package  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default=None, help='ability-library 根')
    args = parser.parse_args()

    base = Path(args.root) if args.root else persona_package._library()
    cards_path = base / 'personas.json'
    cards = json.loads(cards_path.read_text(encoding='utf-8'))
    moved = skipped = failed = 0
    for pid, card in cards.items():
        persona = dict(card or {})
        persona.setdefault('id', pid)
        try:
            folder = persona_package.sync_persona(persona, base)
        except (OSError, ValueError) as error:
            failed += 1
            print(f'  跳过 {pid}: {error}')
            continue
        if folder and folder.name != pid and len(folder.name) == 64:
            skipped += 1
        else:
            moved += 1
            print(f'  {pid} -> {folder.name}')
    print(f'完成：{moved} 个可读目录，{skipped} 个仍是哈希名，{failed} 个失败')
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
