"""角色写入口的部分提交契约。

背景：PersonaEdit 的 name/description/prompt/hidden 带非 None 默认值，
`model_dump(exclude_none=True)` 挡不住「只改一个字段」的提交把其余字段冲成空串，
样本角色砚秋的岗位规则正文就这样被清过一次。这里守住三条：
部分提交只覆盖传了的字段、显式传空仍然能清、新建仍给默认值。
"""
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI


def _seed(**extra):
    record = {'id': 'custom:abc', 'source': 'custom', 'name': '画师',
              'prompt': '你是画师，先看参考再动笔。', 'description': '画画的',
              'hidden': False, 'category': '程序与技术美术'}
    record.update(extra)
    return {'custom:abc': record}


class PersonaPartialEditTests(unittest.IsolatedAsyncioTestCase):
    def _client(self, root, records):
        import main  # noqa: F401  先完成装配，再取子模块本体
        ability_packs = import_module('routers.ability_packs')

        app = FastAPI()
        app.include_router(ability_packs.router)
        patches = (
            patch.object(ability_packs, '_username', return_value='tester'),
            patch.object(ability_packs, '_library_dir', return_value=root),
            patch.object(ability_packs, '_persona_file', return_value=root / 'personas.json'),
            patch.object(ability_packs, '_persona_overrides', return_value=records),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test')

    async def test_omitted_prompt_is_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            async with self._client(Path(directory), _seed()) as client:
                data = (await client.put('/api/packs/personas/custom:abc',
                                         json={'name': '画师', 'tags': ['工具链']})).json()
                self.assertEqual(data['prompt'], '你是画师，先看参考再动笔。')
                self.assertEqual(data['description'], '画画的')
                self.assertEqual(data['tags'], ['工具链'])

    async def test_explicit_prompt_still_replaces(self):
        with tempfile.TemporaryDirectory() as directory:
            async with self._client(Path(directory), _seed()) as client:
                data = (await client.put('/api/packs/personas/custom:abc',
                                         json={'name': '画师', 'prompt': '新正文'})).json()
                self.assertEqual(data['prompt'], '新正文')

    async def test_empty_prompt_can_be_cleared_on_purpose(self):
        with tempfile.TemporaryDirectory() as directory:
            async with self._client(Path(directory), _seed()) as client:
                data = (await client.put('/api/packs/personas/custom:abc',
                                         json={'name': '画师', 'prompt': ''})).json()
                self.assertEqual(data['prompt'], '')

    async def test_create_keeps_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            async with self._client(Path(directory), {}) as client:
                data = (await client.post('/api/packs/personas', json={'name': '新人'})).json()
                self.assertEqual(data['prompt'], '')
                self.assertFalse(data['hidden'])


class CleanPayloadTests(unittest.TestCase):
    def _ability_packs(self):
        import main  # noqa: F401  先完成装配，再取子模块本体
        return import_module('routers.ability_packs')

    def test_partial_drops_unsubmitted_defaults(self):
        ability_packs = self._ability_packs()
        payload = ability_packs.PersonaEdit(name='画师')
        self.assertEqual(ability_packs._clean_persona_payload(payload, partial=True), {'name': '画师'})

    def test_full_keeps_defaults_for_create(self):
        ability_packs = self._ability_packs()
        payload = ability_packs.PersonaEdit(name='画师')
        data = ability_packs._clean_persona_payload(payload)
        self.assertEqual(data['prompt'], '')
        self.assertIn('hidden', data)


if __name__ == '__main__':
    unittest.main()
