import json

import pytest

from core import party_engine


def test_parse_plan_keeps_order_and_owner():
    steps = party_engine.parse_plan(json.dumps({'steps': [
        {'title': '定风格', 'owner': 'art', 'kind': 'work', 'brief': '色板'},
        {'title': '出图', 'owner': 'draw', 'kind': 'image', 'images': 3},
    ]}), ['art', 'draw'])
    assert [item['owner'] for item in steps] == ['art', 'draw']
    assert steps[1]['kind'] == 'image'
    assert steps[1]['images'] == 3


def test_parse_plan_rejects_outsider():
    with pytest.raises(party_engine.PartyError):
        party_engine.parse_plan(json.dumps({'steps': [
            {'title': '出图', 'owner': 'stranger', 'kind': 'image'},
        ]}), ['art'])


def test_parse_plan_rejects_broken_json():
    with pytest.raises(party_engine.PartyError):
        party_engine.parse_plan('先这样再那样', ['art'])


def test_parse_plan_clamps_images():
    steps = party_engine.parse_plan(json.dumps({'steps': [
        {'title': '图', 'owner': 'art', 'kind': 'image', 'images': 99},
    ]}), ['art'])
    assert steps[0]['images'] == party_engine.MAX_IMAGES


def test_fallback_plan_adds_image_step_for_picture_task():
    steps = party_engine.fallback_plan(['cap', 'draw'], 'cap', '画三张冰川遗迹原画')
    assert steps[0]['owner'] == 'cap'
    assert steps[1]['kind'] == 'image'


def test_fallback_plan_stays_text_only_for_other_tasks():
    steps = party_engine.fallback_plan(['cap', 'draw'], 'cap', '整理一下需求')
    assert len(steps) == 1


def _run_with_failure():
    return {
        'id': 'a' * 32, 'members': ['cap', 'art', 'draw'], 'captain': 'cap',
        'steps': [
            {'id': 'step-1', 'title': '拆解', 'owner': 'cap', 'kind': 'work', 'images': 0,
             'brief': '', 'status': 'done', 'result': 'ok', 'error': '', 'artifacts': [], 'attempts': []},
            {'id': 'step-2', 'title': '出图', 'owner': 'draw', 'kind': 'image', 'images': 2,
             'brief': '', 'status': 'failed', 'result': '', 'error': '显存不足',
             'artifacts': [], 'attempts': [{'owner': 'draw', 'signature': '显存不足'}]},
            {'id': 'step-3', 'title': '审查', 'owner': 'art', 'kind': 'work', 'images': 0,
             'brief': '', 'status': 'pending', 'result': '', 'error': '', 'artifacts': [], 'attempts': []},
        ],
    }


def test_retry_with_other_member_requeues_downstream():
    run = _run_with_failure()
    party_engine.apply_retry(run, 'step-2', owner='art')
    assert run['steps'][1]['owner'] == 'art'
    assert run['steps'][1]['status'] == 'pending'
    assert run['steps'][2]['status'] == 'pending'
    assert run['steps'][0]['status'] == 'done'


def test_retry_skip_keeps_step_out_of_the_way():
    run = _run_with_failure()
    party_engine.apply_retry(run, 'step-2', skip=True)
    assert run['steps'][1]['status'] == 'skipped'


def test_retry_only_for_failed_step():
    run = _run_with_failure()
    with pytest.raises(party_engine.PartyError):
        party_engine.apply_retry(run, 'step-1')


def test_same_error_same_owner_is_blocked():
    step = _run_with_failure()['steps'][1]
    assert party_engine.allow_reassign(step, 'draw', '显存不足') is False
    assert party_engine.allow_reassign(step, 'art', '显存不足') is True
    assert party_engine.allow_reassign(step, 'draw', '') is True


def test_parse_plan_reads_dependencies_only_forward():
    steps = party_engine.parse_plan(json.dumps({'steps': [
        {'title': 'A', 'owner': 'art', 'after': [2, 0, 1]},
        {'title': 'B', 'owner': 'art', 'after': []},
        {'title': 'C', 'owner': 'draw', 'after': [1, 2, 9]},
    ]}), ['art', 'draw'])
    assert steps[0]['after'] == []
    assert steps[1]['after'] == []
    assert steps[2]['after'] == [0, 1]


def _steps(*rows):
    out = []
    for index, (title, deps, status) in enumerate(rows):
        out.append({'id': 'step-%d' % (index + 1), 'title': title, 'owner': 'art',
                    'kind': 'work', 'images': 0, 'brief': '', 'status': status,
                    'result': '', 'error': '', 'artifacts': [], 'attempts': [],
                    'deps': ['step-%d' % (item + 1) for item in deps], 'depsDeclared': True})
    return out


def test_independent_steps_are_ready_together():
    run = {'steps': _steps(('拆解', [], 'pending'), ('查资料', [], 'pending'),
                           ('写稿', [0, 1], 'pending'))}
    ready = [item['title'] for item in party_engine.ready_steps(run)]
    assert ready == ['拆解', '查资料']


def test_downstream_waits_for_all_dependencies():
    run = {'steps': _steps(('拆解', [], 'done'), ('查资料', [], 'running'),
                           ('写稿', [0, 1], 'pending'))}
    assert party_engine.ready_steps(run) == []


def test_legacy_plan_without_deps_still_runs_in_order():
    steps = _steps(('一', [], 'pending'), ('二', [], 'pending'))
    for step in steps:
        step.pop('depsDeclared')
        step.pop('deps')
    run = {'steps': steps}
    assert [item['title'] for item in party_engine.ready_steps(run)] == ['一']


def test_context_digest_only_uses_declared_upstream():
    run = {'steps': _steps(('拆解', [], 'done'), ('无关研究', [], 'done'), ('写稿', [0], 'pending'))}
    run['steps'][0]['result'] = '要点 A'
    run['steps'][1]['result'] = '不该出现的资料'
    digest = party_engine.context_digest(run, run['steps'][2])
    assert [item['step'] for item in digest] == ['拆解']


class _ModelMain:
    IMAGE_MODEL = 'img-default'

    def __init__(self, boom=False):
        self.boom = boom
        self.calls = []

    def resolve_chat_provider(self, provider, model, ms_model):
        self.calls.append((provider, model))
        if self.boom:
            raise RuntimeError('no key')
        return 'base', {}, model or 'fallback'

    def selected_model(self, requested, fallback):
        return (requested or fallback).strip()


def test_member_model_defaults_to_current_chat():
    step = {'owner': 'art'}
    personae = {'art': {'name': 'A'}}
    got = party_engine.member_model(_ModelMain(), personae, step,
                                    {'provider': 'comfly', 'model': 'gpt-5.5'})
    assert got == {'provider': 'comfly', 'model': 'gpt-5.5', 'auto': True}


def test_member_model_uses_persona_choice():
    step = {'owner': 'art'}
    personae = {'art': {'preferred_chat_model': {'provider': 'comfly', 'model': 'gpt-5.1'}}}
    got = party_engine.member_model(_ModelMain(), personae, step,
                                    {'provider': 'comfly', 'model': 'gpt-5.5'})
    assert got == {'provider': 'comfly', 'model': 'gpt-5.1', 'auto': False}


def test_member_model_falls_back_when_channel_unusable():
    step = {'owner': 'art'}
    personae = {'art': {'preferred_chat_model': {'provider': 'dead', 'model': 'x'}}}
    got = party_engine.member_model(_ModelMain(boom=True), personae, step,
                                    {'provider': 'comfly', 'model': 'gpt-5.5'})
    assert got['auto'] is True and got['model'] == 'gpt-5.5'


def test_member_image_model_prefers_persona_then_page():
    step = {'owner': 'art'}
    personae = {'art': {'preferred_image_model': {'provider': 'comfly', 'model': 'seedream-5.5'}}}
    model, auto = party_engine.member_image_model(_ModelMain(), personae, step, {})
    assert (model, auto) == ('seedream-5.5', False)
    model, auto = party_engine.member_image_model(_ModelMain(), {'art': {}}, step,
                                                  {'image_model': 'seedream-4.5'})
    assert (model, auto) == ('seedream-4.5', True)


def test_greeting_skips_planning_execution_and_review():
    import asyncio

    async def scenario():
        run = party_engine.new_run({'members': ['lead']}, '你们好！')
        events = []

        async def emit(event):
            events.append(event)

        assert await party_engine.build_plan(None, run, {}, '', '') == []
        await party_engine.execute_run(None, run, {}, {}, emit)
        assert [event['type'] for event in events] == ['done']
        assert events[0]['summary'] == '你好！👋'

    asyncio.run(scenario())


def test_dispatch_claims_a_free_slot_without_waiting_for_slow_member(monkeypatch):
    import asyncio

    async def scenario():
        steps = _steps(('fast', [], 'pending'), ('slow', [], 'pending'),
                       ('followup', [0], 'pending'), ('same-owner', [], 'pending'))
        steps[1]['owner'] = steps[3]['owner'] = 'draw'
        steps[2]['owner'] = 'review'
        slow_started = asyncio.Event()
        followup_started = asyncio.Event()
        release_slow = asyncio.Event()
        started = []

        async def work_step(main, run, step, personae, options, emit, approve, injections):
            title = step['title']
            started.append(title)
            if title == 'fast':
                await slow_started.wait()
            elif title == 'slow':
                slow_started.set()
                await release_slow.wait()
            elif title == 'followup':
                followup_started.set()
            return step['title']

        async def emit(event):
            events.append(event)

        async def review(*args, **kwargs):
            return {'verdict': 'pass'}

        async def summary(*args):
            return 'Synthesis complete'

        from types import SimpleNamespace

        events = []
        run = {'steps': steps, 'status': 'running', 'artifacts': []}
        monkeypatch.setattr(party_engine, '_work_step', work_step)
        monkeypatch.setattr(party_engine, '_review', review)
        monkeypatch.setattr(party_engine, '_captain_summary', summary)
        monkeypatch.setattr(party_engine, 'save_run', lambda main, run: None)
        runner = asyncio.create_task(party_engine.execute_run(
            SimpleNamespace(now_ms=lambda: 1), run, {}, {'parallel': 3}, emit,
        ))
        try:
            await asyncio.wait_for(followup_started.wait(), timeout=1)
            assert set(started) == {'fast', 'slow', 'followup'}
            release_slow.set()
            assert (await asyncio.wait_for(runner, timeout=1))['status'] == 'done'
            assert events[-1]['summary'] == 'Synthesis complete'
            assert started[-1] == 'same-owner'
        finally:
            release_slow.set()
            if not runner.done():
                runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)

    asyncio.run(scenario())


def test_rework_without_fix_does_not_finish_run(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import importlib

    async def model(_):
        return {'text': '{"verdict":"rework","issues":["out of scope"]}'}

    importlib.import_module('main')
    canvas_tasks = importlib.import_module('routers.canvas_tasks')

    monkeypatch.setattr(canvas_tasks, 'canvas_llm', model)
    monkeypatch.setattr(party_engine, 'save_run', lambda *_: None)
    monkeypatch.setattr(party_engine, '_captain_summary', AsyncMock(return_value='summary'))
    run = {'task': 'task', 'captain': 'lead', 'members': ['lead'],
           'steps': _steps(('answer', [], 'done')), 'status': 'running', 'artifacts': []}
    emit = AsyncMock()
    asyncio.run(party_engine.execute_run(SimpleNamespace(CanvasLLMRequest=SimpleNamespace), run, {}, {}, emit))
    assert run['review']['verdict'] == 'rework'
    assert run['status'] == emit.await_args.args[0]['status'] == 'review_failed'
