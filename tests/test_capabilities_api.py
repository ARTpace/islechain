"""Read-only capability catalog endpoint behind 设置 → 能力目录."""
import sys
import types
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import capabilities


def client_for(owner='owner-1'):
    fake_main = types.SimpleNamespace(
        account_dirname=lambda username=None: owner,
        load_api_providers=lambda: [{'id': 'comfly', 'image_models': ['flux']}],
        get_provider_api_key=lambda provider_id: 'sk-test',
        load_translate_config=lambda: {'provider_type': 'ai', 'ai_provider_id': 'comfly'},
    )
    app = FastAPI()
    app.include_router(capabilities.router)
    return TestClient(app), patch.dict(sys.modules, {'main': fake_main})


class CapabilityCatalogApiTest(unittest.TestCase):
    def test_lists_cutout_with_parameters(self):
        client, patched = client_for()
        with patched:
            response = client.get('/api/capabilities')
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        names = [item['name'] for item in data['capabilities']]
        self.assertIn('image_cutout', names)
        cutout = next(item for item in data['capabilities'] if item['name'] == 'image_cutout')
        self.assertEqual(cutout['parameters']['required'], ['ref'])
        self.assertIn('background', cutout['parameters']['properties'])
        self.assertTrue(cutout['may_upload_offsite'])
        self.assertEqual(cutout['risk'], 'mutating')

    def test_each_card_has_a_label_and_a_state(self):
        state = {'order': ['comfyui', 'onnx', 'remote'], 'backends': [
            {'id': 'onnx', 'label': '本地 ONNX', 'ready': True, 'detail': '已下载 1 个模型'},
            {'id': 'remote', 'label': '云端抠图', 'ready': False, 'detail': '未配置 API Key'},
        ]}
        client, patched = client_for()
        with patch('core.cutout_engine.status', return_value=state):
            with patched:
                data = client.get('/api/capabilities').json()
        cards = {item['name']: item for item in data['capabilities']}
        self.assertEqual(sorted(cards), ['image_cutout', 'image_generate', 'pixelize_sprite', 'text_translate'])
        self.assertEqual(cards['image_cutout']['label'], '抠图')
        self.assertTrue(cards['image_cutout']['state']['ready'])
        self.assertIn('onnx', cards['image_cutout']['state']['text'])
        self.assertTrue(cards['image_generate']['state']['ready'])
        self.assertTrue(cards['text_translate']['state']['ready'])
        self.assertEqual(cards['pixelize_sprite']['state']['text'], '本地可用')

    def test_missing_platform_shows_as_unconfigured(self):
        client, patched = client_for()
        with patched:
            sys.modules['main'].load_api_providers = lambda: []
            sys.modules['main'].load_translate_config = lambda: {'provider_type': 'baidu'}
            data = client.get('/api/capabilities').json()
        cards = {item['name']: item for item in data['capabilities']}
        self.assertFalse(cards['image_generate']['state']['ready'])
        self.assertIn('未配置', cards['image_generate']['state']['text'])
        self.assertFalse(cards['text_translate']['state']['ready'])
        self.assertIn('百度', cards['text_translate']['state']['text'])

    def test_reports_backend_readiness(self):
        state = {'order': ['comfyui', 'onnx', 'remote'], 'backends': [
            {'id': 'comfyui', 'label': 'ComfyUI', 'ready': True, 'detail': '已连接'},
            {'id': 'onnx', 'label': '本地 ONNX', 'ready': True, 'detail': '已下载 1/4 个模型'},
            {'id': 'remote', 'label': '云端抠图', 'ready': False, 'detail': '未配置 API Key'},
        ]}
        client, patched = client_for()
        with patch('core.cutout_engine.status', return_value=state):
            with patched:
                data = client.get('/api/capabilities').json()
        self.assertEqual([item['id'] for item in data['backends']], ['comfyui', 'onnx', 'remote'])
        self.assertEqual({item['id']: item['ready'] for item in data['backends']},
                         {'comfyui': True, 'onnx': True, 'remote': False})
        # ComfyUI is ready but the capability cannot call it yet — the page says so.
        self.assertEqual({item['id']: item['capability'] for item in data['backends']},
                         {'comfyui': False, 'onnx': True, 'remote': True})
        self.assertEqual(data['backend_order'], ['comfyui', 'onnx', 'remote'])
        self.assertEqual(data['meta_tools'], ['list_capabilities', 'get_capability', 'call_capability', 'job_status'])

    def test_backend_probe_failure_does_not_break_the_page(self):
        client, patched = client_for()
        with patch('core.cutout_engine.status', side_effect=RuntimeError('探测失败')):
            with patched:
                response = client.get('/api/capabilities')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['backends'], [])

    def test_unknown_capability_is_404(self):
        client, patched = client_for()
        with patched:
            self.assertEqual(client.get('/api/capabilities/nope').status_code, 404)

    def test_single_capability_detail(self):
        client, patched = client_for()
        with patched:
            data = client.get('/api/capabilities/image_cutout').json()
        self.assertEqual(data['one_liner'], '去背景，输出透明 PNG')
        self.assertIn('ref', data['parameters']['properties'])


if __name__ == '__main__':
    unittest.main()
