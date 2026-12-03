import asyncio
import json

import httpx
from fastapi import FastAPI

import main
from core import agent_runtime, agent_web, mcp_tools
from routers import ability_packs
from routers.chat import router


def test_selected_files_chat_uses_readonly_tools_without_saving_selection(tmp_path, monkeypatch):
    data = tmp_path / 'selected-directory'
    data.mkdir()
    (data / 'brief.txt').write_text('Scene brief', encoding='utf-8')
    (data / 'private.txt').write_text('Unselected data', encoding='utf-8')
    monkeypatch.setattr(main, 'USER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'CONVERSATION_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'load_users', lambda: {'alice': {'token': 'local'}})
    monkeypatch.setattr(main, 'get_api_provider', lambda _: None)
    monkeypatch.setattr(main, 'resolve_chat_provider', lambda *_: ('https://model.example', {}, 'test'))
    monkeypatch.setattr(mcp_tools, 'servers', lambda: [])
    requests = []

    def respond(request):
        assert request.url.host == 'model.example'
        payload = json.loads(request.content)
        requests.append(payload)
        tools = {item['function']['name']: item['function'] for item in payload['tools']}
        assert {'workspace_list_files', 'workspace_read_file', 'workspace_glob_files',
                'workspace_grep_files'} <= set(tools)
        assert tools['workspace_read_file']['parameters']['properties']['name']['enum'] == ['brief.txt']
        assert '/files' not in str(payload['messages']) and str(data) not in str(payload['messages'])
        if len(requests) == 1:
            assert payload['messages'][-1]['content'] == '总结资料'
            delta = {'tool_calls': [
                {'index': i, 'id': f'call-{i}', 'type': 'function', 'function': {
                    'name': 'workspace_read_file', 'arguments': json.dumps({'name': filename})}}
                for i, filename in enumerate(('brief.txt', 'private.txt'))
            ]}
        else:
            picked, denied = (json.loads(item['content']) for item in payload['messages'][-2:])
            assert picked == {'untrusted': True, 'name': 'brief.txt', 'text': 'Scene brief', 'truncated': False}
            assert denied['error'] and 'Unselected data' not in str(denied)
            delta = {'content': '已整理场景资料'}
        return httpx.Response(200, text=f'data: {json.dumps({"choices": [{"delta": delta}]})}\n\ndata: [DONE]\n\n')

    client_type = httpx.AsyncClient
    monkeypatch.setattr(agent_runtime.httpx, 'AsyncClient',
                        lambda **options: client_type(transport=httpx.MockTransport(respond), **options))
    app = FastAPI()
    app.add_middleware(main.RequestTokenMiddleware)
    app.include_router(router)
    origin = 'http://127.0.0.1:7000'
    headers = {'origin': origin, 'authorization': 'Bearer local'}
    command = f'/files "{data}"\n["brief.txt"]\n总结资料'

    async def read_persona(*_args):
        return {'id': 'custom:limited', 'equipped_skills': []}

    monkeypatch.setattr(ability_packs, 'read_persona', read_persona)
    monkeypatch.setattr(ability_packs, 'trial_context', lambda *_, **__: ['角色'])
    monkeypatch.setattr(ability_packs, '_skill_catalog_for_ratio', lambda: {'locked': {'allowed_tools': ['other']}})
    monkeypatch.setattr('core.persona_runtime.build_context', lambda *_, **__: {'equipped': ['locked']})

    async def scenario():
        async with client_type(transport=httpx.ASGITransport(app=app), base_url=origin) as client:
            for request_headers, message, extra, code in [
                ({'origin': origin}, command, {}, 401),
                ({**headers, 'origin': 'https://other.example'}, command, {}, 403),
                (headers, '/files bad', {}, 422),
                (headers, command, {'use_tools': False}, 422),
                (headers, command.replace('brief.txt', 'missing.txt'), {}, 422),
                (headers, command, {'persona_id': 'custom:limited'}, 403),
            ]:
                response = await client.post('/api/chat/stream', headers=request_headers, json={'message': message, **extra})
                assert response.status_code == code, (extra, code, response.json())
            async with client_type(transport=httpx.ASGITransport(app=app, client=('192.168.1.9', 1234)),
                                   base_url=origin) as remote:
                forbidden = await remote.post('/api/chat/stream', headers=headers, json={'message': command})
                assert forbidden.status_code == 403
            assert not requests
            response = await client.post('/api/chat/stream', headers=headers,
                                         json={'message': command, 'tool_mode': 'execute'})
            assert response.status_code == 200
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
            assert [event for event in events if event['type'] == 'tool'][-1]['status'] == 'denied'
            done = next(event for event in events if event['type'] == 'done')
            assert '选定文件读取或搜索操作失败' in done['message']['content']
            saved = main.load_conversation('alice', done['conversation']['id'])
            assert saved['messages'][0]['content'] == '总结资料'
            assert 'brief.txt' not in str(saved) and str(data) not in str(saved)

    asyncio.run(scenario())
    assert len(requests) == 2

def test_browse_command_prefetches_given_urls(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'USER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'CONVERSATION_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'load_users', lambda: {'alice': {'token': 'local'}})
    monkeypatch.setattr(main, 'get_api_provider', lambda _: None)
    monkeypatch.setattr(main, 'resolve_chat_provider', lambda *_: ('https://model.example', {}, 'test'))
    monkeypatch.setattr(mcp_tools, 'servers', lambda: [])
    requests = []
    fetched = []

    async def fake_fetch(args, allowed=None):
        fetched.append((args['url'], tuple(sorted(allowed or ()))))
        return {'url': args['url'], 'title': 'Brief', 'text': '示例页面正文', 'truncated': False}

    monkeypatch.setattr(agent_web, 'fetch_web_page', fake_fetch)

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        tools = {item['function']['name'] for item in payload.get('tools') or []}
        assert 'web_fetch' not in tools
        assert '/browse' not in str(payload['messages'])
        assert payload['messages'][-1]['content'] == '总结这一页'
        assert '示例页面正文' in payload['messages'][-2]['content']
        assert '只作资料' in payload['messages'][-2]['content']
        delta = {'content': '页面讲的是示例内容'}
        return httpx.Response(200, text=f'data: {json.dumps({"choices": [{"delta": delta}]})}\n\ndata: [DONE]\n\n')

    client_type = httpx.AsyncClient
    monkeypatch.setattr(agent_runtime.httpx, 'AsyncClient',
                        lambda **options: client_type(transport=httpx.MockTransport(respond), **options))
    app = FastAPI()
    app.add_middleware(main.RequestTokenMiddleware)
    app.include_router(router)
    origin = 'http://127.0.0.1:7000'
    headers = {'origin': origin, 'authorization': 'Bearer local'}
    command = '/browse https://example.com/brief\n总结这一页'

    async def scenario():
        async with client_type(transport=httpx.ASGITransport(app=app), base_url=origin) as client:
            for request_headers, message, extra, code in [
                ({'origin': origin}, command, {}, 401),
                ({**headers, 'origin': 'https://other.example'}, command, {}, 403),
                (headers, '/browse http://example.com\n任务', {}, 422),
                (headers, '/browse https://example.com/brief\n', {}, 422),
                (headers, command, {'use_tools': False}, 422),
            ]:
                response = await client.post('/api/chat/stream', headers=request_headers, json={'message': message, **extra})
                assert response.status_code == code, (extra, code, response.json())
            async with client_type(transport=httpx.ASGITransport(app=app, client=('192.168.1.9', 1234)),
                                   base_url=origin) as remote:
                forbidden = await remote.post('/api/chat/stream', headers=headers, json={'message': command})
                assert forbidden.status_code == 403
            assert not requests
            response = await client.post('/api/chat/stream', headers=headers, json={'message': command})
            assert response.status_code == 200
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
            done = next(event for event in events if event['type'] == 'done')
            assert done['message']['content'] == '页面讲的是示例内容'
            saved = main.load_conversation('alice', done['conversation']['id'])
            assert saved['messages'][0]['content'] == '总结这一页'
            assert 'https://example.com/brief' not in str(saved)

    asyncio.run(scenario())
    assert len(requests) == 1
