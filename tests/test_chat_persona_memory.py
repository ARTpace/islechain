"""角色对话页要真能改自己的记忆：工具得发下去，而且只放开记忆写入。"""
import asyncio
import json

import httpx
from fastapi import FastAPI

import main
from core import agent_runtime, mcp_tools
from routers import ability_packs
from routers.chat import router

ORIGIN = 'http://127.0.0.1:7000'
HEADERS = {'origin': ORIGIN, 'authorization': 'Bearer local'}
PERSONA = {'id': 'custom:gulin', 'name': '顾临', 'equipped_skills': [], 'memory_auto': True}


def test_persona_chat_advertises_memory_tools_and_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'USER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'CONVERSATION_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'load_users', lambda: {'alice': {'token': 'local'}})
    monkeypatch.setattr(main, 'get_api_provider', lambda _: None)
    monkeypatch.setattr(main, 'resolve_chat_provider', lambda *_: ('https://model.example', {}, 'test'))
    monkeypatch.setattr(mcp_tools, 'servers', lambda: [])
    monkeypatch.setattr(ability_packs, '_library_dir', lambda: tmp_path / 'library')
    monkeypatch.setattr(ability_packs, 'recall_persona_memory', lambda *_, **__: '')
    monkeypatch.setattr(ability_packs, 'desk_for_agent', lambda *_: {'notes': []})
    monkeypatch.setattr(ability_packs, 'append_desk_note', lambda *_, **__: {'text': '', 'stamp': 0})
    monkeypatch.setattr(ability_packs, 'resolve_skill', lambda name: tmp_path / name)
    monkeypatch.setattr('core.persona_runtime.build_context',
                        lambda *_, **__: {'equipped': [], 'scope': [], 'sections': []})
    monkeypatch.setattr(ability_packs, '_skill_catalog_for_ratio', lambda: {})

    async def read_persona(*_args, **_kwargs):
        return dict(PERSONA)

    monkeypatch.setattr(ability_packs, 'read_persona', read_persona)
    monkeypatch.setattr(ability_packs, 'trial_context', lambda *_, **__: ['角色'])
    saved = []

    def add_role_memory(persona_id, text, **kwargs):
        saved.append((persona_id, text, kwargs))
        return {'saved': text}

    monkeypatch.setattr(ability_packs, 'add_role_memory', add_role_memory)

    requests = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        names = {item['function']['name'] for item in payload.get('tools') or []}
        assert 'memory_write' in names and 'memory_forget' in names
        # 只读底线还在：文件写入、命令执行、全局配置这些不能发给角色对话
        assert not {'fs_write', 'fs_edit', 'shell_run', 'mcp_toggle', 'global_rule_write'} & names
        if len(requests) == 1:
            delta = {'tool_calls': [{'index': 0, 'id': 'call-0', 'type': 'function', 'function': {
                'name': 'memory_write',
                'arguments': json.dumps({'text': '用户希望被叫焕亮', 'track': 'profile'}, ensure_ascii=False)}}]}
        else:
            assert json.loads(payload['messages'][-1]['content']).get('saved')
            delta = {'content': '记好了'}
        return httpx.Response(200, text=f'data: {json.dumps({"choices": [{"delta": delta}]}, ensure_ascii=False)}\n\n'
                                        'data: [DONE]\n\n')

    client_type = httpx.AsyncClient
    monkeypatch.setattr(agent_runtime.httpx, 'AsyncClient',
                        lambda **options: client_type(transport=httpx.MockTransport(respond), **options))
    app = FastAPI()
    app.add_middleware(main.RequestTokenMiddleware)
    app.include_router(router)

    async def scenario():
        async with client_type(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            response = await client.post('/api/chat/stream', headers=HEADERS,
                                         json={'message': '以后叫我焕亮', 'persona_id': PERSONA['id']})
            assert response.status_code == 200, response.text
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
            assert any(event['type'] == 'tool' and event['status'] == 'completed' for event in events)

    asyncio.run(scenario())
    assert saved and saved[0][0] == PERSONA['id']
    assert len(requests) == 2
