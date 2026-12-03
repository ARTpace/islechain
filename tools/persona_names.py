"""把「人设」里的职业从名字里拆出来：name 只留真名，职业写进 occupation。

用法：
  python tools/persona_names.py --dry-run      # 只打印对照表，不动库
  python tools/persona_names.py --apply        # 写回 ability-library/personas.json
  python tools/persona_names.py --apply --with-gallery   # 顺带更新角色图库 index.json 的显示名

设计要点：
1. 判定「现在的 name 是职业还是人名」。职业特征：以 师/员/策划/总监/设计师… 结尾，
   或者带 ASCII 职位词（Specialist / Director / Engineer…）。
2. 是职业 → 原名搬进 occupation，再按 id 哈希稳定生成一个真名（同一 id 每次跑都一样）。
3. 已经是人名（如 Anima）→ 名字保留，职业从提示词里用关键词表推。
4. 幂等：已经有 occupation 的条目直接跳过，重复跑不会改第二次。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIBRARY = Path.home() / 'AppData/Roaming/islechain/ability-library'
PERSONA_FILE = LIBRARY / 'personas.json'
GALLERY_INDEX = LIBRARY / 'gallery/index.json'

# 职业特征：中文职位后缀 / ASCII 职位词
JOB_TAIL = re.compile(
    r'(师|员|家|手|顾问|策划|总监|经理|工程师|设计师|画师|编剧|导演|主管|专员|助理|助手|'
    r'专家|组长|制作人|架构师|研究员|分析师|开发者|程序员|运营|主持人|讲师|规划|实施|设计|美术|'
    r'测试|翻译|校对|统筹|指导|编辑|文案|绘图|建模|渲染|合成|审核|审查)$'
)
JOB_ASCII = re.compile(
    r'\b(specialist|director|engineer|designer|manager|artist|programmer|analyst|'
    r'planner|writer|editor|producer|lead|devops|programmer|architect)\b', re.I)

# 从提示词推职业：先具体后笼统，命中即停
OCCUPATION_RULES = [
    (r'玩法|关卡|gameplay|核心循环', '玩法系统策划'),
    (r'数值|平衡|balance', '数值策划'),
    (r'剧情|剧本|叙事|narrative|story', '剧情策划'),
    (r'像素|pixel', '像素美术师'),
    (r'原画|立绘|角色设计|illustration', '角色原画师'),
    (r'UV|图集|atlas', 'UV 与图集美术师'),
    (r'材质|纹理|texture', '材质美术师'),
    (r'3D|建模|modeling|blender', '3D 建模师'),
    (r'Unity', 'Unity 场景实施师'),
    (r'Unreal|虚幻|UE\d?', '虚幻场景实施师'),
    (r'\bUI\b|界面|交互', 'UI 设计师'),
    (r'音效|音频|audio|音乐', '音频设计师'),
    (r'翻译|本地化|localiz|translate', '本地化译者'),
    (r'测试|QA|回归', '测试工程师'),
    (r'运维|部署|CI|发布', '运维工程师'),
    (r'后端|API|接口|服务端', '后端工程师'),
    (r'前端|网页|Web|HTML|CSS', '前端工程师'),
    (r'数据|分析|报表|统计', '数据分析师'),
    (r'提示词|prompt', '提示词工程师'),
    (r'审查|审核|评估|验收', '质量审查员'),
]

# 名字池：姓 + 名，按性别取；够用即可，重名靠哈希再摇一次
SURNAMES = ['沈', '陆', '顾', '温', '江', '裴', '谢', '许', '岑', '闻', '商', '黎', '韩', '秦', '叶', '程', '宋', '白']
GIVEN_FEMALE = ['婉', '清', '语', '澜', '沁', '岚', '茉', '晴', '棠', '知微', '昭', '暮', '洛', '萱', '宁', '栩']
GIVEN_MALE = ['舟', '砚', '野', '衡', '屿', '川', '执', '岳', '临', '烬', '既白', '决', '序', '彦', '珩', '晏']
GIVEN_NEUTRAL = ['行', '一', '言', '书', '声', '止', '默', '青', '和', '迟']


def stable_index(seed: str, size: int, salt: int = 0) -> int:
    digest = hashlib.sha256(f'{seed}#{salt}'.encode('utf-8')).hexdigest()
    return int(digest[:8], 16) % max(1, size)


def looks_like_job(name: str) -> bool:
    text = (name or '').strip()
    if not text:
        return True
    if JOB_ASCII.search(text):
        return True
    return bool(JOB_TAIL.search(text))


def occupation_from_prompt(prompt: str, description: str = '') -> str:
    haystack = f'{description}\n{prompt or ""}'
    for pattern, occupation in OCCUPATION_RULES:
        if re.search(pattern, haystack, re.I):
            return occupation
    return '角色扮演者'


def make_name(persona_id: str, gender: str, used: set[str]) -> str:
    female = str(gender or '').lower() in ('female', 'f', '女')
    male = str(gender or '').lower() in ('male', 'm', '男')
    pool = GIVEN_FEMALE if female else GIVEN_MALE if male else GIVEN_NEUTRAL
    for salt in range(0, 60):
        surname = SURNAMES[stable_index(persona_id, len(SURNAMES), salt)]
        given = pool[stable_index(persona_id, len(pool), salt + 97)]
        candidate = surname + given
        if candidate not in used:
            used.add(candidate)
            return candidate
    fallback = '无名' + str(stable_index(persona_id, 99))
    used.add(fallback)
    return fallback


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def gallery_genders() -> dict[str, str]:
    rows = load_json(GALLERY_INDEX, [])
    return {row.get('id'): row.get('gender', '') for row in rows if isinstance(row, dict)}


def plan(dry_run: bool) -> list[dict]:
    # 先 import main 再取模块：routers.ability_packs 里有 `import main`，直接导入会循环。
    import importlib
    import main  # noqa: F401
    personas = getattr(importlib.import_module('routers.ability_packs'), 'personas')

    overrides = load_json(PERSONA_FILE, {})
    genders = gallery_genders()
    used: set[str] = set()
    result = []

    for item in personas(include_hidden=True):
        pid = item.get('id') or ''
        current = str(item.get('name') or '').strip()
        row = {'id': pid, 'old': current, 'name': current, 'occupation': item.get('occupation', ''),
               'action': 'skip'}

        if row['occupation']:
            used.add(row['name'])
            result.append(row)
            continue

        # 只有真正的「角色」才改名：game / studio / custom。
        # chat（提示词预设，如 Anima、摄影）和 material（风格素材，如 巨构建筑横版）里的名字是
        # 主题名而不是岗位，硬套人名反而更乱。
        if item.get('source') not in ('game', 'studio', 'custom'):
            row['action'] = 'not-a-person'
            used.add(row['name'])
            result.append(row)
            continue

        if looks_like_job(current):
            row['occupation'] = current or occupation_from_prompt(item.get('prompt', ''), item.get('description', ''))
            row['name'] = make_name(pid, genders.get(pid, ''), used)
            row['action'] = 'rename'
        else:
            row['occupation'] = occupation_from_prompt(item.get('prompt', ''), item.get('description', ''))
            used.add(row['name'])
            row['action'] = 'occupation-only'
        result.append(row)
    return result


def apply_rows(rows: list[dict], with_gallery: bool) -> int:
    overrides = load_json(PERSONA_FILE, {})
    changed = 0
    for row in rows:
        if row['action'] in ('skip', 'not-a-person'):
            continue
        entry = overrides.setdefault(row['id'], {'id': row['id']})
        entry.setdefault('former_name', row['old'])
        entry['name'] = row['name']
        entry['occupation'] = row['occupation']
        changed += 1
    PERSONA_FILE.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding='utf-8')

    if with_gallery:
        gallery = load_json(GALLERY_INDEX, [])
        by_id = {row['id']: row for row in rows if row['action'] != 'skip'}
        for item in gallery:
            row = by_id.get(item.get('id'))
            if not row:
                continue
            item['former_name'] = item.get('former_name') or item.get('name', '')
            item['name'] = row['name']
            item['occupation'] = row['occupation']
        GALLERY_INDEX.write_text(json.dumps(gallery, ensure_ascii=False, indent=2), encoding='utf-8')
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='只打印对照表')
    parser.add_argument('--apply', action='store_true', help='写回 personas.json')
    parser.add_argument('--with-gallery', action='store_true', help='同时更新角色图库 index.json')
    parser.add_argument('--limit', type=int, default=0, help='只打印前 N 条')
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        parser.print_help()
        return 2

    rows = plan(args.dry_run)
    rename = [row for row in rows if row['action'] == 'rename']
    only_job = [row for row in rows if row['action'] == 'occupation-only']
    skip = [row for row in rows if row['action'] in ('skip', 'not-a-person')]
    print(f'合计 {len(rows)} 条：待改名 {len(rename)} · 只补职业 {len(only_job)} · 跳过 {len(skip)}')

    head = [row for row in rows if row['action'] != 'not-a-person']
    head = head if not args.limit else head[: args.limit]
    for row in head:
        print(f"{row['action']:<16} {row['old'][:22]:<24} → {row['name']:<8} | {row['occupation']}")

    if args.apply:
        changed = apply_rows(rows, args.with_gallery)
        print(f'已写回 {changed} 条 → {PERSONA_FILE}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
