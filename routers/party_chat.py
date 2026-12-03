"""多角色协作：对话入口的队长派工与队员执行。

前缀: /api/party
"""
import asyncio
from datetime import datetime
from hashlib import sha256
import json
import logging
import re
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import main as _main
from core import party_engine
from routers.ability_packs import resolve_persona, trial_context
from routers.persona_system import PartyQuickRun, _parties, execute_party_run, latest_party_run

router = APIRouter()

_PENDING = {}
_LIVE = {}
_QUEUED = {}
_MAX_ACTIVE = 3
_MAX_HOPS = 8
_SCHEDULE_WAKE = None
_LOG = logging.getLogger(__name__)


class PartyRef(BaseModel):
    url: str = ""


class PartyTurn(BaseModel):
    party_id: str
    message: str = ""
    conversation_id: str = ""
    reference_images: list[PartyRef] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    image_model: str = ""
    size: str = "1024x1024"
    quality: str = "medium"
    server_ids: list[str] | None = None
    max_rounds: int = 5
    dispatch: bool = False
    request_id: str = Field(default='', pattern=r'^[a-zA-Z0-9_-]{0,80}$')


class QuickPartyTurn(BaseModel):
    party_id: str
    quick_run: PartyQuickRun


class PartyRetry(BaseModel):
    run_id: str
    step_id: str
    owner: str = ""
    skip: bool = False


class PartyApprove(BaseModel):
    id: str
    allow: bool = False
    run_id: str = ''


class PartyInterject(BaseModel):
    run_id: str
    message: str = ""


class PersonaModel(BaseModel):
    persona_id: str
    provider: str = ""
    model: str = ""
    kind: str = "chat"


def _party(party_id):
    for row in _parties():
        if row.get('id') == party_id:
            return row
    raise HTTPException(404, '小队不存在')


def _members(party):
    ids = [str(item) for item in party.get('members') or [] if item]
    if party.get('captain') and party['captain'] not in ids:
        ids.append(party['captain'])
    if not ids:
        raise HTTPException(422, '小队没有成员')
    personae = {}
    for pid in ids[:party_engine.MAX_MEMBERS]:
        persona = resolve_persona(pid)
        if not persona:
            raise HTTPException(409, '小队成员已移除：' + pid)
        personae[pid] = persona
    return list(personae), personae


def _options(payload, party, personae):
    from routers.chat import enabled_server_ids
    refs = [ref.url for ref in payload.reference_images if ref.url]
    return {
        'provider': payload.provider or 'comfly',
        'model': payload.model,
        'image_model': payload.image_model,
        'size': payload.size,
        'quality': payload.quality,
        'server_ids': payload.server_ids,
        'enabled_servers': enabled_server_ids(),
        'max_rounds': payload.max_rounds,
        'refs': refs,
        'owner': _main.account_dirname(),
        'account': _main.account_dirname(),
    }


def _public_run(run):
    status = 'cancelling' if run.get('cancel_requested') and run['status'] != 'cancelled' else run['status']
    return {
        'id': run['id'], 'party_id': run.get('party_id'), 'party_name': run.get('party_name'),
        'status': status, 'task': run['task'], 'summary': run.get('summary') or '',
        'steps': party_engine._public_steps(run), 'artifacts': run.get('artifacts') or [],
        'captain': run.get('captain'), 'members': run.get('members'),
        'review': run.get('review') or {},
        'approval': run.get('approval') or {},
        'approvals': [party_engine.public_approval(item) for item in party_engine.open_approvals(run)],
        'scheduled_at': run.get('scheduled_at'),
        'not_before': run.get('not_before') if run['status'] == 'queued' else None,
        'file_receipt': run.get('files', {}).get('receipt') or [],
    }


def _publish_run_status(run):
    owner = run['options'].get('owner')
    if owner:
        _main.AGENT_RUN_STORE.event_bus.publish('party', 'party_run_updated', run['id'], owner=owner)


def _approver(run_id, account, emit):
    async def approve(request):
        approval_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        _PENDING[approval_id] = (account, future)
        await emit({'type': 'approval', 'id': approval_id, 'runId': run_id,
                          'tool': request.get('tool') or request.get('name') or '',
                          'risk': request.get('risk') or '',
                          'arguments': request.get('arguments') or {}})
        try:
            granted = await asyncio.wait_for(future, timeout=120)
            return {'granted': bool(granted)}
        except asyncio.TimeoutError:
            await emit({'type': 'approvalTimeout', 'id': approval_id})
            return {'granted': False}
        finally:
            _PENDING.pop(approval_id, None)
    return approve


def _save_message(run):
    account = run['options']['account']
    conversation = _main.load_conversation(account, run['conversation_id'])
    assistant = {
        'id': run['assistant_id'], 'role': 'assistant',
        'content': run.get('summary') or party_engine.summary_text(run),
        'created_at': run.get('created_at') or _main.now_ms(),
        'image_urls': [item['url'] for item in run.get('artifacts') or [] if item.get('url')],
        'party': {**_public_run(run), 'run_id': run['id']},
    }
    messages = conversation['messages']
    index = next((i for i, item in enumerate(messages) if item.get('id') == assistant['id']), None)
    if index is not None:
        messages[index] = assistant
    else:
        user_index = next((i for i, item in enumerate(messages) if item.get('id') == run.get('user_id')), None)
        messages.insert(user_index + 1 if user_index is not None else len(messages), assistant)
    conversation['updated_at'] = _main.now_ms()
    _main.save_conversation(account, conversation)


def _start(run):
    options = run['options']
    live = {'inject': asyncio.Queue(), 'events': set(), 'run': run}
    _LIVE[run['id']] = live
    async def emit(payload):
        for queue in live['events']:
            queue.put_nowait(payload)

    async def injections(since_at=0):
        """只把这一步开工之后收到的插话塞进当前回合，避免和提示词里的重复。"""
        out = []
        while True:
            try:
                entry = live['inject'].get_nowait()
            except asyncio.QueueEmpty:
                break
            if int(entry.get('at') or 0) > int(since_at or 0):
                out.append(entry.get('text') or '')
        return [item for item in out if item]

    async def worker():
        live['started'] = True
        try:
            if run.get('cancel_requested'):
                return
            _, personae = _members(_party(run['party_id']))
            if not run.get('files') and not run.get('repeat_text'):
                from routers.chat import enabled_server_ids
                options['enabled_servers'] = enabled_server_ids()
            run['summary'] = ''
            run['status'] = 'planning' if not run['steps'] else 'running'
            party_engine.save_run(_main, run)
            if not run['steps']:
                await party_engine.build_plan(_main, run, personae, options['provider'], options['model'])
                party_engine.save_run(_main, run)
                await emit({'type': 'plan', 'plan': party_engine._public_steps(run)})
            await party_engine.execute_run(
                _main, run, personae, options,
                emit=emit,
                approve=_approver(run['id'], options['account'], emit),
                start_at=run.pop('start_at', ''),
                injections=injections)
        except asyncio.CancelledError:
            raise
        except party_engine.PartyRetryLater as exc:
            attempts = run.get('retry_count', 0) + 1
            run['retry_count'] = attempts
            if run.get('repeat_text') or attempts >= 3:
                for step in run['steps']:
                    if step['status'] == 'pending' and step['attempts']:
                        step.update(status='failed', error='暂时不可用，已停止自动重试')
                        break
                summary = ('本轮未完成，已停止重复派工。' if run.get('repeat_text') else
                           '连续三次暂时不可用，已停止自动重试。')
                run.update(status='failed', summary=summary)
            else:
                # AutoLoop retryLater: keep the same run and honor cooldown or exponential backoff.
                delay = max(min(5 * 60 * 2 ** (attempts - 1), 60 * 60), exc.retry_after)
                run.update(status='queued', not_before=_main.now_ms() + delay * 1000,
                           summary='暂时不可用，已安排重试。')
                _QUEUED[run['id']] = run
        except Exception as exc:
            run.update(status='failed', summary='小队执行失败，请查看任务记录。')
            _LOG.exception('Party run failed: %s', run['id'])
            await emit({'type': 'error', 'error': str(getattr(exc, 'detail', '') or exc)[:400]})
        finally:
            try:
                if run.get('cancel_requested'):
                    _finish_cancellation(run)
                party_engine.save_run(_main, run)
                _save_message(run)
                _publish_run_status(run)
                if run['status'] == 'done':
                    _enqueue_followup(run)
                await emit({'type': 'message', 'id': run['assistant_id'], 'run': _public_run(run)})
            except Exception:
                _LOG.exception('Could not publish party run %s', run['id'])
            finally:
                await emit(None)
                _LIVE.pop(run['id'], None)
                _wake_queue()

    live['task'] = asyncio.create_task(worker())
    return live


def pump_queue():
    now = _main.now_ms()
    # AutoLoop claimNext: one active run per conversation and bounded worker capacity.
    active = {(item['run']['options']['account'], item['run']['conversation_id']) for item in _LIVE.values()}
    folders = {item['run']['files']['root'].casefold() for item in _LIVE.values() if item['run'].get('files')}
    for run_id, run in list(_QUEUED.items()):
        if len(_LIVE) >= _MAX_ACTIVE:
            return
        lane = (run['options']['account'], run['conversation_id'])
        directory = run.get('files', {}).get('root', '').casefold()
        if lane in active or directory in folders or (run.get('not_before') or 0) > now:
            continue
        del _QUEUED[run_id]
        _start(run)
        active.add(lane)
        if directory:
            folders.add(directory)
    timers = [run['not_before'] for run in _QUEUED.values() if (run.get('not_before') or 0) > now]
    return (min(timers) - now) / 1000 if timers else None


def set_schedule_wake(wake):
    global _SCHEDULE_WAKE
    _SCHEDULE_WAKE = wake


def _wake_queue():
    (_SCHEDULE_WAKE or pump_queue)()


def _enqueue(run):
    run['status'] = 'queued'
    party_engine.save_run(_main, run)
    _QUEUED[run['id']] = run
    _publish_run_status(run)
    try:
        _save_message(run)
    except OSError:
        _LOG.exception('Could not publish queued party run %s', run['id'])
    _wake_queue()


def _finish_cancellation(run):
    run.update(status='cancelled', summary='任务已取消。')
    approval = run.get('approval') or {}
    if approval.get('state') == 'open':
        approval['state'] = 'cancelled'
    for step in run['steps']:
        if step['status'] in ('pending', 'running'):
            step['status'] = 'cancelled'
        approval = step.get('approval') or {}
        if approval.get('state') == 'open':
            approval['state'] = 'cancelled'


def conversation_active_runs(account, conversation):
    candidates = [*_QUEUED.values(), *(item['run'] for item in _LIVE.values())]
    for message in conversation['messages']:
        party = message.get('party') or {}
        if (party.get('status') in ('queued', 'planning', 'running', 'waiting', 'cancelling')
                or party.get('approvals')) and party.get('run_id'):
            try:
                candidates.append(party_engine.load_run(_main, party['run_id']))
            except party_engine.PartyError:
                continue
    return {run['id']: run for run in candidates
            if run['conversation_id'] == conversation['id'] and run['options']['account'] == account
            and (run['status'] in ('queued', 'planning', 'running', 'waiting') or
                 party_engine.open_approvals(run))}


def _enqueue_followup(run):
    if (not run.get('followups') or run.get('review', {}).get('verdict') in ('unverified', 'rework')
            or run.get('approval', {}).get('state') == 'denied'
            or any(step.get('approval', {}).get('decision') is False for step in run['steps'])):
        return
    # AutoLoop finish/ingest: derive a stable successor from the prior run and carry its hop count.
    index = run.get('hops', 0) + 1
    if index > _MAX_HOPS:
        return
    next_run_id = sha256(f"{run['id']}:next".encode()).hexdigest()[:32]
    if (party_engine.run_root(_main) / f'{next_run_id}.json').exists():
        return
    task, *followups = run['followups']
    child = party_engine.new_run({'id': run['party_id'], 'name': run['party_name'], 'members': run['members'],
                                  'captain': run['captain']}, task['task'], run['conversation_id'])
    child.update(id=next_run_id, assistant_id=uuid.uuid4().hex, options=run['options'],
                 created_at=_main.now_ms(), scheduled_at=task['when'], not_before=task['when'],
                 followups=followups, hops=index, parent_run_id=run['id'])
    if run.get('repeat_text'):
        due = run['repeat_due']
        if run.get('repeat_auto') and (due >= run['repeat_deadline'] or _main.now_ms() >= run['repeat_deadline']):
            return
        child.update(repeat_text=True, repeat_interval_ms=run['repeat_interval_ms'], scheduled_at=due, not_before=due)
        if run.get('repeat_auto'):
            child.update(repeat_auto=True, repeat_left=run['repeat_left'] - 1,
                         repeat_deadline=run['repeat_deadline'], repeat_seen=run['repeat_seen'],
                         repeat_goal=run['repeat_goal'], repeat_previous=run['summary'][:2000])
        party_engine.repeat_text_step(child)
    if task['files']:
        child['files'] = task['files']
        party_engine.file_steps(child)
    _enqueue(child)


def recover_runs():
    for path in party_engine.run_root(_main).glob('*.json'):
        try:
            run = party_engine.load_run(_main, path.stem)
            if not run.get('assistant_id') or not run.get('options', {}).get('account'):
                continue
            if run.get('cancel_requested') and run['status'] != 'cancelled':
                _finish_cancellation(run)
                party_engine.save_run(_main, run)
                _save_message(run)
            if run['status'] in ('planning', 'running'):
                if run.get('repeat_text') and run['steps'] and run['steps'][0]['status'] == 'done':
                    run['summary'] = run['steps'][0]['result']
                    run['status'] = 'done'
                for step in run['steps']:
                    if step['status'] == 'running':
                        step['status'] = 'pending' if run.get('files') else 'failed'
                        if step['status'] == 'failed':
                            step['error'] = '服务重启，执行结果待核实'
                if run['status'] != 'done':
                    if run.get('files') or all(not step['attempts'] for step in run['steps']):
                        run['status'] = 'queued'
                    else:
                        run.update(status='failed', summary='服务重启，正在执行的步骤需要人工核实。')
                        if run.get('repeat_text'):
                            run['repeat_unknown'] = True
                party_engine.save_run(_main, run)
                _save_message(run)
            if run['status'] == 'queued':
                try:
                    _main.load_conversation(run['options']['account'], run['conversation_id'])
                except HTTPException as exc:
                    if exc.status_code != 404:
                        raise
                    run['cancel_requested'] = True
                    _finish_cancellation(run)
                    party_engine.save_run(_main, run)
                else:
                    _QUEUED[run['id']] = run
                    _save_message(run)
            if run['status'] == 'done':
                _enqueue_followup(run)
        except (OSError, ValueError, KeyError, HTTPException, party_engine.PartyError):
            _LOG.warning('Could not restore party run %s', path.stem)
    _wake_queue()


async def shutdown_runs():
    set_schedule_wake(None)
    live = list(_LIVE.values())
    _QUEUED.clear()
    for item in live:
        if not item['run'].get('cancel_requested'):
            item['task'].cancel()
            if not item.get('started'):
                _LIVE.pop(item['run']['id'], None)
    await asyncio.gather(*(item['task'] for item in live), return_exceptions=True)


def _dispatch_task(text, request):
    text = text.strip()
    scheduled_at = None
    if text.startswith('@'):
        date, separator, text = text[1:].partition(' ')
        try:
            moment = datetime.fromisoformat(date.replace('Z', '+00:00'))
            scheduled_at = int(moment.timestamp() * 1000) if moment.utcoffset() is not None else None
        except (ValueError, OSError, OverflowError):
            scheduled_at = None
        if not separator or not text.strip() or scheduled_at is None:
            raise HTTPException(422, '定时派工需填写带时区的 ISO 时间和任务')
    first, _, remaining = text.strip().partition('\n')
    report = re.fullmatch(r'处理目录\s+(.+)', first.strip())
    if report:
        from core import party_files
        from routers.game_native_runtime import local

        local(request)
        files_line, _, task = remaining.partition('\n')
        prefix = '发送给模型 '
        try:
            selected = json.loads(files_line.removeprefix(prefix)) if files_line.startswith(prefix) else None
            if not isinstance(selected, list) or not all(isinstance(name, str) for name in selected) or not task.strip():
                raise ValueError('填写「发送给模型」和 JSON 文件名列表，再写处理要求')
            files = party_files.authorize_inputs(report[1].strip(' "'), selected)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, '无法使用所选资料：' + str(exc)) from None
        return task.strip(), scheduled_at, files
    directory = re.fullmatch(r'(?:整理目录|整理文件夹)\s+(.+)', text.strip())
    if directory:
        from core import party_files
        from routers.game_native_runtime import local
        local(request)
        try:
            root = str(party_files.folder(directory[1].strip().strip('"')).resolve(strict=True))
        except (OSError, ValueError) as exc:
            raise HTTPException(422, '无法访问指定的本机目录') from exc
        return '整理本地目录', scheduled_at, {'root': root}
    return text.strip(), scheduled_at, None


def _repeat_dispatch(text, later):
    if not re.match(r'^(?:重复文字|自动续写)(?:\s|$)', text.lstrip()):
        return text, 0, 0, False
    match = re.fullmatch(r'(重复文字|自动续写)\s+每([0-9]{1,4})分钟\s+(共|最多)([0-9])次\s+(\S[\s\S]*)', text.strip())
    if not match or later:
        raise HTTPException(422, '请输入「重复文字 每10分钟 共3次 任务内容」或「自动续写 每10分钟 最多3次 任务内容」')
    automatic = match[1] == '自动续写'
    if automatic != (match[3] == '最多'):
        raise HTTPException(422, '自动续写使用「最多」，重复文字使用「共」')
    minutes, count = int(match[2]), int(match[4])
    if not 1 <= minutes <= 1440 or not 2 <= count <= _MAX_HOPS + 1:
        raise HTTPException(422, f'重复间隔为 1 至 1440 分钟，总次数为 2 至 {_MAX_HOPS + 1} 次')
    return match[5], minutes * 60000, count, automatic


def _stream(run, conversation):
    async def gen():
        live = _LIVE.get(run['id'])
        queue = asyncio.Queue()
        if live:
            live['events'].add(queue)
        record = live['run'] if live else party_engine.load_run(_main, run['id'])
        try:
            yield _main.sse_event({'type': 'meta', 'runId': run['id'], 'party': run.get('party_name'),
                               'conversationId': conversation.get('id') or '',
                               'captain': run.get('captain'), 'members': run.get('members'),
                               'plan': party_engine._public_steps(record),
                               'userMessage': next((msg for msg in conversation['messages']
                                                    if msg.get('id') == run.get('user_id')), None),
                               'assistantId': run['assistant_id'], 'run': _public_run(record)})
            if not live:
                for item in party_engine.open_approvals(record):
                    yield _main.sse_event({'type': 'approval', **party_engine.public_approval(item)})
                yield _main.sse_event({'type': 'message', 'id': run['assistant_id'], 'run': _public_run(record)})
            while live:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ': keep-alive\n\n'
                    continue
                if item is None:
                    break
                yield _main.sse_event(item)
        finally:
            if live:
                live['events'].discard(queue)
        yield 'data: [DONE]\n\n'

    return StreamingResponse(gen(), media_type='text/event-stream', headers={
        'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


def _member_reply(text, speaker, names):
    labels = '|'.join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    prefix = re.compile(r'^\s*(?:\*\*)?(' + labels + r')(?:\*\*)?\s*[:：](?:\*\*)?\s*')
    paragraphs = []
    for line in text.strip().splitlines():
        match = prefix.match(line)
        if match and match[1] != speaker:
            break
        paragraphs.append(line[match.end():] if match else line)
    return '\n'.join(paragraphs).strip()


def _group_stream(payload, conversation, personae, members, options):
    async def events():
        yield _main.sse_event({'type': 'meta', 'conversationId': conversation['id'],
                               'userMessage': conversation['messages'][-1]})
        history = [
            {'role': item['role'], 'content': (item.get('speaker', {}).get('name', '') + '：' if item.get('speaker') else '') + item['content'][-2500:]}
            for item in conversation['messages'][:-1][-10:]
            if item.get('role') in ('user', 'assistant') and isinstance(item.get('content'), str)
        ]
        replies = []
        names = {personae[member].get('name') or member for member in members}
        for member in members:
            persona = personae[member]
            name = persona.get('name') or member
            target = party_engine.member_model(_main, personae, {'owner': member}, options)
            context = '\n'.join(trial_context(persona, payload.message))
            system = context + ('\n你正在群聊里，以自己角色的身份直接回答用户。'
                                '界面会显示你的名字，正文直接写你要说的话。读完已有回复再发言。'
                                '有不同观点或补充就自然接话，避免复述。'
                                '简单问候用一句话回应。禁止代替其他成员发言或续写群聊剧本。')
            try:
                result = await party_engine.member_text_reply(
                    _main, payload.message + (
                        '\n\n本轮前面的发言：\n' + '\n'.join(
                            f"{row['name']}：{row['text'][:2000]}" for row in replies
                        ) if replies else ''
                    ), system, target, history=history, images=options['refs'],
                )
                text = _member_reply(result['text'], name, names)
                if not text:
                    raise HTTPException(422, '模型未返回当前成员的发言')
                reply = {'owner': member, 'name': name, 'text': text}
                replies.append(reply)
                message = {
                    'id': uuid.uuid4().hex, 'role': 'assistant', 'created_at': _main.now_ms(),
                    'content': text, 'speaker': {'owner': member, 'name': name},
                }
                if result.get('reasoning'):
                    message['reasoning'] = result['reasoning']
                conversation['messages'].append(message)
                conversation['updated_at'] = message['created_at']
                _main.save_conversation(options['account'], conversation)
                yield _main.sse_event({'type': 'groupReply', 'message': message})
            except HTTPException:
                yield _main.sse_event({'type': 'groupReply', 'message': {
                    'speaker': {'owner': member, 'name': name}, 'content': '暂时无法回复',
                }})
        yield 'data: [DONE]\n\n'

    return StreamingResponse(events(), media_type='text/event-stream', headers={'X-Accel-Buffering': 'no'})


@router.post('/api/party/stream')
async def party_stream(payload: QuickPartyTurn | PartyTurn, request: Request):
    if isinstance(payload, QuickPartyTurn):
        return await execute_party_run(payload.party_id, payload.quick_run, request, stream=True)
    if not payload.message.strip():
        raise HTTPException(422, '先说一句要做什么')
    account = _main.account_dirname()
    run_id = sha256(f'{account}:{payload.request_id}'.encode()).hexdigest()[:32] if payload.request_id else None
    if payload.dispatch and run_id and (party_engine.run_root(_main) / f'{run_id}.json').is_file():
        old = _load(run_id)
        if old.get('submission') != payload.model_dump():
            raise HTTPException(409, '请求 ID 已用于其他任务')
        return _stream(old, _main.load_conversation(account, old['conversation_id']))
    party = _party(payload.party_id)
    member_ids, personae = _members(party)
    followups = []
    repeat_interval = 0
    automatic = False
    if payload.dispatch:
        task_text, *later = re.split(r'\n\s*完成后派工\s+', payload.message)
        if len(later) > _MAX_HOPS:
            raise HTTPException(422, '最多接续 8 次派工')
        task, repeat_interval, repeat_count, automatic = _repeat_dispatch(task_text, later)
        if repeat_interval:
            if any(ref.url for ref in payload.reference_images):
                raise HTTPException(422, '重复文字任务仅接收文本')
            scheduled_at, files = None, None
            if not automatic:
                followups = [{'task': task, 'when': None, 'files': None} for _ in range(repeat_count - 1)]
        else:
            task, scheduled_at, files = _dispatch_task(task, request)
            for entry in later:
                next_task, when, next_files = _dispatch_task(entry, request)
                followups.append({'task': next_task, 'when': when, 'files': next_files})
    conversation = (_main.load_conversation(account, payload.conversation_id)
                    if payload.conversation_id else
                    _main.new_conversation(account, _main.display_title(payload.message)))
    bound = conversation.get('party_id') or ''
    if bound and bound != payload.party_id:
        raise HTTPException(409, '该会话已绑定其他小队，请新建对话')
    conversation['party_id'] = payload.party_id
    conversation['party_name'] = party.get('name') or ''
    if party.get('captain'):
        conversation['persona_id'] = party['captain']
    if not conversation.get('messages'):
        conversation['title'] = _main.display_title(payload.message)
    user_id = uuid.uuid4().hex
    conversation['messages'].append({
        'id': user_id, 'role': 'user', 'content': payload.message,
        'created_at': _main.now_ms(),
        'attachments': [ref.dict() for ref in payload.reference_images if ref.url],
        'mode': 'party',
    })
    conversation['updated_at'] = _main.now_ms()
    _main.save_conversation(account, conversation)

    options = _options(payload, party, personae)
    if not payload.dispatch:
        return _group_stream(payload, conversation, personae, member_ids, options)

    run = party_engine.new_run(dict(party, members=member_ids), task, conversation['id'])
    if run_id:
        run['id'] = run_id
        run['submission'] = payload.model_dump()
    run.update(created_at=_main.now_ms(), options=options, user_id=user_id, assistant_id=uuid.uuid4().hex,
               scheduled_at=scheduled_at, not_before=scheduled_at, followups=followups)
    if files:
        run['files'] = files
        party_engine.file_steps(run)
    if repeat_interval:
        run.update(repeat_text=True, repeat_interval_ms=repeat_interval)
        if automatic:
            deadline = (run['created_at'] + repeat_interval * (repeat_count - 1)
                        + party_engine.REPEAT_TURN_SECONDS * 1000 * repeat_count)
            run.update(repeat_auto=True, repeat_left=repeat_count, repeat_deadline=deadline,
                       repeat_seen=[party_engine.repeat_task_fingerprint(run['task'])], repeat_goal=run['task'])
        party_engine.repeat_text_step(run)
    _enqueue(run)
    return _stream(run, conversation)


def _load(run_id):
    try:
        run = party_engine.load_run(_main, run_id)
    except party_engine.PartyError as exc:
        raise HTTPException(404, str(exc)) from exc
    if run.get('options', {}).get('account') != _main.account_dirname():
        raise HTTPException(404, '运行记录不存在')
    return run


@router.post('/api/party/retry')
async def party_retry(payload: PartyRetry, request: Request):
    run = _load(payload.run_id)
    if run.get('cancel_requested'):
        raise HTTPException(409, '任务已取消')
    if run.get('repeat_unknown'):
        raise HTTPException(409, '上轮执行结果待核实，请检查后新建派工')
    if run['id'] in _LIVE or run['status'] == 'queued':
        raise HTTPException(409, '任务仍在执行或排队')
    if run.get('files'):
        from routers.game_native_runtime import local
        local(request)
        if payload.skip:
            raise HTTPException(422, '文件整理请重新扫描或重试当前步骤')
    party = _party(run.get('party_id') or '')
    member_ids, personae = _members(party)
    run['members'] = [item for item in run['members'] if item in personae] or member_ids
    step = next((item for item in run['steps'] if item['id'] == payload.step_id), None)
    if step and payload.owner and payload.owner not in personae:
        raise HTTPException(422, '只能派给小队成员')
    if step and not payload.skip:
        if step.get('checkpoint') and step.get('approval', {}).get('state') == 'consumed':
            raise HTTPException(409, '上次工具执行结果待核实，无法直接重派')
        sig = (step['attempts'][-1].get('signature') if step['attempts'] else '') or ''
        same = payload.owner or step['owner']
        if not run.get('files') and same == step['owner'] and not party_engine.allow_reassign(step, same, sig):
            raise HTTPException(409, '同一个人用同样的报错重派不会变，换个成员或跳过')
    try:
        run['start_at'] = party_engine.apply_retry(run, payload.step_id, payload.owner, payload.skip, personae)
    except party_engine.PartyError as exc:
        raise HTTPException(409, str(exc)) from exc
    conversation = _main.load_conversation(_main.account_dirname(), run.get('conversation_id') or '')
    run.setdefault('assistant_id', next((msg['id'] for msg in reversed(conversation['messages'])
                                        if (msg.get('party') or {}).get('run_id') == run['id']), uuid.uuid4().hex))
    run.update(retry_count=0, not_before=None)
    _enqueue(run)
    return _stream(run, conversation)


@router.post('/api/party/interject')
async def party_interject(payload: PartyInterject, request: Request):
    """跑到一半插话：当前步的下一轮就能听见，没开工的步骤写进提示词。"""
    run = _load(payload.run_id)
    live = _LIVE.get(payload.run_id)
    if live is not None:
        run = live['run']
    if run.get('repeat_text'):
        raise HTTPException(409, '重复文字任务按原指令运行，请取消后重新派工')
    text = (payload.message or '').strip()
    if not text:
        raise HTTPException(422, '插话不能为空')
    if run.get('status') not in ('planning', 'running'):
        raise HTTPException(409, '这轮已经跑完了，直接发新指令就行')
    entry = {'id': uuid.uuid4().hex, 'text': text[:500], 'at': _main.now_ms()}
    run.setdefault('interjections', []).append(entry)
    party_engine.save_run(_main, run)
    if live is not None:
        live['inject'].put_nowait(entry)
        for queue in live['events']:
            queue.put_nowait({'type': 'interject', 'text': entry['text'], 'applied': False})
    return {'ok': True, 'id': entry['id'], 'applied': live is not None}


@router.post('/api/party/persona-model')
async def party_persona_model(payload: PersonaModel, request: Request):
    """兼容旧客户端的模型设置请求。"""
    from routers.ability_packs import _save_persona_edit, _username

    _username(request)
    persona = resolve_persona(payload.persona_id)
    if not persona:
        raise HTTPException(404, '角色不存在')
    field = 'preferred_image_model' if payload.kind == 'image' else 'preferred_chat_model'
    saved = _save_persona_edit(persona, {field: {'provider': payload.provider, 'model': payload.model}})
    return {'persona_id': persona['id'], 'field': field, field: saved[field]}


@router.post('/api/party/approve')
async def party_approve(payload: PartyApprove, request: Request):
    if payload.run_id:
        run = _load(payload.run_id)
        if run.get('cancel_requested'):
            raise HTTPException(409, '任务已取消')
        step = next((item for item in run['steps'] if item.get('approval', {}).get('id') == payload.id), None)
        approval = (step['approval'] if step else run.get('approval')) or {}
        if approval.get('id') != payload.id:
            raise HTTPException(404, '授权请求不存在')
        if not step:
            from routers.game_native_runtime import local
            local(request)
        if approval['state'] != 'open':
            return {**_public_run(run), 'decision': approval.get('decision', approval['state'] == 'approved')}
        if run['id'] in _LIVE or run['status'] not in ('waiting', 'failed'):
            raise HTTPException(409, '请等待当前步骤保存完成')
        # AutoLoop answer: persist the decision once before re-enqueuing its task.
        approval.update(state='approved' if payload.allow else 'denied', decided_at=_main.now_ms(),
                        decision=payload.allow)
        _enqueue(run)
        return {**_public_run(run), 'decision': payload.allow}
    pending = _PENDING.get(payload.id)
    if not pending or pending[0] != _main.account_dirname() or pending[1].done():
        raise HTTPException(404, '授权请求已失效')
    pending[1].set_result(bool(payload.allow))
    return {'id': payload.id, 'allow': bool(payload.allow)}


@router.get('/api/party/run/{run_id}')
async def party_run(run_id: str, request: Request):
    return _public_run(_load(run_id))


@router.get('/api/party/run/{run_id}/step/{step_id}')
async def party_run_step(run_id: str, step_id: str, request: Request):
    """子代理（小队成员）会话预览：返回单步的完整文本，列表接口里是截断版。"""
    run = _load(run_id)
    step = next((item for item in run.get('steps') or [] if item.get('id') == step_id), None)
    if step is None:
        raise HTTPException(404, '该步骤不存在')
    approval = step.get('approval') or {}
    return {
        'run_id': run['id'], 'run_status': run['status'], 'party_name': run.get('party_name') or '',
        'task': run.get('task') or '', 'summary': run.get('summary') or '',
        'step': {
            'id': step['id'], 'title': step.get('title') or '',
            'owner': step.get('owner') or '', 'ownerName': step.get('ownerName') or step.get('owner') or '',
            'kind': step.get('kind') or '', 'status': step.get('status') or '',
            'brief': (step.get('brief') or '')[:8000],
            'result': (step.get('result') or '')[:20000],
            'error': (step.get('error') or '')[:4000],
            'model': step.get('model') or '',
            'artifacts': step.get('artifacts') or [],
            'approval': {key: value for key, value in approval.items() if key != 'fingerprint'} if approval else {},
        },
    }



@router.get('/api/party/teams/{party_id}/quick-runs')
async def quick_party_history(party_id: str, request: Request, run_id: str = ''):
    return await latest_party_run(party_id, request, run_id)


@router.post('/api/party/run/{run_id}/cancel')
async def party_cancel(run_id: str):
    run = _load(run_id)
    if run.get('cancel_requested'):
        return _public_run(run)
    if run['status'] not in ('queued', 'planning', 'running', 'waiting') and not party_engine.open_approvals(run):
        return _public_run(run)
    live = _LIVE.get(run_id)
    run = live['run'] if live else run
    run['cancel_requested'] = True
    if not live:
        _finish_cancellation(run)
    try:
        party_engine.save_run(_main, run)
    except OSError:
        run.pop('cancel_requested', None)
        raise
    _publish_run_status(run)
    if live:
        if live.get('started'):
            live['task'].cancel()
    else:
        _QUEUED.pop(run_id, None)
        _wake_queue()
        _save_message(run)
    return _public_run(run)
