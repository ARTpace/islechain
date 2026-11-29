"""角色成长：经验、档案、失败记录、技能版本。写盘只发生在确认之后。"""

import json
import time
import uuid
from pathlib import Path

XP_ACCEPT = 10
XP_VERIFY = 15


def _path(root, *parts):
    return Path(root).joinpath(*parts)


def load_growth(root, persona_id):
    path = _path(root, 'growth', _slug(persona_id) + '.json')
    if not path.is_file():
        return {'level': 1, 'xp': 0, 'runs': 0, 'accepted': 0, 'skill_stats': {}, 'proposals': [], 'trust_counts': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    data.setdefault('skill_stats', {})
    data.setdefault('proposals', [])
    data.setdefault('trust_counts', {})
    data['level'] = 1 + int(data.get('xp') or 0) // 50
    return data


def _save(root, persona_id, data):
    path = _path(root, 'growth', _slug(persona_id) + '.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def _slug(persona_id):
    return ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in persona_id)[:80] or 'persona'


def feedback(root, persona_id, kind, skill='', note='', signature='', tool='', readonly=False):
    """kind: accept | verify | correct。只有采纳和校验进入档案。"""
    data = load_growth(root, persona_id)
    data['runs'] = int(data.get('runs') or 0) + 1
    stats = data['skill_stats'].setdefault(skill or '_', {'uses': 0, 'accepted': 0, 'stars': 1, 'corrections': 0})
    stats['uses'] = int(stats.get('uses') or 0) + 1
    if kind == 'accept':
        data['xp'] = int(data.get('xp') or 0) + XP_ACCEPT
        data['accepted'] = int(data.get('accepted') or 0) + 1
        stats['accepted'] = int(stats.get('accepted') or 0) + 1
        _append(root, 'archive', persona_id, {'task': note[:240], 'skill': skill, 'result': 'accepted', 'at': int(time.time())})
    elif kind == 'verify':
        data['xp'] = int(data.get('xp') or 0) + XP_VERIFY
        data['accepted'] = int(data.get('accepted') or 0) + 1
        stats['accepted'] = int(stats.get('accepted') or 0) + 1
        _append(root, 'archive', persona_id, {'task': note[:240], 'skill': skill, 'result': 'verified', 'at': int(time.time())})
    elif kind == 'correct':
        stats['corrections'] = int(stats.get('corrections') or 0) + 1
        if signature:
            _append(root, 'incidents', persona_id, {'signature': signature[:120], 'skill': skill, 'fix': note[:240], 'at': int(time.time())})
        if stats['corrections'] >= 2 and not _open(data, 'upgrade', skill):
            data['proposals'].append(_proposal('upgrade', skill, note[:80] or '根据纠偏补上一步'))
    if readonly and tool:
        counts = data['trust_counts']
        counts[tool] = int(counts.get(tool) or 0) + (1 if kind in ('accept', 'verify') else 0)
        if counts[tool] >= 3 and not _open(data, 'trust', tool):
            data['proposals'].append(_proposal('trust', tool, '只读工具连续安全执行'))
    data['level'] = 1 + int(data['xp']) // 50
    _save(root, persona_id, data)
    return data


def _open(data, kind, skill):
    return any(item.get('kind') == kind and item.get('skill') == skill and not item.get('closed') for item in data['proposals'])


def _proposal(kind, skill, title):
    return {'id': 'prop_' + uuid.uuid4().hex[:8], 'kind': kind, 'skill': skill, 'title': title[:80],
            'patch': '', 'evidence_count': 2, 'created_at': int(time.time())}


def _append(root, kind, persona_id, record):
    path = _path(root, kind, _slug(persona_id) + '.jsonl')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as output:
        output.write(json.dumps(record, ensure_ascii=False) + '\n')


def read_lines(root, kind, persona_id, query=''):
    path = _path(root, kind, _slug(persona_id) + '.jsonl')
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        blob = json.dumps(item, ensure_ascii=False)
        if query and query.casefold() not in blob.casefold():
            continue
        rows.append(item)
    return rows[-20:]


def recall_incident(root, persona_id, signature):
    rows = [item for item in read_lines(root, 'incidents', persona_id) if item.get('signature') == signature]
    if not rows:
        return None
    return {'untrusted': True, 'fix': rows[-1].get('fix') or '', 'signature': signature}


def snapshot_skill(skill_dir):
    skill_dir = Path(skill_dir)
    entry = skill_dir / 'SKILL.md'
    if not entry.is_file():
        raise FileNotFoundError(skill_dir)
    versions = skill_dir / '.versions'
    versions.mkdir(exist_ok=True)
    name = f'{time.time_ns()}.md'
    target = versions / name
    target.write_text(entry.read_text(encoding='utf-8-sig'), encoding='utf-8')
    return target


def list_versions(skill_dir):
    versions = Path(skill_dir) / '.versions'
    if not versions.is_dir():
        return []
    return sorted(path.name for path in versions.glob('*.md'))


def rollback_skill(skill_dir, version_name):
    skill_dir = Path(skill_dir)
    source = skill_dir / '.versions' / version_name
    if not source.is_file() or source.parent.resolve() != (skill_dir / '.versions').resolve():
        raise ValueError('版本不存在')
    snapshot_skill(skill_dir)
    (skill_dir / 'SKILL.md').write_text(source.read_text(encoding='utf-8'), encoding='utf-8')


def apply_proposal(root, persona_id, proposal_id, skills_root, persona_habits):
    """确认后才改技能或习惯。persona_habits 是可写列表。"""
    data = load_growth(root, persona_id)
    proposal = next((item for item in data['proposals'] if item['id'] == proposal_id), None)
    if proposal is None:
        raise KeyError(proposal_id)
    kind, skill = proposal['kind'], proposal['skill']
    skills_root = Path(skills_root)
    if kind == 'upgrade':
        package = skills_root / skill
        snapshot_skill(package)
        entry = package / 'SKILL.md'
        text = entry.read_text(encoding='utf-8-sig')
        extra = (proposal.get('patch') or proposal.get('title') or '').strip()
        if extra and extra not in text:
            text = text.rstrip() + '\n\n' + extra + '\n'
        entry.write_text(text, encoding='utf-8')
        stats = data['skill_stats'].setdefault(skill, {'uses': 0, 'accepted': 0, 'stars': 1})
        stats['stars'] = min(5, int(stats.get('stars') or 1) + 1)
    elif kind == 'fork':
        source = skills_root / skill
        dest_name = skill + '-fork'
        dest = skills_root / dest_name
        if dest.exists():
            raise FileExistsError(dest_name)
        dest.mkdir(parents=True)
        original = (source / 'SKILL.md').read_text(encoding='utf-8-sig')
        (dest / 'SKILL.md').write_text(original, encoding='utf-8')
        (source / 'SKILL.md').write_text(original, encoding='utf-8')
    elif kind == 'learn':
        dest = skills_root / skill
        if dest.exists():
            raise FileExistsError(skill)
        dest.mkdir(parents=True)
        body = proposal.get('patch') or proposal.get('title') or skill
        (dest / 'SKILL.md').write_text(f'---\nname: {skill}\ndescription: "{body[:120]}"\nmode: auto\n---\n\n{body}\n', encoding='utf-8')
    elif kind == 'habit':
        title = proposal.get('title') or ''
        if title and title not in persona_habits and len(persona_habits) < 6:
            persona_habits.append(title)
    elif kind == 'trust':
        proposal['trusted_tool'] = skill
    else:
        raise ValueError(kind)
    proposal['closed'] = True
    _save(root, persona_id, data)
    return proposal


def dismiss(root, persona_id, proposal_id):
    data = load_growth(root, persona_id)
    for item in data['proposals']:
        if item['id'] == proposal_id:
            item['closed'] = True
    _save(root, persona_id, data)


def _check_ok(key, expected, actual):
    if actual is None:
        return False
    if key == 'max_tris':
        return int(actual) <= int(expected)
    return actual == expected


def compare_eval(skill_dir):
    sample = Path(skill_dir) / 'evals' / 'sample.json'
    if not sample.is_file():
        return {'ok': False, 'reason': '没有试炼样本'}
    skill_dir = Path(skill_dir).resolve()
    data = json.loads(sample.read_text(encoding='utf-8'))
    expected = dict(data.get('expected') or {})
    actual = dict(data.get('actual') or {})
    glb = data.get('glb')
    if glb and 'max_tris' in expected:
        path = (skill_dir / glb).resolve()
        if path.is_relative_to(skill_dir) and path.suffix.lower() == '.glb':
            from core.glb_stats import inspect_file
            stats = inspect_file(path)
            actual['max_tris'] = stats['triangles'] if stats else None
    argv = data.get('argv')
    if isinstance(argv, list) and argv and all(isinstance(item, str) and '..' not in item for item in argv):
        script = (skill_dir / argv[0]).resolve()
        if script.is_file() and script.is_relative_to(skill_dir):
            import subprocess
            import sys
            proc = subprocess.run([sys.executable, str(script), *argv[1:]], cwd=skill_dir, timeout=8, capture_output=True)
            actual['exit_code'] = proc.returncode
    checks = [{'name': key, 'expected': value, 'actual': actual.get(key), 'ok': _check_ok(key, value, actual.get(key))}
              for key, value in expected.items()]
    return {'ok': all(item['ok'] for item in checks) if checks else False, 'checks': checks}
