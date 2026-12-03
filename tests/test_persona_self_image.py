"""角色要能看到自己的头像/立绘：文字里有形象段落，问起长相时图随消息发过去。"""
import asyncio
import base64
import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI

import main
from core import agent_runtime, mcp_tools
from routers.chat import router

ability_packs = import_module("routers.ability_packs")
ORIGIN = 'http://127.0.0.1:7000'
PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')


def make_persona():
    return {
        'id': 'custom:look', 'name': '阿茶', 'description': '看板娘',
        'avatar': '/api/packs/persona-avatars/custom-look.png',
        'thumbnail': '/api/packs/persona-thumbnails/' + 'a' * 32 + '.png',
        'visual': {'strength': 'strict', 'image_prompt': '银发绿瞳，白衬衫', 'negative': '真人'},
        'look': {'species': 'cat', 'hair_style': 'twin', 'outfit': 'hoodie'},
        'ref_images': [],
    }


class AppearanceTextTests(unittest.TestCase):
    def test_text_mentions_visual_and_avatar(self):
        text = ability_packs.persona_appearance(make_persona())
        self.assertIn('银发绿瞳', text)
        self.assertIn('猫', text)
        self.assertIn('头像和立绘', text)

    def test_without_visual_returns_empty(self):
        self.assertEqual(ability_packs.persona_appearance({'id': 'x', 'name': '空'}), '')


class SelfImageStreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = self.root / 'library'
        (self.lib / 'thumbnails' / 'avatars').mkdir(parents=True)
        (self.lib / 'thumbnails' / 'avatars' / 'custom-look.png').write_bytes(PNG)
        (self.lib / 'thumbnails' / ('a' * 32 + '.png')).write_bytes(PNG)
        self.requests = []

        async def read_persona(*_a, **_k):
            return make_persona()

        self.patches = [
            patch.object(main, 'USER_DATA_DIR', str(self.root)),
            patch.object(main, 'CONVERSATION_DIR', str(self.root)),
            patch.object(main, 'load_users', lambda: {'alice': {'token': 'local'}}),
            patch.object(main, 'get_api_provider', lambda _: None),
            patch.object(main, 'resolve_chat_provider', lambda *_: ('https://model.example', {}, 'test')),
            patch.object(mcp_tools, 'servers', lambda: []),
            patch.object(ability_packs, 'read_persona', read_persona),
            patch.object(ability_packs, 'trial_context', lambda *_, **__: ['角色']),
            patch.object(ability_packs, '_skill_catalog_for_ratio', lambda: {}),
            patch.object(ability_packs, '_library_dir', lambda: self.lib),
            patch.object(ability_packs, 'recall_persona_memory', lambda *_, **__: ''),
            patch.object(ability_packs, 'desk_for_agent', lambda *_: {'notes': []}),
            patch.object(ability_packs, 'resolve_skill', lambda name: self.root / name),
            patch.object(main, 'ability_library_dir', lambda: str(self.lib)),
            patch('core.persona_runtime.build_context',
                  lambda *_, **__: {'equipped': [], 'scope': [], 'sections': []}),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def _run(self, message):
        def respond(request):
            payload = json.loads(request.content)
            self.requests.append(payload)
            return httpx.Response(200, text='data: ' + json.dumps(
                {"choices": [{"delta": {"content": "我有一头银发"}}]}) + '\n\ndata: [DONE]\n\n')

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
                                             json={'message': message, 'persona_id': 'custom:look'})
                self.assertEqual(response.status_code, 200, response.text)

        asyncio.run(scenario())

    @staticmethod
    def _image_parts(payload):
        return [part for item in payload['messages'] if isinstance(item.get('content'), list)
                for part in item['content'] if part.get('type') == 'image_url']

    def test_look_question_attaches_two_own_images(self):
        self._run('你长什么样？把头像和立绘说清楚')
        self.assertEqual(len(self._image_parts(self.requests[0])), 2)

    def test_plain_question_does_not_attach(self):
        self._run('帮我把这段规则理一理')
        self.assertEqual(self._image_parts(self.requests[0]), [])
