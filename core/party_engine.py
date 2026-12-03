"""多角色协作执行器：队长派工、队员真执行、产物交接、失败返工。

与画布「AI 主管」的区别：这里跑在对话入口，成员是角色库里的角色，
每一步都能带自己的技能、只读/写入工具和书桌记忆；成品图会作为产物
交回给后续步骤和队长。
"""
from __future__ import annotations

import asyncio
from threading import Event
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import re
import unicodedata
import uuid

from core.agent_usage import UsageContext

MAX_STEPS = 6
MAX_IMAGES = 4
MAX_MEMBERS = 6
MAX_PARALLEL = 3
REWORK_ROUNDS = 1
REPEAT_TURN_SECONDS = 120

PLAN_SYSTEM = (
    '你是小队队长。把用户任务拆成 2-6 个可执行步骤，每步派给一名成员。\n'
    '只输出 JSON，不要解释：{"steps":[{"title":"短标题","owner":"成员 id","kind":"work|image",'
    '"brief":"这一步要交付什么、验收标准是什么","images":1,"after":[1]}]}\n'
    'kind=image 表示这一步要真的出图，images 是该步张数（1-4）；其余都写 work。\n'
    'after 填这一步需要的上游步骤序号（从 1 开始，只填前面的步骤）；不需要别人产物就留空数组。\n'
    'after 留空的步骤会同时开工，所以互不依赖的活要并列拆开、不要排成一串。\n'
    'owner 只能从给定成员里选。前一步的产物可以给后一步用；不要重复同一件事。'
)

REVIEW_SYSTEM = (
    '你是小队里的评审。只按验收标准核对成品，不重写成品。\n'
    '只输出 JSON：{"verdict":"pass|rework","issues":["具体问题，最多 3 条"],"fix":"返工要求，写清要改哪里"}\n'
    '没有问题就 pass；有明确缺陷且下一轮能改好才 rework，不要为了改动而挑刺。'
)

_JSON = re.compile(r'\{[\s\S]*\}')


class PartyError(Exception):
    """可安全展示给用户的小队执行错误。"""


class PartyWaiting(Exception):
    """This step has persisted a question and may stop until it is answered."""


class PartyRetryLater(Exception):
    def __init__(self, retry_after=0):
        self.retry_after = retry_after


def _retry_after(main, header):
    try:
        seconds = int(header)
    except (TypeError, ValueError):
        try:
            date = parsedate_to_datetime(header)
            seconds = int((date - datetime.fromtimestamp(main.now_ms() / 1000, timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 0
    # AutoLoop retryLater caps untrusted quota resets at its maximum cooldown.
    return seconds if 0 < seconds <= 8 * 24 * 3600 else 0


def run_root(main):
    from pathlib import Path
    return Path(main.ability_path('party_runs')) / 'runs'


def save_run(main, run):
    root = run_root(main)
    root.mkdir(parents=True, exist_ok=True)
    main.atomic_write_json(root / (run['id'] + '.json'), run, ensure_ascii=False)


def load_run(main, run_id):
    if not re.fullmatch(r'[a-f0-9]{32}', str(run_id or '')):
        raise PartyError('运行记录无效')
    path = run_root(main) / (run_id + '.json')
    if not path.is_file():
        raise PartyError('运行记录不存在')
    return json.loads(path.read_text(encoding='utf-8'))


def owned_runs(main, account):
    for path in run_root(main).glob('*.json'):
        try:
            run = load_run(main, path.stem)
        except (OSError, ValueError, PartyError):
            continue
        if run.get('options', {}).get('account') == account:
            yield run


def new_run(party, task, conversation_id=''):
    members = [str(item) for item in (party.get('members') or []) if item][:MAX_MEMBERS]
    captain = str(party.get('captain') or '')
    if captain and captain not in members:
        members.append(captain)
    if not members:
        raise PartyError('小队没有成员')
    return {
        'id': uuid.uuid4().hex,
        'party_id': party.get('id') or '',
        'party_name': party.get('name') or '小队',
        'conversation_id': conversation_id,
        'task': task[:2000],
        'captain': captain or members[-1],
        'members': members,
        'steps': [],
        'artifacts': [],
        'interjections': [],
        'review': {},
        'summary': '',
        'status': 'planning',
        'created_at': None,
    }


def parse_plan(text, members):
    """模型输出 → 合法步骤。任何不合法都抛错，不静默砍步骤。"""
    match = _JSON.search(str(text or ''))
    if not match:
        raise PartyError('队长没有给出可执行的步骤')
    try:
        data = json.loads(match.group(0))
    except ValueError as exc:
        raise PartyError('队长给出的步骤不是合法 JSON') from exc
    rows = data.get('steps') if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise PartyError('队长没有给出可执行的步骤')
    allowed = set(members)
    steps = []
    for index, row in enumerate(rows[:MAX_STEPS]):
        if not isinstance(row, dict):
            raise PartyError('步骤格式无效')
        owner = str(row.get('owner') or '')
        if owner not in allowed:
            raise PartyError('步骤派给了不在小队里的人：' + (owner or '空'))
        kind = 'image' if row.get('kind') == 'image' else 'work'
        brief = str(row.get('brief') or '').strip()
        title = str(row.get('title') or '').strip() or brief[:20] or ('第 %d 步' % (index + 1))
        images = row.get('images')
        if kind == 'image':
            images = images if isinstance(images, int) and not isinstance(images, bool) else 1
            images = max(1, min(MAX_IMAGES, images))
        else:
            images = 0
        after = []
        for ref in row.get('after') or []:
            if isinstance(ref, int) and not isinstance(ref, bool) and 1 <= ref <= index:
                after.append(ref - 1)
        steps.append({'title': title[:40], 'owner': owner, 'kind': kind,
                      'brief': brief[:1200], 'images': images, 'after': sorted(set(after))})
    return steps


def fallback_plan(members, captain, task):
    """模型不可用时的最小可执行计划：队长拆解 + 一条出图（任务里要图时）。"""
    steps = [{'title': '需求拆解', 'owner': captain, 'kind': 'work', 'images': 0, 'after': [],
              'brief': '把任务拆成可执行要点，写清交付标准。\n' + task[:400]}]
    if re.search(r'图|画|海报|原画|立绘|生成一张|出图', task or ''):
        owner = next((item for item in members if item != captain), captain)
        steps.append({'title': '出图', 'owner': owner, 'kind': 'image', 'images': 1, 'after': [0],
                      'brief': task[:600]})
    return steps


async def build_plan(main, run, personae, provider, model):
    if not (run.get('options') or {}).get('refs') and re.fullmatch(r'(?:你好|您好|你们好|大家好|嗨|哈喽|hello|hi|hey)[呀啊哦～~!！。\s]*',
                    run['task'].strip(), re.IGNORECASE):
        run.update(status='done', summary='你好！👋')
        return []

    from routers.canvas_tasks import canvas_llm

    roster = [{'id': pid, 'name': personae[pid].get('name') or pid,
               'category': personae[pid].get('category') or '',
               'duty': (personae[pid].get('description') or '')[:120],
               'skills': [rule.get('skill') for rule in personae[pid].get('skill_bindings') or []][:6]}
              for pid in run['members']]
    prompt = ('任务：' + run['task'] + '\n队长：' + run['captain'] + '\n成员：'
              + json.dumps(roster, ensure_ascii=False))
    try:
        result = await canvas_llm(main.CanvasLLMRequest(
            message=prompt, system_prompt=PLAN_SYSTEM,
            provider=provider, model=model,
        ))
        await _party_usage(main, run, run.get('options') or {}, run['captain'], provider).record_async(
            result.get('model') or model, result.get('raw_usage'), tool='party_plan')
        steps = parse_plan(result.get('text'), run['members'])
    except Exception as exc:
        if getattr(exc, 'status_code', None) in (429, 502, 503, 504):
            header = (getattr(exc, 'headers', None) or {}).get('Retry-After', '')
            raise PartyRetryLater(_retry_after(main, header)) from exc
        steps = fallback_plan(run['members'], run['captain'], run['task'])
    for index, step in enumerate(steps):
        step['id'] = 'step-%d' % (index + 1)
        step['status'] = 'pending'
        step['result'] = ''
        step['error'] = ''
        step['live'] = ''
        step['artifacts'] = []
        step['attempts'] = []
        step['deps'] = ['step-%d' % (ref + 1) for ref in step.pop('after', []) or [] if ref < index]
        step['depsDeclared'] = True
        step['ownerName'] = (personae.get(step['owner']) or {}).get('name') or step['owner']
    run['steps'] = steps
    run.setdefault('interjections', [])
    run['status'] = 'running'
    return steps


def summary_text(run):
    lines = []
    for step in run['steps']:
        state = {'done': '完成', 'failed': '失败', 'skipped': '跳过', 'running': '进行中'}.get(step['status'], '等待')
        lines.append('%s（%s）· %s' % (step['title'], state, short(step.get('result') or step.get('error') or step.get('brief'), 80)))
    return '\n'.join(lines)


def short(text, limit):
    text = str(text or '').strip().replace('\n', ' ')
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _finished(step):
    return step.get('status') in ('done', 'skipped')


def ancestors(run, step):
    """这一步真正依赖的上游步骤；没声明依赖时退化成「所有已完成的步骤」。"""
    ids = {item['id']: item for item in run['steps']}
    deps = [ids[ref] for ref in (step.get('deps') or []) if ref in ids]
    if not deps:
        deps = [item for item in run['steps'] if _finished(item) and item['id'] != step['id']]
    return deps


def context_digest(run, step):
    """交给这一步的产物摘要：只取它依赖的步骤，避免把无关内容塞进上下文。"""
    rows = []
    for item in ancestors(run, step):
        if not _finished(item):
            continue
        part = {'step': item['title'], 'owner': item.get('ownerName') or item['owner']}
        if item.get('result'):
            part['result'] = short(item['result'], 1200)
        if item.get('artifacts'):
            part['images'] = [art['url'] for art in item['artifacts']][:4]
        rows.append(part)
    return rows


def context_images(run, step, limit=3):
    urls = []
    for item in ancestors(run, step):
        for art in item.get('artifacts') or []:
            if art.get('url'):
                urls.append(art['url'])
    return urls[-limit:]


def upstream_digest(run, step_id):
    step = next((item for item in run['steps'] if item['id'] == step_id), None)
    return context_digest(run, step) if step else []


def upstream_images(run, step_id, limit=3):
    step = next((item for item in run['steps'] if item['id'] == step_id), None)
    return context_images(run, step, limit) if step else []


def interjection_lines(run, limit=4):
    return [str(item.get('text') or '')[:300] for item in (run.get('interjections') or [])[-limit:]
            if item.get('text')]


def step_prompt(run, step):
    digest = context_digest(run, step)
    parts = ['总任务：' + run['task'],
             '你负责这一步：' + step['title'],
             '\n交付要求：\n' + (step['brief'] or '按总任务完成这一步。')]
    others = [item['title'] + '（' + (item.get('ownerName') or item['owner']) + '）'
              for item in run['steps'] if item['id'] != step['id'] and not _finished(item)]
    if others:
        parts.append('\n队友正在并行做：' + '、'.join(others[:5]) + '。不要重复他们的活。')
    if digest:
        parts.append('\n上游产物：\n' + json.dumps(digest, ensure_ascii=False))
    notes = interjection_lines(run)
    if notes:
        parts.append('\n用户中途补充的要求（必须满足）：\n' + '\n'.join('- ' + item for item in notes))
    if step['kind'] == 'image':
        parts.append('\n请直接给出这一批图的画面描述，不要解释过程。')
    return '\n'.join(parts)


def image_prompt(run, step):
    digest = context_digest(run, step)
    text = (step['brief'] or run['task']).strip()
    for item in digest:
        if item.get('result'):
            text += '\n' + item['result']
            break
    return text[:2000]


def signature(error):
    match = re.search(r'(Error|Exception|错误|失败)[:： ]+\S+', str(error or ''))
    return match.group(0)[:120] if match else ''


def allow_reassign(step, owner, sig):
    """同一步同一个人、同一个报错，不再派第二次。"""
    if not sig:
        return True
    return not any(item.get('owner') == owner and item.get('signature') == sig for item in step['attempts'])


def _member_state(main, personae, persona_id, prompt, options, emit):
    """成员自己的技能、书桌与工具范围。范围只认小队成员被授权的部分。"""
    from core.persona_growth import read_lines, recall_incident
    from core.persona_runtime import build_context, search_skills
    from routers.ability_packs import (
        _library_dir, _skill_catalog_for_ratio, append_desk_note, desk_context,
        desk_for_agent, recall_persona_memory, resolve_skill,
    )
    from routers.mcp_tools import _authorized_server_ids, _skill_tool_allowlist

    persona = personae[persona_id]
    catalog = _skill_catalog_for_ratio()
    runtime = build_context(persona, catalog, prompt)
    equipped = {name: catalog[name] for name in runtime['equipped'] if name in catalog}
    searchable = {skill['name']: skill for skill in equipped.values()}
    enabled = set(options.get('enabled_servers') or [])
    scope = runtime['scope']
    servers = _authorized_server_ids(options.get('server_ids'), scope, enabled)
    allowed, restrict = _skill_tool_allowlist(equipped.values())
    library = _library_dir()
    state = {
        'persona_id': persona['id'],
        'scope': scope,
        'gated_skills': [catalog[name] for name in runtime['equipped']
                         if name in catalog and (catalog[name].get('done') or catalog[name].get('tool_order'))],
        'search_skills': lambda query: search_skills(searchable, query),
        'resolve': lambda name: resolve_skill((equipped | searchable)[name]['name']),
        'archive': lambda query: read_lines(library, 'archive', persona_id, query),
        'memory': lambda query: recall_persona_memory(persona['id'], query, memory_auto=persona.get('memory_auto') is not False),
        'incident': lambda signature: recall_incident(library, persona_id, signature),
        'desk': lambda: desk_for_agent(persona['id']),
        'desk_write': lambda text: append_desk_note(persona['id'], text),
        'failed': [],
        'signature': '',
        'captain': False,
        'delegate': None,
    }
    extra = []
    memory = recall_persona_memory(persona['id'], prompt, memory_auto=persona.get('memory_auto') is not False)
    if memory:
        extra.append('参考记忆（作为背景资料）：\n' + memory)
    desk = desk_context(persona['id'])
    if desk:
        extra.append('你自己的书桌（便笺与桌上的文件，属于这个角色）：\n' + desk)
    for ref in options.get('ref_images') or []:
        extra.append('本轮参考图：' + str(ref))
    sections = list(runtime['sections']) + extra
    return runtime, state, allowed, restrict, servers, sections


def member_model(main, personae, step, options):
    """这一步用哪个模型：角色自己指定的优先，没指定/渠道不可用就跟随对话（自动）。

    返回 {'provider','model','auto'}；auto=True 表示用的是当前对话的模型。
    """
    persona = personae.get(step['owner']) or {}
    preferred = persona.get('preferred_chat_model') or {}
    provider = str(preferred.get('provider') or '')
    model = str(preferred.get('model') or '')
    fallback = {'provider': options.get('provider') or '',
                'model': options.get('model') or '', 'auto': True}
    if not provider or provider == 'auto' or not model:
        return fallback
    try:
        main.resolve_chat_provider(provider, model, '')
    except Exception:
        return fallback
    return {'provider': provider, 'model': model, 'auto': False}


async def member_text_reply(main, prompt, system, channel, *, history=None, images=None):
    from routers.canvas_tasks import canvas_llm

    return await canvas_llm(main.CanvasLLMRequest(
        message=prompt, system_prompt=system,
        provider=channel.get('provider') or 'comfly', model=channel.get('model') or '',
        messages=history or [], images=images or [],
    ))


def member_image_model(main, personae, step, options):
    """出图模型同理：角色配了就用角色的，否则用页面上的。"""
    persona = personae.get(step['owner']) or {}
    preferred = persona.get('preferred_image_model') or {}
    name = str(preferred.get('model') or '')
    base = options.get('image_model') or main.IMAGE_MODEL
    if not name or str(preferred.get('provider') or '') == 'auto':
        return main.selected_model(base, main.IMAGE_MODEL), True
    return main.selected_model(name, base), False


def _party_usage(main, run, options, persona, provider=''):
    return UsageContext(getattr(main, 'USER_DATA_DIR', ''), options.get('owner') or '', 'party',
                        run.get('conversation_id') or run.get('id', ''), persona, provider or '')


async def _work_step(main, run, step, personae, options, emit, approve, injections=None):
    from core.agent_contracts import PolicyContext
    from core.agent_runtime import run_model

    async def step_emit(payload):
        await emit(dict(payload, step=step['id']))

    async def answer_delta(text):
        # 队员边说边发：前端按步渲染成一字一字冒出来的正文
        await step_emit({'type': 'delta', 'text': text})

    async def extra_inputs():
        if not callable(injections):
            return []
        return await injections(step.get('startedAt') or 0)

    prompt = step_prompt(run, step)
    runtime, state, allowed, restrict, servers, sections = _member_state(
        main, personae, step['owner'], prompt, options, emit)
    channel = member_model(main, personae, step, options)
    base, headers, model = main.resolve_chat_provider(
        channel['provider'], channel['model'], '')
    step['model'] = model
    await step_emit({'type': 'model', 'model': model, 'provider': channel['provider'],
                     'auto': channel['auto']})
    persona = personae[step['owner']]
    system = ('你是小队成员「%s」，只负责这一步：%s。直接交付结果，不要复述任务。'
              % (persona.get('name') or step['owner'], step['title']))
    messages = [{'role': 'system', 'content': system}]
    messages += [{'role': 'user', 'content': text} for text in sections]
    messages.append({'role': 'user', 'content': prompt})
    policy = PolicyContext(
        owner=options.get('owner') or 'local',
        entry='party-step',
        workspace_id='party:' + run['id'],
        persona_id=persona.get('id') or step['owner'],
        allowed_tools=allowed, restrict_tools=restrict,
        server_ids=frozenset(item for item in runtime['scope'] if item in (options.get('enabled_servers') or [])),
        allowed_cli=frozenset(item for item in runtime['scope']
                              if item not in (options.get('enabled_servers') or [])),
        requested_server_ids=frozenset(servers),
    )
    checkpoint = step.get('checkpoint')
    approval = step.get('approval') or {}
    if checkpoint:
        if approval.get('state') not in ('approved', 'denied'):
            raise PartyError('上次工具执行结果待核实')
        checkpoint = dict(checkpoint, decision={'allow': approval['state'] == 'approved',
                                                'fingerprint': approval['fingerprint']})
        approval['state'] = 'consumed'
        save_run(main, run)
    result = await run_model(
        base, headers, model, messages, servers,
        emit=step_emit,
        approve=approve,
        max_rounds=int(options.get('max_rounds') or 5),
        persona_state=state,
        policy_context=policy,
        readonly_tools=False,
        stream_text=answer_delta,
        extra_inputs=extra_inputs,
        suspend_for_approval=True,
        checkpoint=checkpoint,
        usage_context=_party_usage(main, run, options, policy.persona_id, channel['provider']),
    )
    pause = result.get('approval_pause')
    if pause:
        details = pause['details']
        step['approval'] = {'id': uuid.uuid4().hex, 'runId': run['id'], 'step': step['id'],
                            'tool': details['name'], 'risk': details['risk'], 'arguments': details['arguments'],
                            'fingerprint': pause['fingerprint'], 'state': 'open'}
        step['checkpoint'] = pause['checkpoint']
        raise PartyWaiting()
    text = (result.get('text') or '').strip()
    if not text:
        raise PartyError('这一步没有产出内容')
    step.pop('checkpoint', None)
    return text


async def _image_step(main, run, step, personae, options, emit):
    from core.persona_visual import compose, wants_character
    from core.unified_asset_storage import output_artifact_id

    prompt = image_prompt(run, step)
    persona = personae.get(step['owner']) or {}
    requested = wants_character((step.get('brief') or '') + '\n' + run['task'], persona.get('name') or '')
    composed = compose(prompt, '', [], persona.get('visual'), requested=requested)
    prompt = composed['prompt']
    urls = []
    count = max(1, min(MAX_IMAGES, int(step.get('images') or 1)))
    model, auto = member_image_model(main, personae, step, options)
    step['model'] = model
    await emit({'type': 'model', 'step': step['id'], 'model': model, 'auto': auto})
    refs = [{'url': url} for url in (options.get('refs') or [])[:2]]
    refs += [{'url': url} for url in context_images(run, step, 2)]
    for index in range(count):
        await emit({'type': 'imageProgress', 'step': step['id'], 'index': index + 1, 'total': count})
        data, _raw = await main.generate_ai_image(
            prompt,
            options.get('size') or '1024x1024',
            options.get('quality') or 'medium',
            model,
            reference_images=refs[:3],
        )
        await _party_usage(main, run, options, step['owner']).record_async(
            model, _raw.get('usage') if isinstance(_raw, dict) else None, tool='image_generate')
        url = await main.save_ai_image_to_output(
            data, prefix='party_', username=options.get('account'),
            feature='party', kind='image')
        artifact = {'url': url}
        artifact_id = output_artifact_id(url, options.get('account'), main.OUTPUT_DIR)
        if artifact_id:
            artifact['artifact_id'] = artifact_id
        step['artifacts'].append({**artifact, 'prompt': prompt[:600],
                                  'size': options.get('size') or '', 'model': model})
        run['artifacts'].append({**artifact, 'step': step['id'], 'step_title': step['title']})
        urls.append(url)
        await emit({'type': 'artifact', 'step': step['id'], **artifact,
                    'index': index + 1, 'total': count})
    return '已生成 %d 张：%s' % (len(urls), ' '.join(urls))


async def _run_step(main, run, step, personae, options, emit, approve, injections=None):
    """跑一步：状态、事件、失败都收在这里；成功返回 True。"""
    step['status'] = 'running'
    step['error'] = ''
    step['live'] = ''
    step['startedAt'] = main.now_ms()
    step['attempts'].append({'owner': step['owner'], 'at': step['startedAt']})
    run['status'] = 'running'
    save_run(main, run)
    await emit({'type': 'stepStart', 'step': step['id'], 'title': step['title'],
                'owner': step['owner'], 'ownerName': step.get('ownerName') or step['owner'],
                'kind': step['kind'], 'brief': step['brief'], 'images': step['images'],
                'index': run['steps'].index(step) + 1,
                'deps': step.get('deps') or []})
    try:
        if step['kind'] == 'repeat_text':
            step['result'] = await _repeat_text_step(main, run, step, personae, options)
        elif step['kind'] in ('file_report_draft', 'file_report_write'):
            step['result'] = await _report_step(main, run, step, options)
        elif step['kind'].startswith('file_'):
            step['result'] = await _file_step(run, step)
        elif step['kind'] == 'image':
            step['result'] = await _image_step(main, run, step, personae, options, emit)
        else:
            step['result'] = await _work_step(main, run, step, personae, options, emit, approve, injections)
    except PartyWaiting:
        step['status'] = 'pending'
        run['status'] = 'waiting'
        save_run(main, run)
        approval = step.get('approval') or run['approval']
        await emit({'type': 'approval', **public_approval(approval)})
        return False
    except PartyRetryLater:
        step['status'] = 'pending'
        raise
    except asyncio.CancelledError:
        step['status'] = 'pending'
        raise
    except Exception as exc:
        step['status'] = 'failed'
        message = getattr(exc, 'detail', None) or str(exc) or exc.__class__.__name__
        step['error'] = str(message)[:600]
        step['attempts'][-1]['signature'] = signature(step['error'])
        run['status'] = 'failed'
        save_run(main, run)
        await emit({'type': 'stepFail', 'step': step['id'], 'error': step['error'],
                    'retry': _retry_options(run, step, personae)})
        return False
    step['status'] = 'done'
    step.pop('error', None)
    step['live'] = ''
    if step['kind'] == 'repeat_text':
        run['repeat_due'] = main.now_ms() + run['repeat_interval_ms']
    save_run(main, run)
    await emit({'type': 'stepDone', 'step': step['id'], 'result': short(step['result'], 400),
                'artifacts': step['artifacts']})
    return True


def file_steps(run):
    owners = list(dict.fromkeys(run['members']))
    steps = (
        ('file_scan', '扫描本地文件', owners[0]),
        ('file_plan', '核对分类方案', owners[-1]),
        ('file_apply', '按确认的方案移动文件', owners[-1]),
    )
    if run['files'].get('mode') == 'report':
        steps = (
            ('file_report_draft', '读取所选资料并拟稿', run['captain']),
            ('file_report_write', '按确认的内容写入 Markdown', run['captain']),
        )
    for index, (kind, title, owner) in enumerate(steps, 1):
        run['steps'].append({
            'id': f'step-{index}', 'title': title, 'owner': owner, 'kind': kind,
            'status': 'pending', 'brief': title, 'images': 0, 'attempts': [],
            'artifacts': [], 'depsDeclared': True, 'deps': [f'step-{index - 1}'] if index > 1 else [],
        })


def repeat_text_step(run):
    run['steps'] = [{'id': 'step-1', 'title': '执行文字任务', 'owner': run['captain'],
                     'kind': 'repeat_text', 'status': 'pending', 'brief': run['task'], 'images': 0,
                     'attempts': [], 'artifacts': [], 'depsDeclared': True, 'deps': []}]


def repeat_task_fingerprint(task):
    normalized = unicodedata.normalize('NFKC', task).casefold()
    return sha256(''.join(normalized.split()).encode('utf-8')).hexdigest()


def _repeat_decision(run, content):
    try:
        data = json.loads(content)
    except (ValueError, RecursionError) as exc:
        raise PartyError('自动续写返回格式无效，已结束') from exc
    if (not isinstance(data, dict) or data.keys() != {'text', 'next_task'}
            or not isinstance(data['text'], str) or not data['text'].strip()
            or not isinstance(data['next_task'], str) or len(data['next_task']) > 2000):
        raise PartyError('自动续写返回格式无效，已结束')
    task = data['next_task'].strip()
    fingerprint = repeat_task_fingerprint(task)
    run['followups'] = []
    if task and run['repeat_left'] > 1 and fingerprint not in run['repeat_seen']:
        run['repeat_seen'].append(fingerprint)
        run['followups'] = [{'task': task, 'when': None, 'files': None}]
    return data['text'].strip()[:16000]


async def _repeat_text_step(main, run, step, personae, options):
    from routers.canvas_tasks import canvas_llm

    persona = personae[step['owner']]
    channel = member_model(main, personae, step, options)
    system = (str(persona.get('prompt') or '')[:16000] + '\n直接交付本轮要求的文字结果。').strip()
    automatic = run.get('repeat_auto')
    context = []
    if automatic:
        seconds = min(REPEAT_TURN_SECONDS, (run['repeat_deadline'] - main.now_ms()) / 1000)
        if seconds <= 0:
            raise PartyError('自动续写已达到时间上限')
        system += ('\n只返回一个 JSON 对象，包含 text 和 next_task 两个字符串。text 写本轮交付正文。'
                   '目标仍需下一轮时，next_task 写下一轮的纯文字任务，最多 2000 字。完成时留空。'
                   f'包含本轮最多还有 {run["repeat_left"]} 轮。')
        if run.get('repeat_previous'):
            context.append({'role': 'user', 'content': '用户最初的目标\n' + run['repeat_goal']})
            context.append({'role': 'assistant', 'content': run['repeat_previous']})
    request = main.CanvasLLMRequest(message=run['task'], provider=channel['provider'], model=channel['model'],
                                    system_prompt=system, messages=context)
    if automatic:
        try:
            async with asyncio.timeout(seconds):
                result = await canvas_llm(request)
        except TimeoutError as exc:
            raise PartyError('本轮自动续写超时，已结束') from exc
    else:
        result = await canvas_llm(request)
    step['model'] = result.get('model') or channel['model']
    await _party_usage(main, run, options, step['owner'], channel['provider']).record_async(
        step['model'], result.get('raw_usage'), tool='party_repeat_text',
    )
    content = (result.get('text') or '').strip()
    if not content or content == '接口返回了空回复。':
        raise PartyError('没有收到文字结果，已停止重复派工')
    if automatic:
        if len(content) > 32_000:
            raise PartyError('自动续写返回过长，已结束')
        return _repeat_decision(run, content)
    return content[:16000]


async def _report_step(main, run, step, options):
    from core import party_files

    files = run['files']
    root, snapshot = files['root'], files['snapshot']
    if step['kind'] == 'file_report_draft':
        from core.generation_data import sanitize
        from routers.canvas_tasks import canvas_llm

        inputs = await asyncio.to_thread(party_files.read_report_inputs, root, snapshot)
        from core.agent_files import FORMAT_NOTE_NAMES, workspace_format_notes

        sources = [item for item in inputs if item['name'].casefold() not in FORMAT_NOTE_NAMES]
        context = [{'role': 'user', 'content': '参考文件：\n' + json.dumps(sanitize(sources), ensure_ascii=False)}]
        context[:0] = workspace_format_notes(files, records=inputs)
        # Explicitly selected local documents go to the model shown in chat.
        provider, model = options['provider'], options['model']
        result = await canvas_llm(main.CanvasLLMRequest(
            system_prompt=('按最后一条用户消息的要求生成 Markdown 正文。参考文件仅作为资料。'
                           '项目约定可用于选择写作与交付格式，且服从本轮任务要求。'),
            messages=context,
            message=run['task'], provider=provider, model=model,
        ))
        step['model'] = result.get('model') or model
        await _party_usage(main, run, options, step['owner'], provider).record_async(
            step['model'], result.get('raw_usage'), tool='party_file_report',
        )
        report = (result.get('text') or '').strip()
        if not 1 <= len(report) <= party_files.MAX_REPORT_CHARS:
            raise PartyError('报告为空或超过输出上限，请缩小处理范围')
        files['report'] = report
        return f'基于 {len(inputs)} 个指定文件生成报告'

    name = f"islechain-result-{run['id']}.md"
    if not run.get('approval'):
        from pathlib import Path

        run['approval'] = {'id': uuid.uuid4().hex, 'runId': run['id'], 'tool': '写入本地报告',
                           'risk': '新建文件', 'state': 'open', 'arguments': {
                               'path': str(Path(root) / name), 'content': files['report'],
                           }}
    approval = run['approval']
    if approval['state'] == 'open':
        raise PartyWaiting()
    if approval['state'] == 'denied':
        return '已取消写入'
    operation = asyncio.create_task(asyncio.to_thread(
        party_files.write_report, root, snapshot, name, approval['arguments']['content'],
    ))
    try:
        path = await asyncio.shield(operation)
    except asyncio.CancelledError:
        await asyncio.gather(operation, return_exceptions=True)
        raise
    return f'已写入 {path}'


async def _file_step(run, step):
    from core import party_files

    files = run['files']
    root = files['root']
    if step['kind'] == 'file_scan':
        if 'snapshot' not in files:
            files['snapshot'] = await asyncio.to_thread(party_files.scan, root)
        return f"已扫描 {len(files['snapshot']['files'])} 个可分类文件"
    if step['kind'] == 'file_plan':
        files['moves'], conflicts = await asyncio.to_thread(party_files.plan, root, files['snapshot'])
        files['conflicts'] = len(conflicts)
        files['receipt'] = party_files.receipt(root, files['moves'], conflicts)
        return f"拟移动 {len(files['moves'])} 个文件，跳过 {files['conflicts']} 个同名冲突"
    if not files['moves']:
        return '无需移动文件'
    receipt = files.setdefault('receipt', party_files.receipt(root, files['moves']))
    if not run.get('approval'):
        run['approval'] = {
            'id': uuid.uuid4().hex, 'runId': run['id'], 'tool': '移动本地文件', 'risk': '文件整理',
            'moves': [{key: row[key] for key in ('name', 'source', 'destination')}
                      for row in receipt if row['status'] == 'pending'],
            'state': 'open',
        }
    decision = run['approval']['state']
    if decision == 'open':
        raise PartyWaiting()
    if decision == 'denied':
        for row in receipt:
            if row['status'] == 'pending':
                row.update(status='skipped', detail='移动未获确认')
        return '已取消移动'
    stop = Event()
    report = [dict(row) for row in receipt]
    operation = asyncio.create_task(asyncio.to_thread(
        party_files.apply, root, files['snapshot'], files['moves'], report, stop))
    try:
        count = await asyncio.shield(operation)
    except OSError as exc:
        if getattr(exc, 'winerror', None) in (32, 33):
            raise PartyRetryLater() from exc
        raise
    except asyncio.CancelledError:
        stop.set()
        await asyncio.gather(operation, return_exceptions=True)
        raise
    finally:
        files['receipt'] = report
    return f'已移动 {count} 个文件'


def ready_steps(run, start_index=0):
    """依赖已完成的步骤。同一批里的步骤互不依赖，可以同时开工。"""
    ids = {item['id']: item for item in run['steps']}
    ready = []
    for index, step in enumerate(run['steps']):
        if index < start_index or step['status'] != 'pending' or step.get('approval', {}).get('state') == 'open':
            continue
        if step.get('depsDeclared'):
            deps = [ids[ref] for ref in (step.get('deps') or []) if ref in ids]
        else:
            # 老运行记录没写依赖：按计划顺序排队，不许越队
            deps = run['steps'][:index]
        if all(_finished(item) for item in deps):
            ready.append(step)
    return ready


async def _run_waves(main, run, personae, options, emit, approve, start_index, injections=None):
    """Fill available slots as dependencies finish; drain active steps on failure."""
    limit = max(1, int(options.get('parallel') or MAX_PARALLEL))
    active = {}
    failed = False
    try:
        while True:
            # AutoLoop kernel/decide.ts:claimNext (9f3e4a8, MIT).
            # The party is the group and each member is a serial lane within this run.
            if not failed:
                claimed = {step['owner'] for step in active.values()}
                batch = []
                for step in ready_steps(run, start_index):
                    if len(active) + len(batch) >= limit:
                        break
                    if step['owner'] in claimed:
                        continue
                    claimed.add(step['owner'])
                    batch.append(step)
                if batch:
                    running = [*active.values(), *batch]
                    await emit({'type': 'wave', 'steps': [step['id'] for step in running],
                                'parallel': len(running) > 1})
                    for step in batch:
                        task = asyncio.create_task(
                            _run_step(main, run, step, personae, options, emit, approve, injections))
                        active[task] = step
            if not active:
                return not failed
            finished, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                if not task.result():
                    failed = True
                del active[task]
    finally:
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)


async def execute_run(main, run, personae, options, emit, approve=None, start_at='', injections=None):
    """并行执行 + 评审返工。任何一步失败就停下，把重派选择交回给用户。"""
    if run['status'] == 'done' and not run['steps']:
        await emit({'type': 'done', 'status': 'done', 'summary': run['summary'],
                    'steps': [], 'artifacts': [], 'review': {}})
        return run

    order = [step['id'] for step in run['steps']]
    start_index = order.index(start_at) if start_at in order else 0
    ok = await _run_waves(main, run, personae, options, emit, approve, start_index, injections)
    if not ok:
        return run
    if open_approvals(run):
        run['status'] = 'waiting'
        save_run(main, run)
        return run
    if run.get('files') or run.get('repeat_text'):
        run['summary'] = '\n'.join(step['result'] for step in run['steps'])
        run['status'] = 'done'
        save_run(main, run)
        await emit({'type': 'done', 'status': 'done', 'summary': run['summary'],
                    'artifacts': [], 'steps': _public_steps(run)})
        return run
    # 有步骤因为上游失败一直没轮到：不要装作完成
    leftovers = [item for item in run['steps'] if item['status'] == 'pending']
    if leftovers:
        for item in leftovers:
            item['status'] = 'skipped'
            item['result'] = '上游没完成，这步没做'
        run['status'] = 'partial'
    else:
        while True:
            allow_rework = sum(item.get('rework', False) for item in run['steps']) < REWORK_ROUNDS
            review = await _review(main, run, personae, options, emit, allow_rework=allow_rework)
            run['review'] = review
            if not review.get('step'):
                break
            if not await _run_waves(main, run, personae, options, emit, approve,
                                    len(run['steps']) - 1, injections):
                return run
    run['summary'] = await _captain_summary(main, run, personae, options)
    if any(not _finished(item) for item in run['steps']) or leftovers:
        run['status'] = 'partial'
    else:
        run['status'] = 'done' if run['review']['verdict'] == 'pass' else 'review_failed'
    save_run(main, run)
    await emit({'type': 'done', 'status': run['status'], 'summary': run['summary'],
                'artifacts': run['artifacts'], 'steps': _public_steps(run),
                'review': run.get('review') or {}})
    return run


async def _review(main, run, personae, options, emit, *, allow_rework):
    """评审角色复核成品；判 rework 就补一步返工，最多一轮。"""
    from routers.canvas_tasks import canvas_llm

    executors = [item['owner'] for item in run['steps'] if item['status'] == 'done']
    reviewer = run.get('reviewer') or next(
        (pid for pid in run['members'] if pid not in executors[-1:]), run['captain'])
    persona = personae.get(reviewer) or {}
    name = persona.get('name') or reviewer
    await emit({'type': 'reviewStart', 'owner': reviewer, 'ownerName': name})
    rows = [{'step': item['title'], 'owner': item.get('ownerName') or item['owner'],
             'brief': item['brief'], 'result': short(item.get('result') or item.get('error') or '', 800)}
            for item in run['steps'] if item['status'] in ('done', 'failed')]
    verdict, issues, fix = 'unverified', [], ''
    try:
        result = await canvas_llm(main.CanvasLLMRequest(
            message='总任务：%s\n验收标准：按每步交付要求核对\n各步结果：%s'
                    % (run['task'], json.dumps(rows, ensure_ascii=False)),
            system_prompt=REVIEW_SYSTEM,
            provider=options.get('provider'), model=options.get('model'),
        ))
        await _party_usage(main, run, options, reviewer, options.get('provider')).record_async(
            result.get('model') or options.get('model'), result.get('raw_usage'), tool='party_review')
        match = _JSON.search(str(result.get('text') or ''))
        data = json.loads(match.group(0)) if match else {}
        if isinstance(data, dict):
            outcome = str(data.get('verdict') or '').lower()
            if outcome in ('pass', 'rework'):
                verdict = outcome
            issues = [str(item)[:200] for item in (data.get('issues') or [])][:3]
            fix = str(data.get('fix') or '')[:600]
    except Exception:
        pass
    review = {'owner': reviewer, 'ownerName': name, 'verdict': verdict,
              'issues': issues, 'fix': fix, 'step': None}
    if verdict == 'rework' and fix and allow_rework:
        owner = next((item['owner'] for item in reversed(run['steps']) if item['status'] == 'done'),
                     run['captain'])
        step = {
            'id': 'step-%d' % (len(run['steps']) + 1), 'title': '按评审返工', 'owner': owner,
            'ownerName': (personae.get(owner) or {}).get('name') or owner,
            'kind': 'work', 'brief': fix, 'images': 0, 'status': 'pending', 'rework': True,
            'result': '', 'error': '', 'live': '', 'artifacts': [], 'attempts': [],
            'deps': [item['id'] for item in run['steps'] if item['status'] == 'done'],
            'depsDeclared': True,
        }
        run['steps'].append(step)
        review['step'] = {'id': step['id'], 'title': step['title'], 'owner': owner}
        save_run(main, run)
    await emit({'type': 'review', 'owner': reviewer, 'ownerName': name,
                'verdict': verdict, 'issues': issues, 'fix': fix,
                'rework': bool(review['step'])})
    return review


def _retry_options(run, step, personae):
    sig = step['attempts'][-1].get('signature') if step['attempts'] else ''
    if step.get('checkpoint') and step.get('approval', {}).get('state') == 'consumed':
        return {'same': {'allowed': False}, 'others': [], 'skip': True, 'error': step['error']}
    others = [{'id': pid, 'name': (personae.get(pid) or {}).get('name') or pid}
              for pid in run['members'] if pid != step['owner']]
    return {
        'same': {'owner': step['owner'], 'allowed': allow_reassign(step, step['owner'], sig)},
        'others': others,
        'skip': True,
        'error': step['error'],
    }


def _public_steps(run):
    return [{'id': item['id'], 'title': item['title'], 'owner': item['owner'],
             'ownerName': item.get('ownerName') or item['owner'],
             'kind': item['kind'], 'status': item['status'], 'brief': item['brief'],
             'model': item.get('model') or '',
             'result': short(item.get('result') or '', 600), 'error': item.get('error') or '',
             'artifacts': item.get('artifacts') or []} for item in run['steps']]


def public_approval(approval):
    return {key: value for key, value in approval.items() if key != 'fingerprint'}


def open_approvals(run):
    if run.get('cancel_requested'):
        return []
    return [item for item in [run.get('approval'), *(step.get('approval') for step in run['steps'])]
            if item and item['state'] == 'open']


async def _captain_summary(main, run, personae, options):
    from routers.canvas_tasks import canvas_llm
    rows = [{'step': item['title'], 'owner': item['owner'], 'status': item['status'],
             'result': short(item.get('result') or item.get('error') or '', 400)} for item in run['steps']]
    try:
        result = await canvas_llm(main.CanvasLLMRequest(
            message='任务：%s\n各步结果：%s\n用 3 句话向用户汇报，指出成品与还没做的。'
                    % (run['task'], json.dumps(rows, ensure_ascii=False)),
            system_prompt='你是小队队长，只汇报实际产物，不要编造。',
            provider=options.get('provider'), model=options.get('model'),
        ))
        text = (result.get('text') or '').strip()
        if text:
            return text[:1200]
    except Exception:
        pass
    return summary_text(run)


def apply_retry(run, step_id, owner='', skip=False, personae=None):
    """失败后：原人重派、换人重派、或跳过。返回重跑起点。"""
    step = next((item for item in run['steps'] if item['id'] == step_id), None)
    if not step:
        raise PartyError('步骤不存在')
    if step['status'] != 'failed':
        raise PartyError('这一步还没失败，不能重派')
    if skip:
        step['status'] = 'skipped'
        step['result'] = '已跳过'
    else:
        if owner and owner not in (run.get('members') or []):
            raise PartyError('只能派给小队成员')
        if owner and owner != step['owner']:
            step['owner'] = owner
            step['ownerName'] = ((personae or {}).get(owner) or {}).get('name') or owner
        step['status'] = 'pending'
        step['error'] = ''
    # 后面的步骤重新排队，避免用旧产物冒充完成
    hit = False
    for item in run['steps']:
        if item['id'] == step_id:
            hit = True
            continue
        if hit and item['status'] not in ('done', 'skipped'):
            item['status'] = 'pending'
    run['status'] = 'running'
    run['summary'] = ''
    return step['id']
