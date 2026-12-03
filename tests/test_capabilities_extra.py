"""Three more capabilities: pixelize (local), translate (channel), image_generate (platform).

Each test uses a temp user dir and a fake account name, so no real account data
is touched, and no network call is made.
"""
import asyncio
import io
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core import agent_jobs, capability_catalog, cutout_service
from core.agent_contracts import PolicyContext


def context(owner='owner-1'):
    return PolicyContext(owner=owner, entry='test')


def picture(size=(24, 24), background=(240, 240, 240, 255)) -> bytes:
    """Solid background with an opaque block inside: enough for the pixel pipeline."""
    from PIL import Image
    image = Image.new('RGBA', size, background)
    for x in range(6, 18):
        for y in range(4, 20):
            image.putpixel((x, y), (200, 40, 90, 255))
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


class CapabilityCase(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for item in (patch.object(agent_jobs, 'account_name', lambda owner: str(owner)),
                     patch('core.user_paths.user_data_dir', return_value=self.tmp.name),
                     patch('core.media_paths.user_data_dir', return_value=self.tmp.name),
                     patch('core.cutout_service.agent_jobs.account_name', lambda owner: str(owner))):
            item.start()
            self.addCleanup(item.stop)
        self.source = Path(self.tmp.name) / 'output' / 'owner-1' / 'art.png'
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.source.write_bytes(picture())
        capability_catalog.reload_capabilities()
        self.addCleanup(capability_catalog.reload_capabilities)


class CatalogWiringTest(CapabilityCase):
    def test_all_four_capabilities_are_listed(self):
        names = [item['name'] for item in
                 capability_catalog.list_capabilities('', 12, policy=context())['capabilities']]
        self.assertEqual(sorted(names), ['image_cutout', 'image_generate', 'pixelize_sprite', 'text_translate'])

    def test_page_catalog_describes_each_one(self):
        entries = {item['name']: item for item in capability_catalog.describe()}
        self.assertTrue(entries['pixelize_sprite']['needs_image'])
        self.assertFalse(entries['pixelize_sprite']['may_upload_offsite'])
        self.assertTrue(entries['image_generate']['may_upload_offsite'])
        self.assertEqual(entries['image_generate']['risk'], 'external_paid')
        self.assertEqual(entries['text_translate']['side_effect'], 'none')

    def test_every_capability_declares_an_execute(self):
        for name in capability_catalog._registry():
            detail = capability_catalog.get_capability(name, context())
            self.assertTrue(detail['one_liner'], name)
            self.assertEqual(detail['parameters']['type'], 'object', name)


class PixelizeTest(CapabilityCase):
    def _call(self, **arguments):
        return asyncio.run(capability_catalog.call_capability(
            'pixelize_sprite', arguments, context(), context().owner))

    def test_writes_svg_and_preview(self):
        result = self._call(ref='output:art.png', grid='32x32', colors=8)
        self.assertEqual(result['status'], 'done')
        urls = [item['url'] for item in result['artifacts']]
        self.assertEqual(len(urls), 2)
        svg_path = Path(self.tmp.name) / urls[0].lstrip('/')
        png_path = Path(self.tmp.name) / urls[1].lstrip('/')
        self.assertTrue(svg_path.is_file() and png_path.is_file())
        body = svg_path.read_text(encoding='utf-8')
        self.assertIn('<svg', body)
        self.assertLessEqual(body.count('<rect'), 32 * 32)
        self.assertEqual(result['artifacts'][0]['meta']['grid'], '32x32')

    def test_preview_can_be_skipped(self):
        result = self._call(ref='output:art.png', preview=False)
        self.assertEqual([item['kind'] for item in result['artifacts']], ['image/svg+xml'])

    def test_same_input_is_one_job_and_bad_grid_is_rejected(self):
        first = self._call(ref='output:art.png')
        second = self._call(ref='output:art.png')
        self.assertEqual(first['id'], second['id'])
        other = self._call(ref='output:art.png', colors=6)
        self.assertNotEqual(first['id'], other['id'])
        bad = self._call(ref='output:art.png', grid='500x500')
        self.assertEqual(bad['code'], 'cutout_failed')
        self.assertIn('8–128', bad['error'])

    def test_network_reference_is_refused(self):
        result = self._call(ref='https://example.com/a.png')
        self.assertEqual(result['code'], 'bad_ref')


class TranslateTest(CapabilityCase):
    def _patch_channel(self, fake):
        import importlib

        import main  # noqa: F401 — routers.translate imports main at module level
        return patch.object(importlib.import_module('routers.translate'), 'translate_text', fake)

    def test_uses_the_route_channel(self):
        calls = {}

        async def fake(payload):
            calls.update(payload)
            return {'success': True, 'result': 'hello'}

        with self._patch_channel(fake):
            result = asyncio.run(capability_catalog.call_capability(
                'text_translate', {'text': '你好', 'to': 'en'}, context(), context().owner))
        self.assertEqual(result['text'], 'hello')
        self.assertEqual(calls, {'text': '你好', 'direction': 'zh2en'})

    def test_route_failure_is_readable(self):
        async def fake(payload):
            return {'success': False, 'error': '未配置百度翻译 App ID 或 Secret Key'}

        with self._patch_channel(fake):
            result = asyncio.run(capability_catalog.call_capability(
                'text_translate', {'text': '你好'}, context(), context().owner))
        self.assertEqual(result['code'], 'translate_failed')
        self.assertIn('App ID', result['error'])

    def test_same_language_returns_the_original(self):
        result = asyncio.run(capability_catalog.call_capability(
            'text_translate', {'text': 'hi', 'from': 'en', 'to': 'en'}, context(), context().owner))
        self.assertEqual(result['text'], 'hi')


class ImageGenerateTest(CapabilityCase):
    def _fake_main(self, images=('/output/owner-1/zimage/a.png',), failure=None):
        module = types.SimpleNamespace()

        class Request:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        module.OnlineImageRequest = Request

        async def build(payload, username=None):
            build.payload, build.username = payload, username
            if failure:
                raise failure
            return {'images': list(images), 'model': 'fake-model', 'provider_id': 'fake-provider'}

        build.payload = build.username = None
        module.build_online_image_result = build
        return module, build

    def _call(self, arguments):
        return asyncio.run(capability_catalog.call_capability(
            'image_generate', arguments, context(), context().owner))

    def test_records_job_and_artifacts(self):
        module, build = self._fake_main()
        with patch.dict(sys.modules, {'main': module}):
            result = self._call({'prompt': 'a cat', 'size': '512x512'})
        self.assertEqual(result['status'], 'done')
        self.assertEqual(result['artifacts'][0]['url'], '/output/owner-1/zimage/a.png')
        self.assertEqual(build.username, 'owner-1')
        self.assertEqual(build.payload.feature, 'zimage')
        self.assertEqual(build.payload.size, '512x512')
        stored = agent_jobs.read('owner-1', result['id'])
        self.assertEqual(stored['capability'], 'image_generate')

    def test_failure_marks_the_job(self):
        module, _ = self._fake_main(failure=RuntimeError('生图排队已满'))
        with patch.dict(sys.modules, {'main': module}):
            result = self._call({'prompt': 'a cat'})
        self.assertEqual(result['code'], 'image_generate_failed')
        self.assertIn('排队已满', result['error'])
        self.assertEqual(agent_jobs.read('owner-1', result['job_id'])['status'], 'error')

    def test_unknown_return_does_not_fake_success(self):
        module, _ = self._fake_main(images=())
        with patch.dict(sys.modules, {'main': module}):
            result = self._call({'prompt': 'a cat'})
        self.assertEqual(result['code'], 'image_generate_failed')

    def test_empty_prompt_is_refused_before_any_call(self):
        module, build = self._fake_main()
        with patch.dict(sys.modules, {'main': module}):
            result = self._call({'prompt': '   '})
        self.assertEqual(result['code'], 'bad_prompt')
        self.assertIsNone(build.payload)


class IsolationTest(CapabilityCase):
    def test_other_account_cannot_pixelize_my_file(self):
        other = context('owner-2')
        result = asyncio.run(capability_catalog.call_capability(
            'pixelize_sprite', {'ref': 'output:art.png'}, other, other.owner))
        self.assertEqual(result['code'], 'bad_ref')
        self.assertIn('不属于当前账号', result['error'])
