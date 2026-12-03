import asyncio
import importlib
import json
import os

import httpx
import pytest
from fastapi import FastAPI

from core import party_files


def test_report_never_overwrites_and_rejects_sensitive_or_linked_inputs(tmp_path):
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'brief.txt').write_text('selected', encoding='utf-8')
    (folder / 'api_providers.json').write_text('secret', encoding='utf-8')
    external = tmp_path / 'external.txt'
    external.write_text('do not read', encoding='utf-8')
    os.link(external, folder / 'linked.txt')
    for rejected in ('../external.txt', 'api_providers.json', 'linked.txt', 'NUL.txt'):
        with pytest.raises(ValueError):
            party_files.authorize_inputs(folder, [rejected])

    selection = party_files.authorize_inputs(folder, ['brief.txt'])
    name = 'islechain-result-' + '1' * 32 + '.md'
    for _ in range(2):
        assert party_files.write_report(folder, selection['snapshot'], name, 'original') == folder / name
    with pytest.raises(ValueError):
        party_files.write_report(folder, selection['snapshot'], name, 'different')
    assert (folder / name).read_text(encoding='utf-8') == 'original'
    assert not list(folder.glob('.islechain-report-*'))

    large_text = '🗂' * (party_files.MAX_FILE_CHARS + 2)
    (folder / 'large.txt').write_text(large_text, encoding='utf-8')
    selection = party_files.authorize_inputs(folder, ['large.txt'])
    assert party_files.read_report_inputs(folder, selection['snapshot']) == [
        {'name': 'large.txt', 'text': large_text[:party_files.MAX_FILE_CHARS], 'truncated': True},
    ]


def test_selected_files_pass_to_model_and_report_waits_for_persisted_approval(tmp_path, monkeypatch):
    import main

    routes = importlib.import_module('routers.party_chat')
    monkeypatch.setattr(main, 'ability_path', lambda key: tmp_path / key)
    monkeypatch.setattr(main, 'USER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'account_dirname', lambda: 'alice')
    monkeypatch.setattr(routes, '_party', lambda _: {'id': 'report-team', 'members': ['writer']})
    monkeypatch.setattr(routes, 'resolve_persona', lambda item: {'id': item})
    monkeypatch.setattr(importlib.import_module('routers.chat'), 'enabled_server_ids', lambda: [])
    saved = {}
    monkeypatch.setattr(main, 'new_conversation', lambda owner, title:
                        {'id': 'report-chat', 'title': title, 'messages': []})
    monkeypatch.setattr(main, 'load_conversation', lambda owner, cid: json.loads(saved[cid]))
    monkeypatch.setattr(main, 'save_conversation', lambda owner, value:
                        saved.update({value['id']: json.dumps(value)}))
    model_calls = []

    async def complete(payload):
        model_calls.append(payload)
        return {'text': '# Draft\n\nApproved content'}

    monkeypatch.setattr(importlib.import_module('routers.canvas_tasks'), 'canvas_llm', complete)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    (folder / 'brief.txt').write_text('selected source', encoding='utf-8')
    (folder / 'AGENTS.md').write_text('Use a short executive summary.', encoding='utf-8')
    (folder / 'unselected.txt').write_text('not selected', encoding='utf-8')
    app = FastAPI()
    app.include_router(routes.router)

    async def scenario():
        headers = {'X-Art-Runtime': '1'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://localhost', headers=headers) as client:
            payload = {'party_id': 'report-team', 'dispatch': True, 'request_id': 'report-review',
                       'message': f'处理目录 "{folder}"\n发送给模型 ["brief.txt", "AGENTS.md"]\n编写报告'}
            response = await client.post('/api/party/stream', json=payload)
            assert response.status_code == 200, response.text
            run_id = json.loads(response.text.splitlines()[0][6:])['runId']
            run_url = f'/api/party/run/{run_id}'
            run = (await client.get(run_url)).json()
            content = '# Draft\n\nApproved content'
            destination = folder / f'islechain-result-{run_id}.md'
            assert run['status'] == 'waiting' and not destination.exists()
            assert run['approval']['arguments'] == {'path': str(destination), 'content': content}
            assert len(model_calls) == 1 and model_calls[0].message == '编写报告'
            assert 'Use a short executive summary.' in model_calls[0].messages[0]['content']
            assert json.loads(model_calls[0].messages[1]['content'].split('\n', 1)[1]) == [
                {'name': 'brief.txt', 'text': 'selected source', 'truncated': False},
            ]
            await routes.shutdown_runs()
            routes.recover_runs()
            approval = {'run_id': run_id, 'id': run['approval']['id'], 'allow': True}
            assert (await client.post('/api/party/approve', json=approval)).status_code == 200
            await asyncio.wait_for(routes._LIVE[run_id]['task'], 3)
            assert (await client.get(run_url)).json()['status'] == 'done'
            assert destination.read_text(encoding='utf-8') == content
            assert len(model_calls) == 1
            await routes.shutdown_runs()

    asyncio.run(scenario())
