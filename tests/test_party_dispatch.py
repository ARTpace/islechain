"""The existing party API can suspend and resume a real local file task."""

import asyncio
from datetime import datetime, timezone
import importlib
import json

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request


def test_file_dispatch_resumes_after_restart_without_rescanning(tmp_path, monkeypatch):
    import main
    from core import party_engine, party_files

    routes = importlib.import_module('routers.party_chat')
    monkeypatch.setattr(main, 'ability_path', lambda key: tmp_path / key)
    account = ['alice']
    monkeypatch.setattr(main, 'account_dirname', lambda: account[0])
    party = {'id': 'team', 'name': '测试小队', 'members': ['scan', 'plan'], 'captain': 'plan'}
    monkeypatch.setattr(routes, '_party', lambda _: party)
    monkeypatch.setattr(routes, 'resolve_persona', lambda item: {'id': item, 'name': item})
    monkeypatch.setattr(importlib.import_module('routers.chat'), 'enabled_server_ids', lambda: [])
    saved = {}

    def load(owner, cid):
        return json.loads(saved[(owner, cid)])

    def save(owner, conversation):
        saved[(owner, conversation['id'])] = json.dumps(conversation)

    monkeypatch.setattr(main, 'load_conversation', load)
    monkeypatch.setattr(main, 'save_conversation', save)
    monkeypatch.setattr(main, 'new_conversation', lambda owner, title:
                        {'id': 'local-chat', 'title': title, 'messages': []})
    chat_file = tmp_path / 'chat.json'
    chat_file.touch()
    monkeypatch.setattr(main, 'conversation_path', lambda *_: chat_file)
    directory = tmp_path / 'downloads'
    directory.mkdir()
    (directory / 'readme.txt').write_text('test text', encoding='utf-8')
    (directory / 'photo.png').write_bytes(b'test image')
    (directory / 'same.txt').write_text('keep source', encoding='utf-8')
    (directory / '文档').mkdir()
    (directory / '文档' / 'same.txt').write_text('keep destination', encoding='utf-8')
    scan = party_files.scan
    scans = []

    def counted_scan(path):
        scans.append(path)
        return scan(path)

    monkeypatch.setattr(party_files, 'scan', counted_scan)
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(importlib.import_module('routers.canvas_tasks').router)

    async def scenario():
        headers = {'X-Art-Runtime': '1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://localhost', headers=headers) as client:
            payload = {'party_id': 'team', 'dispatch': True, 'request_id': 'organize',
                       'message': f'整理目录 "{directory}"'}
            response = await client.post('/api/party/stream', json=payload)
            assert response.status_code == 200, response.text
            events = [json.loads(line[6:]) for line in response.text.splitlines()
                      if line.startswith('data: ') and line != 'data: [DONE]']
            run_id = events[0]['runId']
            wait = (await client.get(f'/api/party/run/{run_id}')).json()
            assert wait['status'] == 'waiting'
            assert wait['approval']['state'] == 'open'
            assert wait['approval']['moves'][0]['source'] == str(directory / 'photo.png')
            assert wait['approval']['moves'][0]['destination'] == str(directory / '图片' / 'photo.png')
            assert (await client.delete('/api/conversations/local-chat')).status_code == 409
            assert {row['owner'] for row in wait['steps'][:2]} == {'scan', 'plan'}
            assert (directory / 'readme.txt').is_file() and (directory / 'photo.png').is_file()
            duplicate = await client.post('/api/party/stream', json=payload)
            assert run_id in duplicate.text
            await routes.shutdown_runs()
            routes.recover_runs()
            decision = {'run_id': run_id, 'id': wait['approval']['id'], 'allow': True}
            account[0] = 'other'
            assert (await client.post('/api/party/approve', json=decision)).status_code == 404
            account[0] = 'alice'
            assert (await client.post('/api/party/approve', json=decision)).status_code == 200
            await asyncio.wait_for(routes._LIVE[run_id]['task'], 3)
            assert (await client.post('/api/party/approve', json=decision)).status_code == 200
            done = (await client.get(f'/api/party/run/{run_id}')).json()
            assert done['status'] == 'done' and '已移动 2 个文件' in done['summary']
            assert {item['name']: item['status'] for item in done['file_receipt']} == {
                'readme.txt': 'moved', 'photo.png': 'moved', 'same.txt': 'skipped'}
            assert len(load('alice', 'local-chat')['messages']) == 2
            assert party_engine.load_run(main, run_id)['approval']['state'] == 'approved'

            future = main.now_ms() + 600_000
            timestamp = datetime.fromtimestamp(future / 1000, timezone.utc).isoformat()
            scheduled = {'party_id': 'team', 'dispatch': True, 'request_id': 'scheduled-file',
                         'conversation_id': 'local-chat',
                         'message': f'@{timestamp} 整理目录 "{directory}"\n完成后派工 整理目录 "{directory}"'}
            queued = await client.post('/api/party/stream', json=scheduled)
            assert queued.status_code == 200
            records = [json.loads(line[6:]) for line in queued.text.splitlines()
                       if line.startswith('data: ') and line != 'data: [DONE]']
            scheduled_id = records[0]['runId']
            assert records[-1]['run']['status'] == 'queued'
            assert len(scans) == 1
            await routes.shutdown_runs()
            routes.recover_runs()
            assert scheduled_id in routes._QUEUED
            another = await client.post('/api/party/stream', json={**scheduled, 'request_id': 'abandoned'})
            cancelled_id = json.loads(another.text.splitlines()[0][6:])['runId']
            cancel_url = f'/api/party/run/{cancelled_id}/cancel'
            account[0] = 'other'
            assert (await client.post(cancel_url)).status_code == 404
            account[0] = 'alice'
            assert (await client.post(cancel_url)).json()['status'] == 'cancelled'
            await routes.shutdown_runs()
            routes.recover_runs()
            assert cancelled_id not in routes._QUEUED
            # A clock advance makes the persisted task due without waiting in the test.
            monkeypatch.setattr(main, 'now_ms', lambda: future)
            routes.pump_queue()
            await asyncio.wait_for(routes._LIVE[scheduled_id]['task'], 3)
            successor = next(item for item in routes._LIVE.values()
                             if item['run'].get('parent_run_id') == scheduled_id)
            await asyncio.wait_for(successor['task'], 3)
            assert successor['run']['hops'] == 1 and successor['run']['status'] == 'done'
            routes.recover_runs()
            assert not routes._LIVE
            assert (await client.delete('/api/conversations/local-chat')).status_code == 200

    asyncio.run(scenario())
    assert len(scans) == 3
    assert (directory / '文档' / 'readme.txt').read_text(encoding='utf-8') == 'test text'
    assert (directory / '图片' / 'photo.png').read_bytes() == b'test image'
    assert (directory / 'same.txt').read_text(encoding='utf-8') == 'keep source'
    assert (directory / '文档' / 'same.txt').read_text(encoding='utf-8') == 'keep destination'


def test_dispatch_keeps_running_after_sse_disconnect_and_requeues_plan_timeout(tmp_path, monkeypatch):
    import main
    from core import party_engine

    routes = importlib.import_module('routers.party_chat')
    monkeypatch.setattr(main, 'ability_path', lambda key: tmp_path / key)
    monkeypatch.setattr(main, 'account_dirname', lambda: 'alice')
    monkeypatch.setattr(routes, '_party', lambda _: {'id': 'team', 'members': ['art']})
    monkeypatch.setattr(routes, 'resolve_persona', lambda item: {'id': item})
    monkeypatch.setattr(importlib.import_module('routers.chat'), 'enabled_server_ids', lambda: [])
    clock = [1000]
    monkeypatch.setattr(main, 'now_ms', lambda: clock[0])
    saved = {}
    monkeypatch.setattr(main, 'new_conversation', lambda owner, title:
                        {'id': 'chat', 'title': title, 'messages': []})
    monkeypatch.setattr(main, 'load_conversation', lambda owner, cid: json.loads(saved[cid]))
    monkeypatch.setattr(main, 'save_conversation', lambda owner, value:
                        saved.update({value['id']: json.dumps(value)}))

    async def scenario():
        continue_plan = asyncio.Event()
        attempts = []

        async def model(payload):
            attempts.append(payload.message)
            if len(attempts) == 1:
                await continue_plan.wait()
                raise HTTPException(429, headers={'Retry-After': '900'})
            if payload.message.startswith('总任务：'):
                return {'text': '{"verdict":"pass"}'}
            return {'text': '{"steps":[{"title":"concept","owner":"art","kind":"work","brief":"write"}]}'}

        async def work(*args):
            return 'concept ready'

        monkeypatch.setattr(importlib.import_module('routers.canvas_tasks'), 'canvas_llm', model)
        monkeypatch.setattr(party_engine, '_work_step', work)
        request = Request({'type': 'http', 'headers': []})
        payload = routes.PartyTurn(party_id='team', dispatch=True, request_id='offline', message='Prepare a concept')
        response = await routes.party_stream(payload, request)
        meta = json.loads((await anext(response.body_iterator))[6:])
        await response.body_iterator.aclose()
        run_id = meta['runId']
        continue_plan.set()
        await asyncio.wait_for(routes._LIVE[run_id]['task'], 3)
        queued = party_engine.load_run(main, run_id)
        assert queued['status'] == 'queued' and queued['not_before'] == 901_000
        assert queued['retry_count'] == 1
        clock[0] = queued['not_before']
        routes.pump_queue()
        await asyncio.wait_for(routes._LIVE[run_id]['task'], 3)
        done = party_engine.load_run(main, run_id)
        assert done['steps'][0]['result'] == 'concept ready'
        assert done['status'] == 'done' and len(json.loads(saved['chat'])['messages']) == 2

        work_started = asyncio.Event()

        async def blocking_work(*_):
            work_started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(party_engine, '_work_step', blocking_work)
        second = payload.model_copy(update={'request_id': 'cancel-running', 'conversation_id': 'chat'})
        response = await routes.party_stream(second, request)
        run_id = json.loads((await anext(response.body_iterator))[6:])['runId']
        await response.body_iterator.aclose()
        await asyncio.wait_for(work_started.wait(), 3)
        task = routes._LIVE[run_id]['task']
        assert (await routes.party_cancel(run_id))['status'] == 'cancelling'
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
        stopped = party_engine.load_run(main, run_id)
        assert stopped['status'] == 'cancelled' and stopped['steps'][0]['status'] == 'cancelled'
        await routes.shutdown_runs()

    asyncio.run(scenario())


def test_resume_file_moves_recognizes_completed_rename(tmp_path):
    from core import party_files

    source = tmp_path / 'readme.txt'
    destination = tmp_path / '文档' / source.name
    source.write_text('text', encoding='utf-8')
    snapshot = party_files.scan(tmp_path)
    moves, conflicts = party_files.plan(tmp_path, snapshot)
    assert not conflicts
    destination.parent.mkdir()
    source.rename(destination)
    assert party_files.apply(tmp_path, snapshot, moves) == 1
    assert destination.read_text(encoding='utf-8') == 'text'


def test_partial_file_move_receipt_survives_retry(tmp_path, monkeypatch):
    from pathlib import Path
    from core import party_files

    for name in ('a.txt', 'b.txt', 'c.txt'):
        (tmp_path / name).write_text(name, encoding='utf-8')
    snapshot = party_files.scan(tmp_path)
    moves, conflicts = party_files.plan(tmp_path, snapshot)
    report = party_files.receipt(tmp_path, moves, conflicts)
    mkdir = Path.mkdir

    def occupied(path, *args, **kwargs):
        if (path / 'a.txt').exists() and not (path / 'b.txt').exists():
            raise PermissionError('destination temporarily unavailable')
        return mkdir(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'mkdir', occupied)
        with pytest.raises(PermissionError):
            party_files.apply(tmp_path, snapshot, moves, report)
    assert [item['status'] for item in report] == ['moved', 'failed', 'pending']
    assert party_files.apply(tmp_path, snapshot, moves, report) == 3
    assert [item['status'] for item in report] == ['moved', 'moved', 'moved']
