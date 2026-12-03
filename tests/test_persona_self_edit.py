"""角色要能改「自己的一切信息」：设定、身份、标签、装备技能，但仍不许自己扩工具权限。"""
import asyncio
import json
import unittest
from importlib import import_module
from unittest.mock import patch

import httpx
from fastapi import FastAPI

import main
from core import agent_runtime, mcp_tools
from routers.chat import router

ability_packs = import_module("routers.ability_packs")
ORIGIN = 'http://127.0.0.1:7000'
PERSONA = {'id': 'custom:gulin', 'name': '顾临', 'equipped_skills': [], 'memory_auto': True}


class PersonaSelfEditTests(unittest.TestCase):
    def setUp(self):
        self.saved = {}

        def save_edit(item, updates):
            self.saved = dict(updates)
            return {**item, **updates}

        self.patches = [
            patch.object(ability_packs, 'resolve_persona', lambda _id: dict(PERSONA)),
            patch.object(ability_packs, '_save_persona_edit', save_edit),
            patch.object(ability_packs, 'persona_skill_files', lambda binding: None),
            patch.object(ability_packs, '_skill_catalog_for_ratio',
                         lambda: {'audio-design': {'name': 'audio-design'},
                                  'bevy-ecs': {'name': 'bevy-ecs'}}),
            patch.object(ability_packs, '_clean_persona_payload',
                         lambda payload, partial=False: {
                             key: value for key, value in payload.model_dump(exclude_none=True).items()
                             if not partial or key in payload.model_fields_set}),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()

    def test_identity_tags_and_skill_bindings_are_accepted(self):
        updated = ability_packs.update_persona_fields('custom:gulin', {
            'name': '顾临（新版）', 'identity': '玩法策划', 'tags': ['策划'],
            'skill_bindings': [{'skill': 'audio-design'}, {'skill': 'bevy-ecs', 'mode': 'keyword',
                                                          'keywords': ['ECS']}],
            # 这些是用户授权范围，角色自己不能改
            'server_ids': ['s1'], 'allowed_cli': ['claude'], 'trusted_tools': ['shell_run'],
            'hidden': True,
        })
        self.assertEqual(updated['name'], '顾临（新版）')
        self.assertEqual(updated['identity'], '玩法策划')
        self.assertEqual([item['skill'] for item in updated['skill_bindings']], ['audio-design', 'bevy-ecs'])
        self.assertEqual(updated['skill_bindings'][1]['mode'], 'keyword')
        for key in ('server_ids', 'allowed_cli', 'trusted_tools', 'hidden'):
            self.assertNotIn(key, self.saved)

    def test_missing_skill_is_rejected(self):
        with self.assertRaises(ValueError):
            ability_packs.update_persona_fields('custom:gulin', {'skill_bindings': [{'skill': 'ghost'}]})


class PersonaChatSelfEditStreamTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.calls = []
        self.requests = []

        async def read_persona(*_args, **_kwargs):
            return dict(PERSONA)

        def update_fields(persona_id, fields):
            self.calls.append((persona_id, fields))
            return {'id': persona_id, 'name': fields.get('name') or '顾临'}

        self.patches = [
            patch.object(main, 'USER_DATA_DIR', str(root)),
            patch.object(main, 'CONVERSATION_DIR', str(root)),
            patch.object(main, 'load_users', lambda: {'alice': {'token': 'local'}}),
            patch.object(main, 'get_api_provider', lambda _: None),
            patch.object(main, 'resolve_chat_provider', lambda *_: ('https://model.example', {}, 'test')),
            patch.object(mcp_tools, 'servers', lambda: []),
            patch.object(ability_packs, 'read_persona', read_persona),
            patch.object(ability_packs, 'trial_context', lambda *_, **__: ['角色']),
            patch.object(ability_packs, '_skill_catalog_for_ratio', lambda: {}),
            patch.object(ability_packs, '_library_dir', lambda: root / 'library'),
            patch.object(ability_packs, 'recall_persona_memory', lambda *_, **__: ''),
            patch.object(ability_packs, 'desk_for_agent', lambda *_: {'notes': []}),
            patch.object(ability_packs, 'append_desk_note', lambda *_, **__: {'text': '', 'stamp': 0}),
            patch.object(ability_packs, 'resolve_skill', lambda name: root / name),
            patch.object(ability_packs, 'update_persona_fields', update_fields),
            patch.object(main, 'ability_library_dir', lambda: str(root / 'library')),
            patch('core.persona_runtime.build_context',
                  lambda *_, **__: {'equipped': [], 'scope': [], 'sections': []}),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def test_persona_update_is_advertised_and_executed(self):
        def respond(request):
            payload = json.loads(request.content)
            self.requests.append(payload)
            names = {item['function']['name'] for item in payload.get('tools') or []}
            self.assertIn('persona_update', names)
            self.assertIn('pin_memory', names)
            self.assertNotIn('shell_run', names)
            if len(self.requests) == 1:
                delta = {'tool_calls': [{'index': 0, 'id': 'call-0', 'type': 'function', 'function': {
                    'name': 'persona_update',
                    'arguments': json.dumps({'name': '顾临·二期', 'tags': ['策划']}, ensure_ascii=False)}}]}
            else:
                self.assertIn('updated', json.loads(payload['messages'][-1]['content']))
                delta = {'content': '名字改好了'}
            return httpx.Response(200, text=f'data: {json.dumps({"choices": [{"delta": delta}]}, ensure_ascii=False)}\n\n'
                                            'data: [DONE]\n\n')

        client_type = httpx.AsyncClient
        patcher = patch.object(agent_runtime.httpx, 'AsyncClient',
                               lambda **options: client_type(transport=httpx.MockTransport(respond), **options))
        patcher.start()
        self.patches.append(patcher)
        app = FastAPI()
        app.add_middleware(main.RequestTokenMiddleware)
        app.include_router(router)

        async def scenario():
            async with client_type(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
                response = await client.post('/api/chat/stream',
                                             headers={'origin': ORIGIN, 'authorization': 'Bearer local'},
                                             json={'message': '你以后叫顾临·二期', 'persona_id': PERSONA['id']})
                self.assertEqual(response.status_code, 200, response.text)
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                self.assertTrue(any(event['type'] == 'tool' and event['status'] == 'completed' for event in events))

        asyncio.run(scenario())
        self.assertTrue(self.calls)
        persona_id, fields = self.calls[0]
        self.assertEqual(persona_id, PERSONA['id'])
        self.assertEqual(fields['name'], '顾临·二期')
        self.assertEqual(fields['tags'], ['策划'])
