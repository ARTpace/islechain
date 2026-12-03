import asyncio
from hashlib import sha256
import importlib
import json

import httpx
import pytest
from fastapi import FastAPI


@pytest.mark.parametrize('automatic', [False, True])
def test_repeat_dispatch_resumes_queue_and_stops_on_failure(tmp_path, monkeypatch, automatic):
    import main
    from core import party_engine

    routes = importlib.import_module('routers.party_chat')
    clock = [1000]
    monkeypatch.setattr(main, 'now_ms', lambda: clock[0])
    monkeypatch.setattr(main, 'ability_path', lambda key: tmp_path / key)
    monkeypatch.setattr(main, 'USER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'account_dirname', lambda: 'alice')
    monkeypatch.setattr(routes, '_party', lambda _: {'id': 'repeat-team', 'members': ['writer']})
    monkeypatch.setattr(routes, 'resolve_persona', lambda owner: {'id': owner})
    monkeypatch.setattr(importlib.import_module('routers.chat'), 'enabled_server_ids', lambda: [])
    saved = {}
    monkeypatch.setattr(main, 'new_conversation', lambda owner, title:
                        {'id': 'repeat-chat', 'title': title, 'messages': []})
    monkeypatch.setattr(main, 'load_conversation', lambda owner, cid: json.loads(saved[cid]))
    monkeypatch.setattr(main, 'save_conversation', lambda owner, value:
                        saved.update({value['id']: json.dumps(value)}))

    calls = []

    async def complete(payload):
        calls.append(payload.message)
        assert not payload.images and not payload.videos
        if automatic:
            if len(calls) == 1:
                assert '最多还有 3 轮' in payload.system_prompt
                return {'text': json.dumps({'text': 'result', 'next_task': '追写一条更新'})}
            assert payload.messages[-1]['content'] == 'result'
            return {'text': 'bad JSON'}
        return {'text': 'result'} if len(calls) == 1 else {'text': '接口返回了空回复。'}

    monkeypatch.setattr(importlib.import_module('routers.canvas_tasks'), 'canvas_llm', complete)
    app = FastAPI()
    app.include_router(routes.router)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost') as client:
            endpoint = '/api/party/stream'
            payload = {'party_id': 'repeat-team', 'dispatch': True, 'request_id': 'repeat-once',
                       'message': ('自动续写 每2分钟 最多3次' if automatic else '重复文字 每2分钟 共3次') + ' 写一条更新'}
            invalid = {**payload, 'message': payload['message'].replace('每2分钟', '每0分钟')}
            assert (await client.post(endpoint, json=invalid)).status_code == 422
            assert (await client.post(endpoint, json=payload)).status_code == 200
            first_id = sha256(b'alice:repeat-once').hexdigest()[:32]
            first = party_engine.load_run(main, first_id)
            second_id = sha256(f'{first_id}:next'.encode()).hexdigest()[:32]
            second = party_engine.load_run(main, second_id)
            assert first['status'] == 'done' and first['summary'] == 'result'
            assert second['status'] == 'queued' and second['not_before'] == 121000
            assert calls == ['写一条更新']
            await routes.shutdown_runs()
            routes.recover_runs()
            assert len(routes._QUEUED) == 1
            clock[0] = 121000
            routes.pump_queue()
            await asyncio.wait_for(routes._LIVE[second_id]['task'], 3)
            assert party_engine.load_run(main, second_id)['status'] == 'failed'
            await routes.shutdown_runs()
            routes.recover_runs()
            assert not routes._QUEUED
            assert len(list(party_engine.run_root(main).glob('*.json'))) == 2
            expected = ['写一条更新', '追写一条更新' if automatic else '写一条更新']
            assert calls == expected

            second['status'] = 'running'
            second['steps'][0].update(status='running', attempts=[{'at': 121000, 'owner': 'writer'}])
            party_engine.save_run(main, second)
            routes.recover_runs()
            assert party_engine.load_run(main, second_id)['repeat_unknown'] is True
            retry = await client.post('/api/party/retry', json={'run_id': second_id, 'step_id': 'step-1'})
            assert retry.status_code == 409
            assert not routes._QUEUED
            assert calls == expected
            await routes.shutdown_runs()

    asyncio.run(scenario())


def test_automatic_repeat_rejects_duplicate_and_stops_at_turn_limit():
    from core import party_engine

    run = {'repeat_left': 2, 'repeat_seen': [party_engine.repeat_task_fingerprint('Write note')]}
    for proposal in [' write\nNOTE ', '']:
        assert party_engine._repeat_decision(run, json.dumps({'text': 'result', 'next_task': proposal})) == 'result'
        assert run['followups'] == []
    run['repeat_left'] = 1
    assert party_engine._repeat_decision(run, json.dumps({'text': 'result', 'next_task': 'continue'})) == 'result'
    assert run['followups'] == []
