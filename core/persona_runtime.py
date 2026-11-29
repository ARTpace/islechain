"""角色运行期：技能前言、上下文、配技能。不下载、不改盘。"""

import json
import re
from pathlib import Path

from .persona_visual import context_lines as visual_context_lines, wants_character

PIN_BUDGET = 8000
SKILL_NAME = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
_SECRET = re.compile(r'(key|token|secret|password|authorization)', re.I)


def parse_frontmatter(text):
    text = text.lstrip('\ufeff')
    if not text.startswith('---'):
        return {}, text
    end = text.find('\n---', 3)
    if end < 0:
        return {}, text
    return _mapping(text[3:end]), text[end + 4:].lstrip('\n')


def _mapping(raw):
    """一层嵌套够用：`key:` 下面既可以跟 `- ` 列表，也可以跟 `sub: value` 映射。

    预设参数（温度、质量词…）需要成组，平铺到顶层会和技能元数据混在一起，
    所以支持这一层；更深的结构不做，技能元数据不该长成配置文件。
    """
    meta, key, bucket, parent = {}, None, None, None
    for line in raw.splitlines():
        if not line.strip():
            continue
        if line.startswith((' ', '\t')) and bucket is not None:
            item = line.strip()
            if item.startswith('- '):
                if isinstance(bucket, list):
                    bucket.append(_scalar(item[2:]))
                continue
            if ':' in item:
                if isinstance(bucket, list):
                    if bucket:
                        continue  # 同一个 key 不能既是列表又是映射，先到先得
                    bucket = meta[parent] = {}
                sub_key, sub_value = item.split(':', 1)
                bucket[sub_key.strip()] = _scalar(sub_value)
            continue
        bucket = None
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        key, value = key.strip(), value.strip()
        if not value:
            parent = key
            bucket = meta[key] = []
            continue
        if value.startswith('[') and value.endswith(']'):
            meta[key] = [_scalar(part) for part in value[1:-1].split(',') if part.strip()]
        else:
            meta[key] = _scalar(value)
    return meta


def _scalar(value):
    value = value.strip().strip('"').strip("'")
    if value.lower() in ('true', 'false'):
        return value.lower() == 'true'
    return value


def dump_frontmatter(meta, body):
    """把元数据字典写回 YAML 前言，与 parse_frontmatter 对称（只支持一层嵌套）。"""
    lines = ['---']
    for key, value in meta.items():
        if value is None:
            continue
        if isinstance(value, bool):
            lines.append(f'{key}: {"true" if value else "false"}')
        elif isinstance(value, (int, float)):
            lines.append(f'{key}: {value}')
        elif isinstance(value, list):
            lines.append(f'{key}:')
            lines.extend(f'  - {_quote(item)}' for item in value)
        elif isinstance(value, dict):
            lines.append(f'{key}:')
            lines.extend(f'  {sub}: {_quote(item)}' for sub, item in value.items() if item is not None)
        else:
            lines.append(f'{key}: {_quote(value)}')
    lines.append('---')
    return '\n'.join(lines) + '\n\n' + body.lstrip('\n')


def _quote(value):
    text = str(value)
    if not text or any(char in text for char in (':', '#', '\n', '"', "'")):
        return '"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'
    return text


def cut_text(body, mark):
    if mark and mark in body:
        return body.split(mark, 1)[0].rstrip()
    return body


def skill_meta(path, bundled=False, stars=1):
    path = Path(path)
    text = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
    meta, body = parse_frontmatter(text)
    name = path.parent.name
    heading = re.search(r'^# +(.+)$', body, re.M)
    title = heading.group(1).strip() if heading else name
    description = str(meta.get('description') or _first_line(body))
    return {
        'name': name,
        'displayName': str(meta.get('displayName') or meta.get('name') or title),
        'description': description[:240],
        'mode': meta.get('mode') if meta.get('mode') in ('pin', 'auto') else 'auto',
        'affinity': str(meta.get('affinity') or ''),
        'icon': str(meta.get('icon') or 'spark'),
        'requires_packs': _list(meta.get('requires_packs')),
        'requires_skills': _list(meta.get('requires_skills')),
        'allowed_tools': _list(meta.get('allowed_tools')),
        'tool_order': _list(meta.get('tool_order')),
        'done': _list(meta.get('done')),
        'cut_mark': str(meta.get('cut_mark') or '## 标杆脚本'),
        'version': str(meta.get('version') or '1'),
        # 槽位：历史 prompt 技能仍留在技能目录里，永不进聊天上下文
        'slot': meta.get('slot') if meta.get('slot') in ('persona', 'prompt') else 'persona',
        'groups': _list(meta.get('groups')),
        'bundled': bundled,
        'stars': int(meta.get('stars', stars)) if str(meta.get('stars', stars)).isdigit() else stars,
        'body': cut_text(body, str(meta.get('cut_mark') or '## 标杆脚本')),
        'path': path,
    }


def _list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return [part.strip() for part in str(value).split(',') if part.strip()]


def _first_line(body):
    for line in body.splitlines():
        line = line.strip().lstrip('#').strip()
        if line:
            return line[:240]
    return ''


def _tokens(text):
    tokens = set()
    for part in re.findall(r'[\u4e00-\u9fff]+|[^\W\u4e00-\u9fff]+', text or ''):
        if len(part) < 2:
            continue
        tokens.add(part.casefold())
        if '\u4e00' <= part[0] <= '\u9fff':
            tokens.update(part[index:index + 2] for index in range(len(part) - 1))
    return tokens


def binding_mode(rule):
    mode = (rule or {}).get('mode')
    keywords = [word for word in (rule or {}).get('keywords') or [] if str(word).strip()]
    if mode == 'pin':
        return 'pin'
    if mode == 'keyword' or (keywords and mode in (None, '', 'auto', 'keyword')):
        return 'keyword'
    return 'auto'


def build_context(persona, catalog, task='', manual_skill=''):
    """常驻进上下文；按需只留名称和一句话；未装备不出现。"""
    persona = persona or {}
    sections = []
    for title, key in (('岗位规则', 'prompt'), ('工作规范与习惯', 'standards'), ('交付与验收', 'acceptance')):
        if persona.get(key):
            sections.append(f'{title}：\n{persona[key]}')
    # 形象段只在「这一轮点名要这个角色」时注入：配了长相不等于每张图都要出现这个人。
    # 早前无条件注入，画风景也会自动带上角色（「晨雾山谷」出来一个银发少女）。
    if wants_character(task, persona.get('name')):
        appearance = visual_context_lines(persona.get('visual'), requested=True)
        if appearance:
            sections.append('\n'.join(appearance))
    habits = [item for item in persona.get('habits') or [] if item][:6]
    if habits:
        sections.append('习惯：\n' + '\n'.join(f'- {item}' for item in habits))
    yuan = {
        'hanako': '花子，感受和判断一起走',
        'butter': '奶油，先感受再开口',
        'ming': '明，先拆前提再动手',
        'kong': '空，不写内心独白',
    }.get(persona.get('yuan') or '')
    if yuan:
        sections.insert(0, '心性：' + yuan)
    if persona.get('identity'):
        sections.insert(1 if yuan else 0, '身份：\n' + persona['identity'])
    if persona.get('public_face'):
        sections.append('对外：\n' + persona['public_face'])
    traits = persona.get('traits') or []
    if isinstance(traits, list) and len(traits) == 4:
        sections.append('风格：' + ' / '.join(str(int(item)) for item in traits))
    equipped, pins, autos, scope = [], [], [], set(persona.get('server_ids') or [])
    scope.update(persona.get('allowed_cli') or [])
    task_fold = (task or '').casefold()
    for rule in persona.get('skill_bindings') or []:
        if rule.get('enabled') is False:
            continue
        name = rule.get('skill')
        skill = catalog.get(name)
        if not skill:
            continue
        # 提示词槽位的技能只在生成时被读取，混进装备列表就会让每次对话白扛几千字规则
        if skill.get('slot') == 'prompt':
            continue
        mode = binding_mode(rule)
        if mode == 'keyword':
            words = [word.strip() for word in rule.get('keywords') or []]
            if not any(word and word.casefold() in task_fold for word in words):
                continue
            if name == manual_skill:
                continue
            sections.append(f'岗位技能 {name}：\n{skill["body"][:16000]}')
            equipped.append(name)
        elif mode == 'pin':
            if name == manual_skill:
                continue
            pins.append(skill)
            equipped.append(name)
        else:
            autos.append(skill)
            equipped.append(name)
        scope.update(skill.get('requires_packs') or [])
    pin_text = []
    for skill in pins:
        block = skill['body']
        extra = ''
        if skill.get('done') or skill.get('tool_order'):
            extra = '\n完成清单：' + '；'.join(skill.get('done') or [])
            extra += '\n工具顺序：' + ' → '.join(skill.get('tool_order') or [])
            extra += '\n缺步或清单未满足时不得宣称完成。'
        pin_text.append(f'常驻技能 {skill["name"]}：\n{block}{extra}')
    joined = '\n\n'.join(pin_text)
    if len(joined) > PIN_BUDGET:
        joined = joined[:PIN_BUDGET]
    if joined:
        sections.append(joined)
    if autos:
        sections.append('按需技能（先搜索再读取，这里只有名称）：\n' + '\n'.join(
            f'- {skill["name"]}：{skill["description"]}' for skill in autos))
    if any(skill.get('done') or skill.get('tool_order') for skill in pins):
        sections.append('完成判定：声明了完成清单或工具顺序时，缺步不得宣称完成。')
    return {
        'sections': sections,
        'equipped': equipped,
        'scope': sorted(scope),
        'pin_chars': len(joined),
        'ref_images': [item for item in (persona.get('ref_images') or []) if isinstance(item, str)][:3],
        'preferred_chat_model': persona.get('preferred_chat_model') or None,
        'preferred_image_model': persona.get('preferred_image_model') or None,
        'trusted_tools': list(persona.get('trusted_tools') or []),
    }


def search_skills(catalog, query, limit=8, *, require_match=False):
    words = _tokens(query)
    if require_match and not words:
        return []
    ranked = []
    for skill in catalog.values():
        if skill.get('slot') == 'prompt':
            continue
        hay = _tokens(skill['name'] + ' ' + skill.get('description', ''))
        score = len(words & hay) if words else 1
        if words and not score:
            continue
        ranked.append((score, skill.get('stars') or 1, skill))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [{'name': skill['name'], 'description': skill['description'], 'stars': skill.get('stars') or 1}
            for _, _, skill in ranked[:limit]]


def read_skill_file(package, reference=''):
    package = Path(package).resolve()
    target = package / 'SKILL.md' if not reference else (package / reference)
    target = target.resolve()
    if not target.is_relative_to(package) or target.suffix.lower() != '.md' or not target.is_file():
        raise ValueError('技能文件必须留在该技能目录内')
    return target.read_text(encoding='utf-8-sig')[:16000]


def search_tools(tools, query, scope):
    words = _tokens(query)
    allowed = set(scope or [])
    found = []
    for tool in tools:
        server = tool.get('server') or tool.get('serverId') or ''
        if allowed and server not in allowed:
            continue
        text = f"{tool.get('name', '')} {tool.get('description', '')}"
        if words and not (words & _tokens(text)):
            continue
        found.append({'name': tool.get('name'), 'description': tool.get('description', ''), 'server': server})
    return found[:8]


def _score_skill(skill, category, packs, duty_words):
    score, source = 0, ''
    if category and skill.get('affinity') and skill['affinity'] == category:
        score, source = 4, '职业'
    overlap = set(skill.get('requires_packs') or []) & set(packs or [])
    if overlap and score < 3:
        score, source = 3, '功能'
    elif overlap and not source:
        source = '功能'
    shared = duty_words & _tokens(skill['name'] + ' ' + skill.get('description', ''))
    if shared and score < 1:
        score, source = 1, '职责'
    elif shared:
        score += min(len(shared), 2) * 0.1
        source = source or '职责'
    return score, source


def suggest_skills(catalog, duty, category='', packs=None, stats=None, level=1, remote=None):
    """本地优先。网站结果只填空槽，调用方负责不在这里下载。"""
    packs = packs or []
    if len(_tokens(duty)) < 2 and not packs:
        return {'pin': [], 'auto': [], 'remote': [], 'ask': True}
    stats = stats or {}
    duty_words = _tokens(duty)
    ranked = []
    for skill in catalog.values():
        if skill.get('slot') == 'prompt':
            continue
        score, source = _score_skill(skill, category, packs, duty_words)
        if score <= 0:
            continue
        uses = int((stats.get(skill['name']) or {}).get('uses') or 0)
        ranked.append((score, uses, skill, source))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    auto_slots = min(4, 1 + max(level, 1) // 3)
    pin, auto = [], []
    for score, uses, skill, source in ranked:
        item = {'skill': skill['name'], 'source': source, 'mode': 'pin' if len(pin) < 2 else 'auto', 'remote': False}
        if len(pin) < 2:
            item['mode'] = 'pin'
            pin.append(item)
        elif len(auto) < auto_slots:
            item['mode'] = 'auto'
            auto.append(item)
    room = (2 - len(pin)) + (auto_slots - len(auto))
    remote_items = []
    for entry in remote or []:
        if room <= 0:
            break
        name = entry.get('name') or entry.get('slug') or ''
        if not name or name in catalog:
            continue
        mode = 'pin' if len(pin) + sum(1 for item in remote_items if item['mode'] == 'pin') < 2 else 'auto'
        if mode == 'auto' and len(auto) + sum(1 for item in remote_items if item['mode'] == 'auto') >= auto_slots:
            continue
        remote_items.append({
            'skill': name, 'source': '网站', 'mode': mode, 'remote': True,
            'id': entry.get('id') or '', 'repo': entry.get('source') or entry.get('repo') or '',
            'installs': int(entry.get('installs') or 0),
        })
        room -= 1
    return {'pin': pin, 'auto': auto, 'remote': remote_items, 'ask': False}


def collect_remote_package(files):
    """校验网站技能文件夹。不执行其中的脚本。"""
    cleaned, total = {}, 0
    for relative, blob in files:
        parts = str(relative).split('/')
        if not parts or any(part in ('.', '..') or not re.fullmatch(r'[^<>:"\\|?*\x00-\x1f]+', part) for part in parts):
            raise ValueError('技能文件夹或文件路径无效')
        total += len(blob)
        if total > 64 * 1024 * 1024:
            raise ValueError('技能文件夹超过 64 MB')
        cleaned[relative] = blob
    entry = cleaned.get('SKILL.md')
    if entry is None or len(entry) > 256 * 1024 or not entry.decode('utf-8-sig').strip():
        raise ValueError('SKILL.md 须为非空 UTF-8 文件，且不超过 256 KB')
    return cleaned


def write_package(root, name, files):
    if not SKILL_NAME.match(name):
        raise ValueError('技能名称无效')
    target = Path(root) / name
    if target.exists():
        raise FileExistsError(name)
    cleaned = collect_remote_package(files)
    target.mkdir(parents=True)
    for relative, blob in cleaned.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob if isinstance(blob, bytes) else blob.encode('utf-8'))
    return target


def pin_ratio(catalog, bindings):
    total = 0
    for rule in bindings or []:
        if rule.get('enabled') is False or binding_mode(rule) != 'pin':
            continue
        skill = catalog.get(rule.get('skill'))
        if skill and skill.get('slot') != 'prompt':
            total += len(skill.get('body') or '')
    return min(1, total / PIN_BUDGET)


def unfinished(skills, called, checks=None):
    """缺工具顺序或未勾清单时返回缺项。没有声明时不拦截。"""
    checks = checks or {}
    missing = []
    for skill in skills or []:
        for name in skill.get('tool_order') or []:
            if name not in called:
                missing.append(name)
        for item in skill.get('done') or []:
            if not checks.get(item):
                missing.append(item)
    return missing


def block_claim(skills, called, text):
    missing = unfinished(skills, called)
    if missing and any(word in (text or '') for word in ('已完成', '完成了', '做完了')):
        return '这一步还不能算完成。\n' + '\n'.join(missing)
    return ''


def completion_ready(skill, called, checks):
    order = skill.get('tool_order') or []
    if any(name not in called for name in order):
        return False
    done = skill.get('done') or []
    if done and not all(checks.get(item) for item in done):
        return False
    return True


def strip_handoff(payload):
    """交接包去掉密钥和本机绝对路径。"""
    if isinstance(payload, dict):
        clean = {}
        for key, value in payload.items():
            if _SECRET.search(str(key)):
                continue
            clean[key] = strip_handoff(value)
        return clean
    if isinstance(payload, list):
        return [strip_handoff(item) for item in payload]
    if isinstance(payload, str):
        # 只把「短且像本机路径」的串抹掉。长串是内嵌的图片数据，可能恰好以 / 开头，
        # 一律按路径判断会把角色卡里的参考图清成空。
        if len(payload) <= 512 and (
                re.match(r'^[A-Za-z]:[\\/]', payload)
                or (payload.startswith('/') and not payload.startswith('//'))):
            return ''
        return payload
    return payload


def fixed_tool_specs():
    blank = {'type': 'object', 'properties': {}, 'additionalProperties': False}
    def tool(name, description, properties, required):
        return {'type': 'function', 'function': {
            'name': name, 'description': description,
            'parameters': {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False},
        }}
    return [
        tool('search_skills', '在已安装技能里查找名称和一句话，不返回正文', {'query': {'type': 'string'}}, ['query']),
        tool('read_skill', '读取已搜到的技能正文或技能目录内的参考', {'skill': {'type': 'string'}, 'reference': {'type': 'string'}}, ['skill']),
        tool('search_tools', '在该角色可用的 MCP / CLI 里查找工具说明，不执行', {'query': {'type': 'string'}}, ['query']),
        tool('recall_archive', '检索该角色已采纳的档案，结果只是资料', {'query': {'type': 'string'}}, ['query']),
        tool('recall_incident', '按报错签名取出上次修法', {'signature': {'type': 'string'}}, ['signature']),
        tool('read_desk', '读取该角色自己书桌上的便笺、文件清单和文本文件开头', {}, []),
        tool('write_desk', '把一条笔记追加到该角色自己的书桌便笺末尾；只追加，不能覆盖用户写的正文', {
            'text': {'type': 'string', 'description': '要记住的一句话，不超过 600 字'}}, ['text']),
        tool('call_persona', '把产物和验收标准交给另一角色，只收回结果', {
            'persona_id': {'type': 'string'}, 'artifact': {'type': 'string'}, 'acceptance': {'type': 'string'}},
            ['persona_id', 'artifact']),
    ]
