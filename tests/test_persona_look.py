import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import httpx

from core import persona_look


class NormalizeLookTests(unittest.TestCase):
    def test_fills_every_field(self):
        look = persona_look.normalize_look({}, 'custom:abc')
        self.assertEqual(set(look), set(persona_look.LOOK_FIELDS))

    def test_same_seed_same_look(self):
        self.assertEqual(persona_look.normalize_look({}, 'custom:abc'),
                         persona_look.normalize_look({}, 'custom:abc'))

    def test_seed_spreads_across_palette(self):
        looks = {tuple(sorted(persona_look.normalize_look({}, f'custom:{index}').items()))
                 for index in range(24)}
        self.assertGreater(len(looks), 3)

    def test_user_values_win_over_default(self):
        look = persona_look.normalize_look({'hair': '#C8CCD6', 'hat': 'cap'}, 'custom:abc')
        self.assertEqual(look['hair'], '#c8ccd6')
        self.assertEqual(look['hat'], 'cap')

    def test_bad_colour_falls_back(self):
        # 颜色会拼进 SVG 属性，非 #hex 一律丢掉，避免属性注入
        for bad in ('red', '#12', '#12345', '#fff" onload="alert(1)', 'javascript:x'):
            look = persona_look.normalize_look({'hair': bad, 'shirt': bad}, 'custom:abc')
            self.assertRegex(look['hair'], r'^#[0-9a-f]{6}$')
            self.assertNotIn('onload', look['hair'] + look['shirt'])

    def test_bad_parts_fall_back_to_default(self):
        base = persona_look.normalize_look({}, 'custom:abc')
        look = persona_look.normalize_look({'hat': 'crown', 'prop': 'gun', 'island': 'moon'}, 'custom:abc')
        self.assertEqual(look['hat'], base['hat'])
        self.assertEqual(look['prop'], base['prop'])
        self.assertEqual(look['island'], base['island'])

    def test_hat_and_prop_accept_known_ids(self):
        look = persona_look.normalize_look({'hat': 'goggles', 'prop': 'camera', 'island': 'sand'})
        self.assertEqual((look['hat'], look['prop'], look['island']), ('goggles', 'camera', 'sand'))


class HasLookTests(unittest.TestCase):
    def test_empty_is_not_configured(self):
        self.assertFalse(persona_look.has_look({}))
        self.assertFalse(persona_look.has_look(None))

    def test_any_real_field_counts(self):
        self.assertTrue(persona_look.has_look({'hat': 'cap'}))
        self.assertTrue(persona_look.has_look({'hair': '#c8ccd6'}))


class AvatarStyleTests(unittest.TestCase):
    def test_default_is_pixel(self):
        self.assertEqual(persona_look.normalize_avatar_style(''), 'pixel')
        self.assertEqual(persona_look.normalize_avatar_style(None), 'pixel')

    def test_unknown_falls_back_to_pixel(self):
        self.assertEqual(persona_look.normalize_avatar_style('emoji'), 'pixel')

    def test_portrait_kept(self):
        self.assertEqual(persona_look.normalize_avatar_style('portrait'), 'portrait')


class PaletteTests(unittest.TestCase):
    def test_palette_is_valid_and_unique(self):
        rows = persona_look.palette()
        self.assertGreaterEqual(len(rows), 6)
        self.assertEqual(len({tuple(sorted(row.items())) for row in rows}), len(rows))
        for row in rows:
            self.assertEqual(set(row), set(persona_look.LOOK_FIELDS))
            self.assertEqual(persona_look.normalize_look(row), row)


class PersonaLookApiTests(unittest.IsolatedAsyncioTestCase):
    def _client(self, root, records):
        import main  # noqa: F401  先完成装配，再取子模块本体
        ability_packs = import_module('routers.ability_packs')

        from fastapi import FastAPI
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

    async def test_palette_endpoint_lists_choices(self):
        with tempfile.TemporaryDirectory() as directory:
            async with self._client(Path(directory), {}) as client:
                data = (await client.get('/api/packs/persona-look/palette')).json()
                self.assertTrue(data['palette'])
                self.assertIn('wrench', data['props'])
                self.assertIn('grass', data['islands'])
                self.assertEqual(data['avatar_styles'], ['pixel', 'portrait'])

    async def test_summary_carries_normalized_look(self):
        with tempfile.TemporaryDirectory() as directory:
            records = {'custom:abc': {'id': 'custom:abc', 'source': 'custom', 'name': '画师',
                                     'look': {'hair': '#c8ccd6'}, 'avatar_style': 'portrait'}}
            async with self._client(Path(directory), records) as client:
                rows = (await client.get('/api/packs/personas')).json()['personas']
                row = next(item for item in rows if item['id'] == 'custom:abc')
                self.assertEqual(row['look']['hair'], '#c8ccd6')
                self.assertRegex(row['look']['shirt'], r'^#[0-9a-f]{6}$')
                self.assertEqual(row['avatar_style'], 'portrait')

    async def test_summary_defaults_to_pixel_avatar(self):
        with tempfile.TemporaryDirectory() as directory:
            records = {'custom:abc': {'id': 'custom:abc', 'source': 'custom', 'name': '画师'}}
            async with self._client(Path(directory), records) as client:
                rows = (await client.get('/api/packs/personas')).json()['personas']
                row = next(item for item in rows if item['id'] == 'custom:abc')
                self.assertEqual(row['avatar_style'], 'pixel')
                self.assertEqual(set(row['look']), set(persona_look.LOOK_FIELDS))


class WritePathKeepsLookTests(unittest.TestCase):
    def test_only_configured_look_is_stored(self):
        ability_packs = import_module('routers.ability_packs')
        payload = ability_packs.PersonaEdit(name='画师', look={'hat': 'cap'})
        self.assertEqual(ability_packs._clean_persona_payload(payload)['look'], {'hat': 'cap'})

    def test_empty_look_is_cleared(self):
        ability_packs = import_module('routers.ability_packs')
        payload = ability_packs.PersonaEdit(name='画师', look={})
        self.assertEqual(ability_packs._clean_persona_payload(payload)['look'], {})

    def test_missing_look_is_left_alone(self):
        ability_packs = import_module('routers.ability_packs')
        payload = ability_packs.PersonaEdit(name='画师')
        self.assertNotIn('look', ability_packs._clean_persona_payload(payload))


if __name__ == '__main__':
    unittest.main()
