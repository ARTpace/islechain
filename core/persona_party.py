"""小队推荐、技能重合和队员停手。不调用模型。"""

import json
import re

from core.persona_runtime import _tokens

_LEAD = ('导演', '设计', '策划', '统筹', '判断')
_CHECK = ('检查', '优化', '审核', '验收')


def suggest_party(personas, need, packs=None):
    packs = set(packs or [])
    need_words = _tokens(need)
    need_order = list(need_words)
    scored = []
    for persona in personas:
        skills = []
        for rule in persona.get('skill_bindings') or []:
            skills.append(rule.get('skill') or '')
        text = ' '.join([persona.get('category') or '', ' '.join(persona.get('tags') or []), ' '.join(skills), persona.get('duty') or ''])
        cover = set()
        if packs and set(persona.get('requires_packs') or []) & packs:
            cover |= set(persona.get('requires_packs') or []) & packs
        cover |= need_words & _tokens(text)
        for skill in skills:
            if skill and skill.casefold() in need.casefold():
                cover.add(skill)
        if cover:
            scored.append((persona, cover))
    picked, covered = [], set()
    while scored and len(picked) < 4:
        scored.sort(key=lambda item: len(item[1] - covered), reverse=True)
        persona, cover = scored.pop(0)
        fresh = cover - covered
        if not fresh and picked:
            continue
        pin = {rule.get('skill') for rule in persona.get('skill_bindings') or [] if rule.get('mode') == 'pin'}
        if pin and any(pin <= {rule.get('skill') for rule in other.get('skill_bindings') or [] if rule.get('mode') == 'pin'} for other in picked):
            continue
        source = '职业' if (persona.get('category') and persona['category'] in (need or '')) else ('功能' if packs & set(persona.get('requires_packs') or []) else '技能')
        persona = {**persona, '_source': source}
        picked.append(persona)
        covered |= fresh
    if len(picked) == 1 and len(personas) > 1:
        for persona in personas:
            if persona not in picked:
                picked.append(persona)
                break
    picked = picked[:4]
    picked.sort(key=lambda persona: _stage(persona, need_order))
    captain = next((persona['id'] for persona in picked if _is_lead(persona)), picked[0]['id'] if picked else '')
    gaps = [{'pack': name} for name in packs if name not in covered]
    return {
        'members': [{'persona_id': persona['id'], 'source': persona.get('_source') or '技能'} for persona in picked],
        'captain': captain,
        'gaps': gaps,
    }


def _is_lead(persona):
    text = (persona.get('category') or '') + ' ' + ' '.join(persona.get('tags') or [])
    return any(word in text for word in _LEAD)


def _stage(persona, need_order):
    text = (persona.get('category') or '') + (persona.get('name') or '')
    if any(word in text for word in _LEAD):
        group = 0
    elif any(word in text for word in _CHECK):
        group = 2
    else:
        group = 1
    index = 99
    for word in _tokens(text):
        if word in need_order:
            index = min(index, need_order.index(word))
    return (index, group)


def plan_steps(members, need):
    """开工前的步骤。职责太短时先问，不排步骤。"""
    from core.persona_runtime import _tokens
    if len(_tokens(need)) < 2:
        return {'ask': True, 'steps': [], 'done': []}
    parts = [part.strip() for part in re.split(r'[，。,;；\n]', need or '') if part.strip()]
    steps = []
    for index, part in enumerate(parts[:6]):
        owner = members[index % len(members)]['persona_id'] if members else ''
        steps.append({'title': part[:40], 'persona_id': owner, 'done': False})
    return {'ask': False, 'steps': steps, 'done': [step['title'] for step in steps]}


def skill_owner(members, skill, affinity=''):
    """affinity 一致者优先，否则小队顺序里第一个装备该技能的人。"""
    holders = []
    for index, member in enumerate(members):
        bindings = member.get('skill_bindings') or []
        if any(rule.get('skill') == skill for rule in bindings):
            holders.append((index, member))
    if affinity:
        matched = [item for item in holders if item[1].get('category') == affinity]
        if matched:
            return matched[0][1]['id']
    return holders[0][1]['id'] if holders else ''


def checklist_conflict(left, right):
    left, right = set(left or []), set(right or [])
    if not left or not right or left == right:
        return False
    for item in left:
        if item.startswith('不') and item[1:] in right:
            return True
        if ('保持' in item and any('降' in other or '减少' in other for other in right)):
            return True
    return False


def should_skip(completed, skill, needed):
    for item in completed or []:
        if item.get('skill') != skill:
            continue
        done = set(item.get('checks') or [])
        if set(needed or []) <= done:
            return True
    return False


class StepGuard:
    """同一步最多 6 轮；同一调用或同一报错第二次即停。"""

    def __init__(self):
        self.rounds = 0
        self.seen = set()
        self.signatures = {}
        self.reason = ''
        self.last = ''

    def observe(self, name, arguments, result=''):
        self.rounds += 1
        key = name + '\n' + json.dumps(arguments or {}, ensure_ascii=False, sort_keys=True, default=str)
        signature = _signature(result)
        self.last = (result or '')[:500]
        if key in self.seen:
            self.reason = 'repeat'
        elif signature and self.signatures.get(signature, 0) >= 1:
            self.reason = 'signature'
        elif self.rounds > 6:
            self.reason = 'budget'
        self.seen.add(key)
        if signature:
            self.signatures[signature] = self.signatures.get(signature, 0) + 1
        return self.reason

    def packet(self, missing):
        return {'reason': self.reason, 'signature': next(iter(self.signatures), ''), 'missing': list(missing or []), 'last': self.last}


def _signature(result):
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    match = re.search(r'(Error|Exception|错误)[:： ]+\S+', text or '')
    return match.group(0)[:120] if match else ''


def allow_reassign(failed_signature, member_id, previous):
    """刚刚失败的报错不能再派回同一名队员。"""
    for item in previous or []:
        if item.get('signature') == failed_signature and item.get('persona_id') == member_id:
            return False
    return True
