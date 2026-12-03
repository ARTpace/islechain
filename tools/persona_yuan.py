"""给没设心性（yuan）的角色按职业补一版，别再让 93 条全空着。

用法：
  python tools/persona_yuan.py --dry-run   # 先看对照表
  python tools/persona_yuan.py --apply     # 写回 ability-library/personas.json

设计要点：
1. 只补空值，已有的 yuan 一律不动（幂等）。
2. 职业先看 occupation 字段，没有再看提示词；命中即停，"先具体后笼统"。
3. 四档的含义和 core/persona_runtime.py 一致：
   hanako 感受判断一起走 / butter 先感受 / ming 先推理 / kong 不写独白。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIBRARY = Path.home() / 'AppData/Roaming/islechain/ability-library'
PERSONA_FILE = LIBRARY / 'personas.json'

# 先感性、后理性、再纯执行：越靠前越先命中
YUAN_RULES = [
    (r'原画|立绘|角色设计|像素美术|材质|纹理|美术|画师|artist|illustration', 'butter'),
    (r'音频|音效|音乐|配乐|audio|sound', 'butter'),
    (r'剧情|剧本|叙事|世界观|文案|写作|编剧|story|narrative|writer', 'butter'),
    (r'动画|动效|分镜|演出|animation', 'butter'),
    (r'数值|平衡|玩法|关卡|系统|策划|计划|规划|统筹|planner|gameplay', 'ming'),
    (r'道具|模型|低模|矮模|拓扑|减面|硬表面|场景', 'ming'),
    (r'前端|后端|服务端|接口|API|架构|工程|程序|代码|Unity|Unreal|虚幻|建模|3D|engineer|developer', 'ming'),
    (r'测试|QA|审查|审核|验收|分析|数据|质量|analyst', 'ming'),
    (r'制作人|导演|总监|主管|制片|producer|director', 'ming'),
    (r'运维|部署|CI|发布|devops', 'ming'),
    (r'翻译|本地化|译者|translator|localiz', 'kong'),
    (r'实施|执行|助理|助手|工具|模板|批量|assistant', 'kong'),
]


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def _match(text: str) -> str:
    for pattern, yuan in YUAN_RULES:
        if re.search(pattern, text or '', re.I):
            return yuan
    return ''


def guess_yuan(item: dict) -> str:
    # 职业/名字优先：提示词里常提到美术、策划等别岗词，一锅端会把所有人都推成同一档
    for field in ('occupation', 'name'):
        hit = _match(str(item.get(field) or ''))
        if hit:
            return hit
    hit = _match(' '.join(str(item.get(key) or '') for key in ('description', 'prompt')))
    return hit or 'hanako'


def plan() -> list[dict]:
    import importlib
    import main  # noqa: F401  先导入 main，避免 routers.ability_packs 循环导入
    personas = getattr(importlib.import_module('routers.ability_packs'), 'personas')

    rows = []
    for item in personas(include_hidden=True):
        current = str(item.get('yuan') or '').strip()
        # material 是风格素材（如「巨构建筑横版」），不是角色，不谈心性
        if item.get('source') == 'material':
            rows.append({'id': item.get('id') or '', 'name': item.get('name') or '',
                         'occupation': '', 'current': current, 'yuan': current, 'action': 'skip'})
            continue
        rows.append({
            'id': item.get('id') or '',
            'name': item.get('name') or '',
            'occupation': item.get('occupation') or '',
            'current': current,
            'yuan': current or guess_yuan(item),
            'action': 'skip' if current else 'fill',
        })
    return rows


def apply_rows(rows: list[dict]) -> int:
    overrides = load_json(PERSONA_FILE, {})
    changed = 0
    for row in rows:
        if row['action'] != 'fill':
            continue
        entry = overrides.setdefault(row['id'], {'id': row['id']})
        entry['yuan'] = row['yuan']
        changed += 1
    PERSONA_FILE.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding='utf-8')
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        parser.print_help()
        return 2

    rows = plan()
    fill = [row for row in rows if row['action'] == 'fill']
    counts = {}
    for row in fill:
        counts[row['yuan']] = counts.get(row['yuan'], 0) + 1
    print(f"合计 {len(rows)} 条：待补 {len(fill)} · 已有 {len(rows) - len(fill)}")
    print('分布 ' + ' · '.join(f"{key} {value}" for key, value in sorted(counts.items())))

    head = fill if not args.limit else fill[: args.limit]
    for row in head:
        print(f"{row['yuan']:<8} {row['name'][:10]:<12} | {row['occupation'][:18]}")

    if args.apply:
        changed = apply_rows(rows)
        print(f'已写回 {changed} 条 → {PERSONA_FILE}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
