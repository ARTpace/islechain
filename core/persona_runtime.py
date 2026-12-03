"""角色运行期：技能前言、上下文、配技能。不下载、不改盘。"""

import json
import re
from pathlib import Path

from .persona_visual import context_lines as visual_context_lines, wants_character
from .yuan_templates import yuan_prompt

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


# 心性要写成能执行的行为约束，光一句“感受和判断一起走”模型基本无视
YUAN_LINES = {
    'hanako': [
        '感受和判断一起走，边说边想，像真人在对话，不刻意分阶段',
        '先给一句自己的直接感受，再给判断；两者不一致时如实说出来',
    ],
    'butter': [
        '先凭感受和直觉判断，再给结论',
        '开头先用一句话说出直觉：舒服 / 别扭 / 说不准，再展开理由',
        '不要一上来就做结构化拆解',
    ],
    'ming': [
        '先拆前提再动手',
        '回答前先用一行写清你假设的前提；前提缺失就直接问，不要编',
        '结论放在拆解之后，不要先给答案再补理由',
    ],
    'kong': [
        '只给结果，不写内心独白',
        '不输出思考过程，不写“让我想想”“我觉得”，不解释你是怎么得出答案的',
        '需要理由时只补一句，不展开推理链',
    ],
}

# 岗位规则里已经写了同样的做事方式，就别再叠一句心性，重复的指令只会让模型两头猜
YUAN_HINTS = {
    'hanako': ('感受和判断', '先体会', '先感受'),
    'butter': ('先感受', '先体会', '凭直觉'),
    'ming': ('先推理', '先拆', '先厘清', '先分析', '先确认前提'),
    'kong': ('不写内心', '不写独白', '无独白', '不叙述心理'),
}

TRAITS_AXES = (('严谨', '发散'), ('精简', '详尽'), ('审校', '提速'), ('听命', '主动'))

# 心里话改成 openhanako 那种「输出契约」：模型必须在回复开头写一个带标签的区块，
# 后端解析剥离后单独存在消息里，前端当折叠块展示。
# 原来那句「把括号句塞进思考过程」的做法作废——非思考型模型根本没有思考通道，
# 界面上就只剩一条空提示条。


def traits_line(persona):
    """四维滑条换成一句人话——原来只写 “50 / 50 / 50 / 50”，模型读不出含义。"""
    traits = persona.get('traits') or []
    if not isinstance(traits, list) or len(traits) != 4:
        return ''
    picked = []
    for value, (left, right) in zip(traits, TRAITS_AXES):
        try:
            score = int(value)
        except (TypeError, ValueError):
            continue
        if score <= 40:
            picked.append('偏' + left)
        elif score >= 60:
            picked.append('偏' + right)
    if len(picked) < 2:  # 全在中位等于没倾向，不写废话
        return ''
    return '输出倾向：' + '、'.join(picked) + '。'


def merge_bindings(persona_bindings, global_bindings=()):
    """全局技能先铺底，角色绑定覆盖同名项。

    规则：角色显式写了的技能，一律按角色的来（包括 enabled:false 关掉）；
    只有标了 enforced 的全局项，角色关不掉。
    输出每条都带 scope（global/persona），后面据此区分文案与工具白名单。
    """
    persona_rules = [{**rule, 'scope': rule.get('scope') or 'persona'}
                     for rule in (persona_bindings or []) if isinstance(rule, dict)]
    merged, used = [], set()
    for rule in global_bindings or []:
        if not isinstance(rule, dict):
            continue
        name = str(rule.get('skill') or '')
        if not name or name in used:
            continue  # 同一技能重复配了几次，只认第一条，否则正文会被塞两遍
        used.add(name)
        rule = {**rule, 'scope': 'global'}
        local = next((item for item in persona_rules if str(item.get('skill') or '') == name), None)
        if local is not None:
            if local.get('enabled') is False and not rule.get('enforced'):
                continue
            merged.append(rule if (rule.get('enforced') and local.get('enabled') is False) else local)
        else:
            merged.append(rule)
    merged.extend(rule for rule in persona_rules if str(rule.get('skill') or '') not in used)
    return merged


def build_context(persona, catalog, task='', manual_skill='', inner_voice=False, global_bindings=()):
    """常驻进上下文；按需只留名称和一句话；未装备不出现。

    inner_voice=True 时才注入心里话契约：只有对话主链路有解析剥离层，
    群聊/工具/试聊这些旁路拿不到解析，注入了只会把 <mood> 标签漏给用户。
    """
    persona = persona or {}
    sections = []
    # 心里话：hanako/butter/ming 各有一套四池契约，模型在回复开头写 <mood>/<pulse>/<reflect>；
    # 「空」这档不给契约，也就不会有独白。契约必须每轮注入，不能被岗位规则去重掉。
    yuan_key = persona.get('yuan') or ''
    contract = yuan_prompt(yuan_key, agent=persona.get('name') or '') if inner_voice else ''
    if contract:
        sections.append('心里话（硬格式，先写它再说话）：\n' + contract)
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
    # 性格只有三层，别互相打架：心性=怎么想，输出倾向=写多细/多主动，对外=口吻。
    rule_text = ' '.join(str(persona.get(key) or '') for key in ('prompt', 'identity', 'public_face', 'standards'))
    lines = YUAN_LINES.get(yuan_key)
    has_yuan = bool(lines) and not any(hint in rule_text for hint in YUAN_HINTS.get(yuan_key, ()))
    if has_yuan:
        # 契约要留在最前面；行为约束排在它后面，别把契约挤到中段。
        sections.insert(1 if contract else 0, '心性（感受方式，照着做）：\n' + '\n'.join(f'- {line}' for line in lines))
    if persona.get('identity'):
        sections.insert(2 if (contract and has_yuan) else 1 if (contract or has_yuan) else 0, '身份：\n' + persona['identity'])
    if persona.get('public_face'):
        sections.append('对外：\n' + persona['public_face'])
    style = traits_line(persona)
    if style:
        sections.append(style)
    equipped, persona_equipped, pins, autos, scope = [], [], [], [], set(persona.get('server_ids') or [])
    scope.update(persona.get('allowed_cli') or [])
    task_fold = (task or '').casefold()
    for rule in merge_bindings(persona.get('skill_bindings'), global_bindings):
        if rule.get('enabled') is False:
            continue
        name = rule.get('skill')
        skill = catalog.get(name)
        if not skill:
            continue
        # 提示词槽位的技能只在生成时被读取，混进装备列表就会让每次对话白扛几千字规则
        if skill.get('slot') == 'prompt':
            continue
        is_global = rule.get('scope') == 'global'
        label = '全局技能' if is_global else '岗位技能'
        mode = binding_mode(rule)
        if mode == 'keyword':
            words = [word.strip() for word in rule.get('keywords') or []]
            if not any(word and word.casefold() in task_fold for word in words):
                continue
            if name == manual_skill:
                continue
            sections.append(f'{label} {name}：\n{skill["body"][:16000]}')
            equipped.append(name)
        elif mode == 'pin':
            if name == manual_skill:
                continue
            pins.append({'skill': skill, 'global': is_global})
            equipped.append(name)
        else:
            autos.append(skill)
            equipped.append(name)
        # 全局技能的 allowed_tools 不参与收紧工具白名单：一次配置会把所有角色的手捆住
        if not is_global:
            persona_equipped.append(name)
        scope.update(skill.get('requires_packs') or [])
    pin_text, skipped_pins, pin_chars = [], [], 0
    for pin in pins:
        skill = pin['skill']
        block = skill['body']
        extra = ''
        if skill.get('done') or skill.get('tool_order'):
            extra = '\n完成清单：' + '；'.join(skill.get('done') or [])
            extra += '\n工具顺序：' + ' → '.join(skill.get('tool_order') or [])
            extra += '\n缺步或清单未满足时不得宣称完成。'
        label = '全局常驻技能' if pin.get('global') else '常驻技能'
        piece = f'{label} {skill["name"]}：\n{block}{extra}'
        # 按整块装：装不下就整条跳过，绝不把正文切成半截教模型做半套
        if pin_text and pin_chars + len(piece) + 2 > PIN_BUDGET:
            skipped_pins.append(skill['name'])
            continue
        pin_text.append(piece)
        pin_chars += len(piece) + 2
    joined = '\n\n'.join(pin_text)
    if joined:
        sections.append(joined)
    if skipped_pins:
        sections.append('常驻技能超出预算没装进去：' + '、'.join(skipped_pins)
                        + '（要用就在技能面板把它改成按需，或先取消别的常驻）')
    if autos:
        sections.append('按需技能（先搜索再读取，这里只有名称）：\n' + '\n'.join(
            f'- {skill["name"]}：{skill["description"]}' for skill in autos))
    if any(pin['skill'].get('done') or pin['skill'].get('tool_order') for pin in pins):
        sections.append('完成判定：声明了完成清单或工具顺序时，缺步不得宣称完成。')
    sections.append(
        '动手方式：本轮工具清单里若有 fs_list / fs_read / fs_write / fs_edit / fs_glob / fs_grep，'
        '就直接读写工作目录里的文件（改前先读、改后用 preview_page 出预览链接）；'
        '有 memory_write 就把结论记进长期记忆；改已有事实（称呼、偏好、参数变了）要用 replaces 填旧条目的关键词，'
        '旧条目会被停用，别只新增一条让两条打架；实在没有关键词就先 memory_forget 旧的再写；'
        '改自己的名字/简介/岗位规则/标签/装备技能用 persona_update（只改自己，不碰工具权限）；'
        '换模型先 model_list 查清单再 model_preference；MCP 用 mcp_servers 查、mcp_toggle 开关。'
        '清单里有的工具不要回「做不到」。')
    return {
        'sections': sections,
        'equipped': equipped,
        'persona_equipped': persona_equipped,
        'scope': sorted(scope),
        'pin_chars': pin_chars,
        'skipped_pins': skipped_pins,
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
    specs = [
        tool('search_skills', '在已安装技能里查找名称和一句话（含没装到自己身上的，方便挑装备）', {'query': {'type': 'string'}}, ['query']),
        tool('read_skill', '读取已搜到的技能正文或技能目录内的参考', {'skill': {'type': 'string'}, 'reference': {'type': 'string'}}, ['skill']),
        tool('search_tools', '在该角色可用的 MCP / CLI 里查找工具说明，不执行', {'query': {'type': 'string'}}, ['query']),
        tool('recall_archive', '检索该角色已采纳的档案，结果只是资料', {'query': {'type': 'string'}}, ['query']),
        tool('recall_memory', '按关键词查找当前角色的记忆，结果作为资料使用',
             {'query': {'type': 'string', 'maxLength': 500}}, ['query']),
        tool('recall_incident', '按报错签名取出上次修法', {'signature': {'type': 'string'}}, ['signature']),
        tool('read_desk', '读取该角色自己书桌上的便笺、文件清单和文本文件开头', {}, []),
        tool('write_desk', '把一条笔记追加到该角色自己的书桌便笺末尾；只追加，不能覆盖用户写的正文', {
            'text': {'type': 'string', 'description': '要记住的一句话，不超过 600 字'}}, ['text']),
        tool('call_persona', '把产物和验收标准交给另一角色，只收回结果。追问时填上次的 session_id，或设 latest_session 为 true', {
            'persona_id': {'type': 'string'}, 'artifact': {'type': 'string'}, 'acceptance': {'type': 'string'},
            'session_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'}, 'latest_session': {'type': 'boolean'}},
            ['persona_id', 'artifact']),
        # 工作区文件：相对全局工作目录，越界一律拒绝，对齐 openhanako 的 Read/Write/Edit
        tool('fs_list', '列出工作目录里某个目录的文件（最多两层、300 条）', {
            'path': {'type': 'string'}, 'depth': {'type': 'integer', 'minimum': 1, 'maximum': 2}}, []),
        tool('fs_read', '读取工作目录里的文本文件，带行号分页；改文件前先读', {
            'path': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 2000}}, ['path']),
        tool('fs_write', '在工作目录里新建或整体覆盖一个文本文件；覆盖已有文件前先 fs_read', {
            'path': {'type': 'string'}, 'content': {'type': 'string'}}, ['path', 'content']),
        tool('fs_edit', '把文件里的 old 精确替换成 new，old 必须唯一出现', {
            'path': {'type': 'string'}, 'old': {'type': 'string'}, 'new': {'type': 'string'}},
            ['path', 'old', 'new']),
        tool('fs_glob', '按通配符找工作目录里的文件，例如 **/*.py', {
            'pattern': {'type': 'string'}}, ['pattern']),
        tool('fs_grep', '在工作目录里按正则搜索文本，返回 路径:行号:内容', {
            'pattern': {'type': 'string'}, 'glob': {'type': 'string', 'description': '文件名过滤，例如 *.py'}},
            ['pattern']),
        tool('fs_undo', '撤销自己刚才的文件改动：给 path 回退这个文件最近一次，不给就整段回滚最近一次运行', {
            'path': {'type': 'string', 'maxLength': 500},
            'steps': {'type': 'integer', 'minimum': 1, 'maximum': 20}}, []),
        # 计划任务：只有主控会话能建；跑完会推页面铃铛
        tool('schedule_create', '创建一个定时任务：按 cron 定时让当前角色自己执行一条任务，结果推到用户的通知铃铛', {
            'task': {'type': 'string', 'maxLength': 4000, 'description': '到点要做的完整任务，写清楚产出形式'},
            'cron': {'type': 'string', 'maxLength': 120, 'description': '五段 cron，例如 0 9 * * * 表示每天 9 点'},
            'enabled': {'type': 'boolean'}}, ['task', 'cron']),
        tool('schedule_list', '列出定时任务及下次触发时间、最近结果；默认只看当前角色的', {
            'all': {'type': 'boolean'}}, []),
        tool('schedule_toggle', '暂停或恢复一个定时任务', {
            'id': {'type': 'string', 'maxLength': 40},
            'enabled': {'type': 'boolean'}}, ['id', 'enabled']),
        tool('schedule_delete', '删除一个定时任务', {
            'id': {'type': 'string', 'maxLength': 40}}, ['id']),
        tool('preview_page', '给工作目录里的网页/图片生成站内预览链接，用户在浏览器打开看效果', {
            'path': {'type': 'string'}}, ['path']),
        # 记忆与设置：角色只能改自己的记忆；全局规则只给主控会话
        tool('memory_write', '把一条结论写进当前角色的长期记忆（默认画像记忆）。'
                             '改已有事实（称呼、偏好、参数变了）时必须把旧条目的关键词填进 replaces，'
                             '旧条目会被停用；同一条事实高度相似时直接覆盖那条，不会新增。'
                             '返回里带 similar（可能相关的旧条目 id）时，若这次改的就是它们，'
                             '把 id 填进 replaces 再写一次或 memory_forget 停用，别让新旧说法并存', {
            'text': {'type': 'string', 'maxLength': 600},
            'track': {'type': 'string', 'enum': ['profile', 'work']},
            'kind': {'type': 'string', 'enum': ['param', 'style', 'project', 'ban', 'workflow']},
            'value': {'type': 'string', 'maxLength': 240},
            'scope': {'type': 'string', 'enum': ['image', 'video', 'model3d', 'game', 'global']},
            'pinned': {'type': 'boolean'},
            'replaces': {'type': 'string', 'maxLength': 200,
                         'description': '这次要改掉的旧记忆：关键词或条目 id（如 role-d8dadd34），多个用逗号分隔'}}, ['text']),
        tool('memory_forget', '按关键词或条目 id 停用当前角色的记忆（不物理删除，页面可恢复）；改事实前也可以先用它停旧的。'
                              '只用于用户明确指出的那几条；不要自己批量清理记忆——整理重复/过时条目请让用户在记忆面板点「整理」', {
            'query': {'type': 'string', 'maxLength': 200}}, ['query']),
        tool('global_rule_write', '写一条所有角色共用的全局规则；只有主控会话能调', {
            'text': {'type': 'string', 'maxLength': 400}}, ['text']),
        tool('setting_update', '改工具级设置；目前只有工作目录 workdir（传空字符串清空）', {
            'workdir': {'type': 'string', 'maxLength': 500}}, ['workdir']),
        tool('persona_update', '改当前角色自己的设定与身份：名字、简介、岗位规则、标准、验收、分类、标签、习惯、性格维度、'
                              '对外身份、自述、装哪几个技能（含常驻/按需/关键词与关掉）、参考图、小人形象与视觉设定。'
                              '工具权限（MCP 服务、CLI、可信工具）不算「自己的信息」，改不了', {
            'name': {'type': 'string', 'maxLength': 100},
            'description': {'type': 'string', 'maxLength': 500},
            'prompt': {'type': 'string', 'maxLength': 16000},
            'standards': {'type': 'string', 'maxLength': 4000},
            'acceptance': {'type': 'string', 'maxLength': 4000},
            'category': {'type': 'string', 'maxLength': 40},
            'memory_auto': {'type': 'boolean'},
            'tags': {'type': 'array', 'maxItems': 3, 'items': {'type': 'string', 'maxLength': 12}},
            'habits': {'type': 'array', 'maxItems': 6, 'items': {'type': 'string', 'maxLength': 40}},
            'traits': {'type': 'array', 'maxItems': 4, 'items': {'type': 'integer'}},
            'identity': {'type': 'string', 'maxLength': 80},
            'public_face': {'type': 'string', 'maxLength': 80},
            'yuan': {'type': 'string', 'maxLength': 16},
            'avatar_style': {'type': 'string', 'enum': ['pixel', 'portrait']},
            'ref_images': {'type': 'array', 'maxItems': 3, 'items': {'type': 'string', 'maxLength': 500}},
            'look': {'type': 'object', 'description': '小人形象配色，键见角色面板；不认识的键会被丢掉'},
            'visual': {'type': 'object', 'description': '出图时的视觉身份设定；不认识的键会被丢掉'},
            'skill_bindings': {'type': 'array', 'maxItems': 24, 'items': {
                'type': 'object',
                'properties': {
                    'skill': {'type': 'string', 'maxLength': 64},
                    'mode': {'type': 'string', 'enum': ['pin', 'auto', 'keyword']},
                    'enabled': {'type': 'boolean'},
                    'reference': {'type': 'string', 'maxLength': 240},
                    'keywords': {'type': 'array', 'maxItems': 12, 'items': {'type': 'string', 'maxLength': 32}},
                },
                'required': ['skill'], 'additionalProperties': False}}}, []),
        tool('model_list', '列出已启用的对话/出图渠道和可用模型（不含密钥）', {}, []),
        tool('model_preference', '切换当前角色自己的首选对话或出图模型；provider 填 auto 跟随全局', {
            'kind': {'type': 'string', 'enum': ['chat', 'image']},
            'provider': {'type': 'string', 'maxLength': 64},
            'model': {'type': 'string', 'maxLength': 120}}, ['kind', 'provider']),
        tool('mcp_servers', '列出已配置的 MCP 服务和启用状态', {}, []),
        tool('mcp_toggle', '启用或停用某个 MCP 服务（只改开关，不动地址和凭据）', {
            'server_id': {'type': 'string', 'maxLength': 64},
            'enabled': {'type': 'boolean'}}, ['server_id', 'enabled']),
        # 完全访问档位才提供的两项：终端命令、联网抓取
        tool('shell_run', '在完全访问档位下执行一条本机命令，返回退出码与输出；每次都要用户批准', {
            'command': {'type': 'string', 'maxLength': 4000},
            'cwd': {'type': 'string', 'maxLength': 500},
            'timeout': {'type': 'integer', 'minimum': 1, 'maximum': 180}}, ['command']),
        tool('web_fetch', '在完全访问档位下抓取 http(s) 网页或接口，返回文本（截断）', {
            'url': {'type': 'string', 'maxLength': 2000},
            'max_chars': {'type': 'integer', 'minimum': 500, 'maximum': 20000}}, ['url']),
        # 通知与产物：AI 主动提醒；产物收进可交付目录并给链接
        tool('notify', '给用户发一条站内通知（页面铃铛）；同一会话每分钟最多 3 条', {
            'title': {'type': 'string', 'maxLength': 80},
            'body': {'type': 'string', 'maxLength': 600},
            'link': {'type': 'string', 'maxLength': 500}}, ['title']),
        tool('stage_file', '把工作目录里的文件复制到产物暂存区，返回可打开的链接（单文件 20 MB）', {
            'path': {'type': 'string', 'maxLength': 500},
            'name': {'type': 'string', 'maxLength': 120}}, ['path']),
        # 浏览器：受控窗口；open/snapshot/screenshot 只读，click/type 每次审批
        tool('browser_open', '在受控浏览器窗口打开一个 http(s) 网址，返回地址、标题和是否需要你接管', {
            'url': {'type': 'string', 'maxLength': 2048}}, ['url']),
        tool('browser_snapshot', '读取当前页面的可见正文和可操作元素（带 @序号），用于判断下一步点哪里', {
            'max_chars': {'type': 'integer', 'minimum': 500, 'maximum': 20000}}, []),
        tool('browser_click', '点击页面元素；selector 可直接填快照里的 @序号，也可填 CSS 选择器', {
            'selector': {'type': 'string', 'maxLength': 500}}, ['selector']),
        tool('browser_type', '在输入框里填文字；enter=true 填完回车', {
            'selector': {'type': 'string', 'maxLength': 500},
            'text': {'type': 'string', 'maxLength': 4000},
            'enter': {'type': 'boolean'}}, ['selector', 'text']),
        tool('browser_screenshot', '给当前页面截一张图，返回可打开的链接', {}, []),
    ]
    # 浏览器是「完全访问」才出现的档位能力，跟 openhanako 的分级一致
    try:
        from routers.ability_packs import access_level
        if access_level() != 'full':
            specs = [item for item in specs if not item['function']['name'].startswith('browser_')]
    except Exception:
        specs = [item for item in specs if not item['function']['name'].startswith('browser_')]
    return specs
