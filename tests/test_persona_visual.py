import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image

from core.persona_card_png import blank_png, embed, extract
from core.persona_runtime import strip_handoff
from core.persona_visual import (
    compose, compose_system, context_lines, has_visual, is_active, normalize_visual, wants_character,
)


class NormalizeTests(unittest.TestCase):
    def test_missing_and_invalid_values_fall_back(self):
        visual = normalize_visual(None)
        self.assertEqual(visual, {'image_prompt': '', 'negative': '', 'loras': [], 'strength': 'soft'})
        visual = normalize_visual({'strength': 'LOUD', 'loras': 'nope'})
        self.assertEqual(visual['strength'], 'soft')
        self.assertEqual(visual['loras'], [])

    def test_loras_dedupe_and_clamp(self):
        visual = normalize_visual({'loras': [
            {'name': 'charA', 'strength': 9},
            {'name': 'chara', 'strength': 0.7},
            'charB',
            {'name': '  ', 'strength': 1},
        ]})
        # 同名按 casefold 去重、保留首次出现的位置，后写的值算数
        self.assertEqual([item['name'] for item in visual['loras']], ['chara', 'charB'])
        self.assertEqual(visual['loras'][0]['strength'], 0.7)
        self.assertEqual(visual['loras'][1]['strength'], 1.0)

    def test_strength_only_is_not_a_visual(self):
        self.assertFalse(has_visual({'strength': 'strict'}))
        self.assertFalse(is_active({'strength': 'strict'}))
        self.assertTrue(is_active({'strength': 'soft', 'image_prompt': 'silver hair'}))


class WantsCharacterTests(unittest.TestCase):
    """配了形象 ≠ 每张图都要出现这个人。只有点名才注入。"""

    def test_plain_scene_never_pulls_the_character_in(self):
        self.assertFalse(wants_character('晨雾山谷，古桥村落，体积光压山脊，matte painting'))
        self.assertFalse(wants_character('a foggy valley with an old stone bridge', '砚秋'))
        self.assertFalse(wants_character('画一个女孩站在桥上'))
        self.assertFalse(wants_character(''))

    def test_name_or_strong_cue_counts_as_named(self):
        self.assertTrue(wants_character('画一下砚秋站在古桥上', '砚秋'))
        self.assertTrue(wants_character('来张她的立绘'))
        self.assertTrue(wants_character('这个角色换成战斗姿态'))
        # 英文泛称不算：her 既可能是角色也可能是路人，误判比漏判更糟（会毁掉整张图）
        self.assertFalse(wants_character('draw her standing on the bridge', '砚秋'))


class ContextTests(unittest.TestCase):
    def test_off_gives_no_context(self):
        self.assertEqual(context_lines({'strength': 'off', 'image_prompt': 'x'}, requested=True), [])

    def test_not_requested_gives_no_context(self):
        # 默认值就是「不给」：新调用点忘记传 requested 也不会误注入
        for strength in ('soft', 'strict'):
            self.assertEqual(context_lines({'strength': strength, 'image_prompt': 'silver hair'}), [])

    def test_soft_lists_appearance_and_negative(self):
        lines = context_lines({'strength': 'soft', 'image_prompt': 'silver hair, red eyes',
                               'negative': 'hat'}, requested=True)
        text = '\n'.join(lines)
        self.assertIn('silver hair, red eyes', text)
        self.assertIn('不要出现：hat', text)
        self.assertNotIn('必须沿用', text)


class ComposeTests(unittest.TestCase):
    def test_off_and_soft_keep_parameters(self):
        for strength in ('off', 'soft'):
            result = compose('a girl', 'lowres', [{'name': 'u', 'strength': 1}],
                             {'strength': strength, 'image_prompt': 'silver hair', 'negative': 'hat'},
                             requested=True)
            self.assertEqual(result['prompt'], 'a girl')
            self.assertEqual(result['negative'], 'lowres')
            self.assertEqual(result['applied'], [])

    def test_strict_without_request_keeps_parameters(self):
        # 关键回归：strict 也不能无条件拼前缀，否则画风景会强制长出角色
        result = compose('foggy valley, old stone bridge', '', [], {
            'strength': 'strict', 'image_prompt': 'silver hair, navy jacket',
            'negative': 'hat', 'loras': [{'name': 'anima', 'strength': 0.6}]})
        self.assertEqual(result['prompt'], 'foggy valley, old stone bridge')
        self.assertEqual(result['negative'], '')
        self.assertEqual(result['loras'], [])
        self.assertEqual(result['applied'], [])

    def test_strict_prefixes_and_merges(self):
        result = compose('a girl standing', 'lowres', [{'name': 'u', 'strength': 1}],
                         {'strength': 'strict', 'image_prompt': 'silver hair',
                          'negative': 'hat, lowres', 'loras': [{'name': 'u', 'strength': 0.6}]},
                         requested=True)
        self.assertEqual(result['prompt'], 'silver hair, a girl standing')
        self.assertEqual(result['negative'], 'lowres, hat')
        self.assertEqual(result['loras'], [{'name': 'u', 'strength': 0.6}])
        self.assertIn('形象锚定', result['applied'])

    def test_strict_does_not_repeat_prefix(self):
        result = compose('silver hair, smile', '', [],
                         {'strength': 'strict', 'image_prompt': 'silver hair'}, requested=True)
        self.assertEqual(result['prompt'], 'silver hair, smile')
        self.assertNotIn('形象锚定', result['applied'])

    def test_strict_keeps_empty_prompt_clean(self):
        result = compose('', '', [], {'strength': 'strict', 'image_prompt': 'silver hair'}, requested=True)
        self.assertEqual(result['prompt'], 'silver hair')
        self.assertEqual(result['negative'], '')


class SystemPromptTests(unittest.TestCase):
    def test_persona_and_protocol_both_survive(self):
        text = compose_system(['岗位规则：判断画面', '形象：银发'], '用户要画图时输出 IMAGE', 'fallback')
        self.assertIn('岗位规则：判断画面', text)
        self.assertIn('形象：银发', text)
        self.assertTrue(text.rstrip().endswith('IMAGE'))

    def test_empty_protocol_keeps_persona_only(self):
        self.assertEqual(compose_system(['角色'], '', 'fallback'), '角色')

    def test_no_sections_falls_back(self):
        self.assertEqual(compose_system([], '', '默认'), '默认')
        self.assertEqual(compose_system(None, '  ', '默认'), '默认')


class CardTransportTests(unittest.TestCase):
    def test_visual_and_refs_survive_card_roundtrip(self):
        ref = 'data:image/png;base64,' + 'A' * 900
        card = {
            'card_version': 2, 'name': '画师',
            'visual': {'image_prompt': 'silver hair, red eyes', 'strength': 'strict',
                       'loras': [{'name': 'chara', 'strength': 0.8}]},
            'visual_refs': [{'name': 'ref1', 'data': ref}],
            'ref': 'C:/Users/a.png',
        }
        data = extract(embed(blank_png(), card))
        self.assertEqual(data['card_version'], 2)
        self.assertEqual(data['visual']['image_prompt'], 'silver hair, red eyes')
        self.assertEqual(data['visual_refs'][0]['data'], ref)
        # 本机绝对路径照旧被抹掉，视觉数据不受影响
        self.assertEqual(data['ref'], '')

    def test_long_data_starting_with_slash_is_not_a_path(self):
        payload = '/' + 'B' * 900
        self.assertEqual(strip_handoff(payload), payload)
        self.assertEqual(strip_handoff('/Users/me/a.png'), '')

    def test_card_without_card_version_still_reads(self):
        data = extract(embed(blank_png(), {'name': '旧卡', 'prompt': '判断'}))
        self.assertNotIn('card_version', data)
        self.assertFalse(has_visual(data.get('visual')))


class VisualApiTests(unittest.IsolatedAsyncioTestCase):
    async def _client(self, root, persona, records):
        import httpx
        from fastapi import FastAPI
        from importlib import import_module

        # 入口约定见 routers/__init__.py：先 import main 完成装配，再取子模块本体做 patch
        import main  # noqa: F401
        ability_packs = import_module('routers.ability_packs')
        persona_visual = import_module('routers.persona_visual')

        app = FastAPI()
        app.include_router(persona_visual.router)
        patches = (
            patch.object(ability_packs, '_username', return_value='tester'),
            # 模拟落盘后重新读取：上传/删除写进 records，下一次读就该看到新值
            patch.object(ability_packs, 'read_persona',
                         new=AsyncMock(side_effect=lambda name, request: records.get(name, persona))),
            patch.object(ability_packs, '_library_dir', return_value=root),
            patch.object(ability_packs, '_persona_file', return_value=root / 'personas.json'),
            patch.object(ability_packs, '_persona_overrides', return_value=records),
            patch('routers.persona_system._ref_media', return_value=['data:image/png;base64,AAAA']),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test')

    async def test_visual_payload_is_compiled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            persona = {'id': 'custom:abc', 'name': '画师', 'ref_images': [],
                       'visual': {'image_prompt': 'silver hair', 'negative': 'hat', 'strength': 'strict'}}
            async with await self._client(root, persona, {'custom:abc': dict(persona)}) as client:
                result = await client.get('/api/packs/personas/custom:abc/visual')
                self.assertEqual(result.status_code, 200)
                data = result.json()
                self.assertTrue(data['active'])
                self.assertTrue(data['configured'])
                self.assertEqual(data['visual']['strength'], 'strict')
                self.assertEqual(data['ref_count'], 0)
                self.assertTrue(any('silver hair' in line for line in data['context']))

    async def test_empty_visual_is_inactive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            persona = {'id': 'custom:abc', 'name': '空角色', 'ref_images': []}
            async with await self._client(root, persona, {'custom:abc': dict(persona)}) as client:
                data = (await client.get('/api/packs/personas/custom:abc/visual')).json()
                self.assertFalse(data['active'])
                self.assertFalse(data['configured'])
                self.assertEqual(data['visual']['strength'], 'soft')
                self.assertEqual(data['context'], [])

    async def test_upload_list_delete_refs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            persona = {'id': 'custom:abc', 'name': '画师', 'ref_images': []}
            records = {'custom:abc': dict(persona)}
            buffer = io.BytesIO()
            Image.new('RGB', (8, 6), 'red').save(buffer, format='PNG')
            async with await self._client(root, persona, records) as client:
                upload = await client.post('/api/packs/personas/custom:abc/refs',
                                           files=[('files', ('a.png', buffer.getvalue(), 'image/png'))])
                self.assertEqual(upload.status_code, 200, upload.text)
                refs = upload.json()['ref_images']
                self.assertEqual(len(refs), 1)
                self.assertTrue(refs[0].startswith('refs/'))
                stored = root / refs[0]
                self.assertTrue(stored.is_file())
                with Image.open(stored) as image:
                    self.assertEqual(image.size, (8, 6))
                # 写回档案，后续整份保存才不会把手里的旧值盖回去
                self.assertEqual(records['custom:abc']['ref_images'], refs)

                served = await client.get('/api/packs/persona-refs/' + Path(refs[0]).name)
                self.assertEqual(served.status_code, 200)

                removed = await client.delete('/api/packs/personas/custom:abc/refs/0')
                self.assertEqual(removed.status_code, 200)
                self.assertEqual(removed.json()['ref_images'], [])
                self.assertFalse(stored.exists())

    async def test_ref_limit_and_bad_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            persona = {'id': 'custom:abc', 'name': '画师', 'ref_images': ['refs/1.png', 'refs/2.png', 'refs/3.png']}
            async with await self._client(root, persona, {'custom:abc': dict(persona)}) as client:
                buffer = io.BytesIO()
                Image.new('RGB', (4, 4), 'blue').save(buffer, format='PNG')
                too_many = await client.post('/api/packs/personas/custom:abc/refs',
                                             files=[('files', ('a.png', buffer.getvalue(), 'image/png'))])
                self.assertEqual(too_many.status_code, 422)
                persona['ref_images'] = []
                bad = await client.post('/api/packs/personas/custom:abc/refs',
                                        files=[('files', ('a.txt', b'not an image', 'text/plain'))])
                self.assertEqual(bad.status_code, 422)


class WritePathTests(unittest.TestCase):
    def _ability(self):
        import main  # noqa: F401
        from importlib import import_module
        return import_module('routers.ability_packs')

    def test_payload_cleaning_is_idempotent(self):
        ability = self._ability()
        payload = ability.PersonaEdit(name='角色', visual={
            'strength': 'bad', 'image_prompt': 'a' * 3000,
            'loras': [{'name': 'chara', 'strength': 9}],
        })
        data = ability._clean_persona_payload(payload)
        self.assertEqual(data['visual']['strength'], 'soft')
        self.assertEqual(len(data['visual']['image_prompt']), 2000)
        self.assertEqual(data['visual']['loras'][0]['strength'], 2.0)
        # 只有强度没有内容 → 存空对象，供前端清除
        empty = ability._clean_persona_payload(ability.PersonaEdit(name='角色', visual={'strength': 'strict'}))
        self.assertEqual(empty['visual'], {})
        # 不传 visual 时不写这个键，编辑接口保持原值
        self.assertNotIn('visual', ability._clean_persona_payload(ability.PersonaEdit(name='角色')))

    def test_build_context_injects_appearance_only_when_asked(self):
        from core.persona_runtime import build_context

        persona = {'name': '砚秋', 'prompt': '判断画面',
                   'visual': {'image_prompt': 'silver hair', 'strength': 'soft'}}
        # 画风景：形象不进上下文（曾经的 bug 就在这里——无条件注入，图里必出角色）
        scene = build_context(persona, {}, '晨雾山谷，古桥村落，体积光压山脊，matte painting')
        self.assertFalse(any('silver hair' in section for section in scene['sections']))
        # 点名要这个角色：注入
        named = build_context(persona, {}, '画一下砚秋站在古桥上')
        self.assertTrue(any('silver hair' in section for section in named['sections']))
        # off 连点名都不注入
        off = build_context({**persona, 'visual': {'image_prompt': 'silver hair', 'strength': 'off'}},
                            {}, '画一下砚秋')
        self.assertFalse(any('silver hair' in section for section in off['sections']))


class CardVisualRoundTripTests(unittest.IsolatedAsyncioTestCase):
    async def test_card_carries_visual_and_refs(self):
        import httpx
        from fastapi import FastAPI
        from importlib import import_module

        import main  # noqa: F401
        ability_packs = import_module('routers.ability_packs')
        persona_system = import_module('routers.persona_system')

        app = FastAPI()
        app.include_router(persona_system.router)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'refs').mkdir()
            Image.new('RGB', (8, 8), 'purple').save(root / 'refs' / ('a' * 32 + '.png'))
            persona = {
                'id': 'custom:abc', 'name': '画师', 'prompt': '判断画面',
                'visual': {'image_prompt': 'silver hair', 'negative': 'hat',
                           'loras': [{'name': 'chara', 'strength': 0.8}], 'strength': 'strict'},
                'ref_images': ['refs/' + 'a' * 32 + '.png'],
            }
            records = {}
            with (patch.object(ability_packs, '_username', return_value='tester'),
                  patch.object(persona_system, '_username', return_value='tester'),
                  patch.object(ability_packs, 'read_persona',
                               new=AsyncMock(return_value=persona)),
                  patch.object(persona_system, '_library_dir', return_value=root),
                  patch.object(persona_system, '_persona_file', return_value=root / 'personas.json'),
                  patch.object(persona_system, '_persona_overrides', return_value=records),
                  patch.object(ability_packs, '_persona_file', return_value=root / 'personas.json'),
                  patch.object(ability_packs, '_persona_overrides', return_value=records),
                  patch.object(ability_packs, 'memory_path',
                               side_effect=lambda key: root / (key.replace(':', '-') + '.json'))):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                    card = await client.get('/api/packs/personas/custom:abc/export.png')
                    self.assertEqual(card.status_code, 200)
                    preview = (await client.post('/api/packs/personas/import-card', content=card.content)).json()
                    self.assertEqual(preview['persona']['card_version'], 3)
                    self.assertEqual(preview['persona']['visual']['strength'], 'strict')
                    self.assertTrue(preview['persona']['visual_refs'][0]['data'].startswith('data:image/png;base64,'))

                    created = await client.post('/api/packs/personas/import-card?create=true', content=card.content)
                    self.assertEqual(created.status_code, 200, created.text)
                    item = created.json()['persona']
                    self.assertEqual(item['visual']['image_prompt'], 'silver hair')
                    self.assertEqual(item['ref_images'][0].split('/')[0], 'refs')
                    restored = root / item['ref_images'][0]
                    self.assertTrue(restored.is_file())
                    with Image.open(restored) as image:
                        self.assertEqual(image.size, (8, 8))
                    self.assertEqual(records[item['id']]['visual']['loras'][0]['name'], 'chara')


if __name__ == '__main__':
    unittest.main()
