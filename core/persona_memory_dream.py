"""角色记忆整理（dream）：照 openhanako 的做法，文件即真相、整理即整篇重写。

不分字面相似度，直接让模型判语义关系——同义重复（same_meaning）、一方包含另一方（subsumes）、
被新状态取代（obsolete）。合并/遗忘的条目从 facts.md 里物理删除，不留 enabled=false 的灰条；
删前整份存快照，撤销＝整份换回。整理后跑一次独立复核，复核不过就整轮作废、不落盘。
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path

MAX_UNIT_CHARS = 240
MAX_REVISIONS = 20
MIN_AUTO_ENTRIES = 10
RELATIONS = ('distinct', 'same_meaning', 'subsumes')
RELATION_ALIASES = {
    'merge': 'same_meaning', 'same': 'same_meaning', 'duplicate': 'same_meaning', 'equal': 'same_meaning',
    '同义': 'same_meaning', '重复': 'same_meaning', '合并': 'same_meaning', 'same-meaning': 'same_meaning',
    'subsume': 'subsumes', 'include': 'subsumes', 'contains': 'subsumes', 'subset': 'subsumes',
    '包含': 'subsumes', '涵盖': 'subsumes',
    'keep': 'distinct', 'retain': 'distinct', 'independent': 'distinct', 'separate': 'distinct',
    'conflict': 'distinct', '不同': 'distinct', '独立': 'distinct', '保留': 'distinct', 'conflicting': 'distinct',
}
FORGET_REASONS = ('obsolete', 'transient', 'noise')
REASON_ALIASES = {
    'replaced': 'obsolete', 'outdated': 'obsolete', 'superseded': 'obsolete', '过时': 'obsolete',
    '被取代': 'obsolete', '旧值': 'obsolete', '重复': 'obsolete',
    'one_time': 'transient', 'oneoff': 'transient', 'temporary': 'transient', '一次性': 'transient',
    '已完成': 'transient', 'done': 'transient',
    'tool_noise': 'noise', '噪音': 'noise', '工具输出': 'noise', 'error': 'noise', 'path': 'noise',
}
PROTECTED_KINDS = ('ban',)
REASON_NAMES = {'obsolete': '已被新状态取代', 'transient': '一次性流水账', 'noise': '工具噪音'}

DREAM_PROMPT = (
    '你是角色长期记忆整理器。输入是一份当前生效的记忆清单，每行以「- id ｜」开头，后面是正文。'
    '你整理的结果会直接覆盖这份清单：合并后只留一条，其余和被遗忘的条目会从文件里删掉（快照留底）。'
    '你只能做下面四件事，其余一律原样保留：\n'
    '1) same_meaning：两条以上在说同一件事，只是措辞不同（例如「用户叫宇良」和「用户现用名：煜亮」'
    '这类换说法、同一偏好的两种描述）→ 合并成一条。\n'
    '2) subsumes：其中一条完整包含其余条的全部有效信息 → 合成一条，不丢信息。\n'
    '3) forget/obsolete：同一份清单里有明确更新的状态取代了旧值（旧尺寸、旧称呼、旧结论）。\n'
    '4) forget/transient 或 noise：明确是已完成的一次性执行步骤、工具输出、报错、路径、临时排期。\n'
    '硬规则：\n'
    '- 仅仅相关、同主题、同项目、时间相近，或者两条互相矛盾但看不出哪个更新的，各自 distinct，不许合并。\n'
    '- 身份、稳定偏好、边界、健康信息、未完成事项，任何情况下都不许忘。\n'
    '- 合并后的正文只能是原文已有信息的重组，不许加原文没有的事实、时间、评价。\n'
    '- 合并前先看每条还带了什么别的信息（角色身份、职责、偏好细节）；带别的信息又写不进合并结果，就不要合并它。\n'
    '- 每条 id 必须出现且只出现一次（合并组里可以出现多个）。清单里没有的 id 一律不许出现。\n'
    '- 核对每条的主语：把用户的信息写成「我叫…」「我的喜好…」的，合并时改回「用户…」；反过来把角色自己的属性写成「用户…」的，也要改回角色自己。只改主语，不加新事实。\n'
    '- 合并正文是单行纯文本，不超过 240 字，不带 Markdown 符号和换行。\n'
    '只输出 JSON：\n'
    '{"groups":[{"ids":["id1"],"relation":"distinct"},'
    '{"ids":["id2","id3"],"relation":"same_meaning","text":"合并后的一句话","keep":"id2"}],'
    '"forget":[{"ids":["id4"],"reason":"obsolete"}]}\n'
    '没有要合并或遗忘的就全部 distinct、forget 留空。'
)

VERIFY_PROMPT = (
    '你是记忆整理的独立复核器，只核验不改写。核对三件事：\n'
    '1) 合并组是不是真的同义或包含关系，有没有把仅仅相关、不同、互相矛盾的事实硬合在一起；\n'
    '2) 合并后的正文有没有加入原文没有的信息，或者丢掉了某一来源的独有内容；\n'
    '3) 遗忘项是不是严格属于「被新状态取代 / 一次性流水账 / 工具噪音」，有没有误删身份、偏好、边界、未完成事项。\n'
    '只输出 JSON：{"ok":true或false,"issues":["具体问题"]}。没有问题时 ok 为 true、issues 为空数组。\n'
    '注意：整理计划没列出、但原始记忆里存在的条目，就是原样保留，不算丢失；不要把它们当成被删除。'
)


class DreamRejected(ValueError):
    """模型输出或复核没通过，这一轮不写存储。"""


def revision_dir(path):
    return Path(path).parent / 'revisions'


def facts_file(path):
    from core.persona_facts import facts_path

    return facts_path(Path(path))


def state_path(path):
    return Path(path).parent / 'dream.json'


def read_dream_state(path):
    file = state_path(path)
    try:
        data = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_dream_state(path, state):
    from core.json_store import atomic_write_json

    atomic_write_json(state_path(path), state, ensure_ascii=False)


def live_entries(entries):
    return {key: item for key, item in entries.items()
            if isinstance(item, dict) and item.get('enabled', True)
            and str(item.get('text') or '').strip()}


def is_protected(item):
    return bool(item.get('pinned')) or (item.get('kind') in PROTECTED_KINDS)


def build_payload(entries):
    rows = []
    for key, item in live_entries(entries).items():
        if is_protected(item):
            continue
        track = item.get('track') or 'profile'
        kind = item.get('kind') or ''
        label = f'{track}/{kind}' if kind else track
        rows.append(f'- {key} ｜{label}｜ {str(item.get("text") or "").strip()}')
    return '\n'.join(rows)


def _balanced_object(text, start):
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return ''


def _extract_json(raw):
    text = str(raw or '').strip()
    match = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    if match:
        text = match.group(1).strip()
    start = text.find('{')
    if start < 0:
        raise DreamRejected('整理结果不是 JSON')
    candidate = _balanced_object(text, start) or text[start:]
    for attempt in (candidate, re.sub(r',\s*([}\]])', r'\1', candidate)):
        try:
            data = json.loads(attempt)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise DreamRejected('整理结果 JSON 解析失败')


def _clean_text(value):
    text = re.sub(r'\s+', ' ', str(value or '')).strip().lstrip('-*+ ').strip()
    if not text:
        raise DreamRejected('合并结果缺少正文')
    if len(text) > MAX_UNIT_CHARS:
        raise DreamRejected(f'合并结果超过 {MAX_UNIT_CHARS} 字')
    return text


def parse_plan(raw, entries):
    """把模型输出校验成可执行的计划；任何格式问题都整轮拒绝。"""
    data = _extract_json(raw)
    candidates = {key for key, item in live_entries(entries).items() if not is_protected(item)}
    seen = set()
    groups = []
    forget = []

    rows = data.get('groups')
    if not isinstance(rows, list):
        raise DreamRejected('整理结果缺少 groups')
    for row in rows:
        if not isinstance(row, dict):
            raise DreamRejected('分组格式无效')
        ids = list(dict.fromkeys(str(item).strip() for item in (row.get('ids') or []) if str(item).strip()))
        if not ids:
            raise DreamRejected('分组没有 id')
        for key in list(ids):
            if key in candidates:
                continue
            if key in entries:
                # 已停用的历史条目不再参与整理，直接忽略
                ids.remove(key)
                continue
            raise DreamRejected(f'分组引用了清单里没有的 id：{key}')
        if not ids:
            continue
        ids = [key for key in ids if key not in seen]
        if not ids:
            continue
        relation = str(row.get('relation') or 'distinct').strip().casefold()
        relation = RELATION_ALIASES.get(relation, relation)
        if relation not in RELATIONS:
            # 关系词认不出来时按「不动」处理：各自独立保留，绝不误合并
            relation = 'distinct'
        # 模型把一条当成 distinct 却给了多个 id：按各自独立处理，不动正文
        if relation != 'distinct' and len(ids) < 2:
            relation = 'distinct'
        if relation == 'distinct':
            for key in ids:
                seen.add(key)
                groups.append({'ids': [key], 'relation': 'distinct'})
            continue
        for key in ids:
            seen.add(key)
        group = {'ids': ids, 'relation': relation, 'text': _clean_text(row.get('text'))}
        keep = str(row.get('keep') or '').strip()
        group['keep'] = keep if keep in ids and entries[keep].get('enabled', True) else _oldest(ids, entries)
        groups.append(group)

    rows = data.get('forget') or []
    if not isinstance(rows, list):
        raise DreamRejected('忘记项格式无效')
    for row in rows:
        if not isinstance(row, dict):
            raise DreamRejected('忘记项格式无效')
        ids = [str(item).strip() for item in (row.get('ids') or []) if str(item).strip()]
        reason = str(row.get('reason') or '').strip().casefold()
        reason = REASON_ALIASES.get(reason, reason)
        if not ids or reason not in FORGET_REASONS:
            # 理由认不出来就保留这条记忆，不做删除
            continue
        for key in list(ids):
            if key in candidates:
                continue
            if key in entries:
                ids.remove(key)
                continue
            raise DreamRejected(f'忘记项引用了清单里没有的 id：{key}')
        ids = list(dict.fromkeys(key for key in ids if key not in seen))
        if not ids:
            continue
        seen.update(ids)
        forget.append({'ids': ids, 'reason': reason})

    missing = sorted(candidates - seen)
    # 模型漏掉的条目一律原样保留（证据不足就不动），不算整理失败
    for key in missing:
        groups.append({'ids': [key], 'relation': 'distinct'})
    return {'groups': groups, 'forget': forget, 'auto_kept': missing}


def _oldest(ids, entries):
    """合并落点优先选还启用的那一条，其次才是最早的（停用的条目合并进来要复活）。"""
    def stamp(key):
        item = entries.get(key) or {}
        return (0 if item.get('enabled', True) else 1, str(item.get('created_at') or '9999'))
    return sorted(ids, key=stamp)[0]


def plan_changes(plan):
    merged = sum(len(group['ids']) - 1 for group in plan['groups'] if group['relation'] != 'distinct')
    forgotten = sum(len(row['ids']) for row in plan['forget'])
    return merged + forgotten


def describe_plan(plan, entries):
    lines = []
    for group in plan['groups']:
        if group['relation'] == 'distinct':
            continue
        before = ' / '.join(str((entries.get(key) or {}).get('text') or '')[:40] for key in group['ids'])
        lines.append({'kind': group['relation'], 'before': before, 'after': group['text']})
    for row in plan['forget']:
        for key in row['ids']:
            lines.append({'kind': 'forget', 'reason': row['reason'],
                          'before': str((entries.get(key) or {}).get('text') or '')[:80]})
    return lines


def build_verify_payload(entries, plan):
    chunks = ['## 原始记忆']
    for key, item in live_entries(entries).items():
        if is_protected(item):
            continue
        chunks.append(f'- {key} ｜{str(item.get("text") or "").strip()}')
    chunks.append('')
    chunks.append('## 整理计划（未列出的条目原样保留，不算丢弃）')
    for group in plan['groups']:
        if group['relation'] == 'distinct':
            continue
        chunks.append(f'- {group["relation"]}：{" + ".join(group["ids"])} → {group["text"]}')
    for row in plan['forget']:
        chunks.append(f'- 忘记 {",".join(row["ids"])}，理由 {row["reason"]}')
    kept = [group['ids'][0] for group in plan['groups'] if group['relation'] == 'distinct']
    if kept:
        chunks.append('')
        chunks.append('## 明确保留（distinct，不动）')
        for key in kept:
            chunks.append(f'- {key} ｜{str((entries.get(key) or {}).get("text") or "").strip()}')
    return '\n'.join(chunks)


def verify_issues(raw):
    """返回复核意见列表；空列表表示通过。"""
    data = _extract_json(raw)
    if data.get('ok') is True:
        return []
    return [str(item) for item in (data.get('issues') or []) if str(item).strip()] or ['模型判定整理有误']


def verify_plan(raw):
    issues = verify_issues(raw)
    if issues:
        raise DreamRejected('复核未通过：' + '；'.join(issues[:3]))


def relax_plan(plan, issues):
    """复核点名了哪几条，就把涉及它们的分组合并降级成各自保留，其余改动照常执行。"""
    mentioned = {key for group in plan['groups'] for key in group['ids']
                 if any(key in text for text in issues)}
    relaxed = []
    for group in plan['groups']:
        if group['relation'] != 'distinct' and mentioned & set(group['ids']):
            relaxed.append({'ids': list(group['ids']), 'relation': 'distinct'})
            continue
        relaxed.append(group)
    dropped = [key for row in plan['forget'] for key in row['ids'] if key in mentioned]
    forget = [row for row in plan['forget'] if not set(row['ids']) & mentioned]
    return {'groups': relaxed, 'forget': forget, 'relaxed': sorted(mentioned), 'kept_forget': dropped}


def apply_plan(entries, plan, *, now=None):
    """就地应用计划：合并留一条改正文、其余物理删除；遗忘的物理删除。

    照 openhanako 的做法，记忆文件里只留真正生效的条目，不留 enabled=false 的灰条。
    删除前的完整清单已经存进 revision，撤销时整份换回。
    """
    now = now or datetime.now()
    stamp = now.isoformat(timespec='seconds')
    merged = forgotten = purged = 0
    changes = []
    for group in plan['groups']:
        if group['relation'] == 'distinct':
            continue
        keep = group['keep']
        target = entries[keep]
        before = [str(entries[key].get('text') or '') for key in group['ids']]
        target['text'] = group['text']
        target['enabled'] = True
        if target.get('track') == 'work':
            target['value'] = group['text'][:240]
        target['updated_at'] = stamp
        target.pop('merged_from', None)   # 合并前的原文只留在快照里，文件保持干净
        for key in group['ids']:
            if key == keep:
                continue
            entries.pop(key, None)
            merged += 1
        changes.append({'kind': group['relation'], 'kept': keep, 'ids': group['ids'], 'text': group['text']})
    for row in plan['forget']:
        for key in row['ids']:
            if entries.pop(key, None) is None:
                continue
            forgotten += 1
            changes.append({'kind': 'forget', 'kept': '', 'ids': [key], 'text': '', 'reason': row['reason']})
    # 以前软删除留下的灰条一并清掉，文件里只留能用的记忆
    for key in [key for key, item in entries.items()
                if isinstance(item, dict) and not item.get('enabled', True)]:
        entries.pop(key, None)
        purged += 1
    return {'merged': merged, 'forgotten': forgotten, 'purged': purged, 'changes': changes}


def save_revision(path, *, before, plan, report, trigger):
    from core.json_store import atomic_write_json

    folder = revision_dir(path)
    folder.mkdir(parents=True, exist_ok=True)
    revision_id = datetime.now().strftime('%Y%m%d-%H%M%S')
    payload = {'id': revision_id, 'at': datetime.now().isoformat(timespec='seconds'),
               'trigger': trigger, 'before': before, 'plan': plan, 'report': report}
    atomic_write_json(folder / f'{revision_id}.json', payload, ensure_ascii=False)
    for old in sorted(folder.glob('*.json'))[:-MAX_REVISIONS]:
        try:
            old.unlink()
        except OSError:
            pass
    return revision_id


def list_revisions(path, limit=8):
    folder = revision_dir(path)
    rows = []
    for file in sorted(folder.glob('*.json'), reverse=True)[:limit]:
        try:
            data = json.loads(file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        report = data.get('report') or {}
        rows.append({'id': data.get('id') or file.stem, 'at': data.get('at') or '',
                     'trigger': data.get('trigger') or 'manual',
                     'merged': report.get('merged', 0), 'forgotten': report.get('forgotten', 0),
                     'before_count': report.get('before_count', 0)})
    return rows


def read_revision(path, revision_id):
    file = revision_dir(path) / f'{revision_id}.json'
    try:
        data = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise DreamRejected('找不到这次整理快照') from exc
    if not isinstance(data.get('before'), dict):
        raise DreamRejected('整理快照已损坏')
    return data


async def dream_memory(path, *, call, trigger='manual', now=None, verify=True):
    """跑一轮整理。call(system, payload) -> 文本；不通过就抛 DreamRejected，不写存储。"""
    from core.persona_facts import edit_persona_facts, read_persona_facts

    # 先做一遍字面完全重复的合并（无损、不用模型），再交给模型判语义
    literals = 0
    try:
        from routers.ability_packs import deduplicate_memory_file

        literals = deduplicate_memory_file(path) or 0
    except (ImportError, ValueError, OSError):
        literals = 0

    entries = read_persona_facts(path)
    candidates = {key: item for key, item in live_entries(entries).items() if not is_protected(item)}
    if len(candidates) < 2:
        raise DreamRejected('可整理的记忆不足两条')
    payload = build_payload(entries)
    allowed = '、'.join(key for key, item in entries.items() if not is_protected(item))
    plan = None
    for attempt in range(2):
        prompt = DREAM_PROMPT if attempt == 0 else (
            DREAM_PROMPT + f'\n上一轮输出不可用：{failure}。只能使用这些 id：{allowed}，每条恰好出现一次。')
        try:
            plan = parse_plan(await call(prompt, payload), entries)
            break
        except DreamRejected as exc:
            failure = str(exc)
    if plan is None:
        raise DreamRejected(failure)
    stale = [key for key, item in entries.items()
             if isinstance(item, dict) and not item.get('enabled', True)]
    if plan_changes(plan) == 0 and not stale:
        report = {'changed': bool(literals), 'merged': literals, 'forgotten': 0, 'purged': 0,
                  'before_count': len(live_entries(entries)) + literals, 'after_count': len(live_entries(entries))}
        report['at'] = datetime.now().isoformat(timespec='seconds')
        report['trigger'] = trigger
        return report
    review_note = ''
    if verify and plan_changes(plan):
        issues = []
        try:
            issues = verify_issues(await call(VERIFY_PROMPT, build_verify_payload(entries, plan)))
            if issues:
                # 带着复核意见重做一次（只重做，不动已定好的计划）
                plan = parse_plan(
                    await call(DREAM_PROMPT + f'\n上一轮复核意见：{issues}。重做一遍，把被指出的独有信息写进合并结果。',
                               payload), entries)
                issues = verify_issues(await call(VERIFY_PROMPT, build_verify_payload(entries, plan)))
        except DreamRejected:
            # 复核自己输出坏了，就别让它挡住整理：快照在，用户能撤
            issues = []
            review_note = '复核输出不可用'
        if issues:
            # 复核还是不同意：能点名到具体条目就只放过那几条，点不出来才整轮作废
            relaxed = relax_plan(plan, issues)
            if not relaxed['relaxed']:
                raise DreamRejected('复核未通过：' + '；'.join(issues[:3]))
            plan = relaxed
            if plan_changes(plan) == 0 and not stale:
                report = {'changed': bool(literals), 'merged': literals, 'forgotten': 0, 'purged': 0,
                          'before_count': len(live_entries(entries)) + literals,
                          'after_count': len(live_entries(entries)),
                          'at': datetime.now().isoformat(timespec='seconds'), 'trigger': trigger,
                          'review': issues[:3]}
                return report

    before = deepcopy(entries)
    with edit_persona_facts(path) as current:
        stats = apply_plan(current, plan, now=now)
        after = deepcopy(current)
    report = {'changed': True, **{key: stats[key] for key in ('merged', 'forgotten', 'purged')},
              'before_count': len(live_entries(before)) + len(stale) + literals, 'after_count': len(after),
              'at': datetime.now().isoformat(timespec='seconds'), 'trigger': trigger}
    report['merged'] += literals
    if review_note:
        report['review'] = review_note
    report['changes'] = stats['changes']
    revision_id = save_revision(path, before=before, plan=plan, report=report, trigger=trigger)
    report['revision'] = revision_id
    state = read_dream_state(path)
    state['lastRun'] = {key: report[key] for key in ('at', 'trigger', 'merged', 'forgotten', 'before_count', 'after_count', 'revision') if key in report}
    state['lastRun']['changed'] = report['changed']
    write_dream_state(path, state)
    return report


def restore_revision(path, revision_id):
    """把记忆还原成那次整理之前的样子（只动本角色记忆文件）。"""
    from core.persona_facts import edit_persona_facts

    data = read_revision(path, revision_id)
    before = data['before']
    with edit_persona_facts(path) as entries:
        entries.clear()
        entries.update(before)
    state = read_dream_state(path)
    state['lastRestore'] = {'at': datetime.now().isoformat(timespec='seconds'), 'revision': revision_id}
    write_dream_state(path, state)
    return {'revision': revision_id, 'restored': len(before)}
