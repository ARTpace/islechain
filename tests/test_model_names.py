"""模型名归一化回归：同一模型的多家写法要收敛，显示名要可读且可覆盖。"""
import unittest

from core.model_names import (auto_labels, canonical_id, group_models, split_model_id,
                              suggest_label)


class ModelNamesTests(unittest.TestCase):
    def test_split_platform_prefix(self):
        self.assertEqual(split_model_id('bt_gpt_image/gpt-image-2'), ('bt_gpt_image', 'gpt-image-2'))
        self.assertEqual(split_model_id('gpt-image-2'), ('', 'gpt-image-2'))
        self.assertEqual(split_model_id(''), ('', ''))

    def test_same_model_from_different_channels_gets_one_canonical_id(self):
        cases = [
            ('bt_gpt_image/gpt-image-2', 'gpt-image-2'),
            ('gpt_image_2', 'gpt-image-2'),
            ('GPT-Image-2', 'gpt-image-2'),
            ('openai/gpt-image-2', 'gpt-image-2'),
            ('bt_nano_banana/nano-banana', 'nano-banana'),
            ('nano_banana', 'nano-banana'),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(canonical_id(raw), expected)

    def test_version_and_variant_are_kept_apart(self):
        self.assertEqual(canonical_id('bt_gpt_image/gpt-image-2-5'), 'gpt-image-2.5')
        self.assertEqual(canonical_id('gpt-image-2.5'), 'gpt-image-2.5')
        self.assertEqual(canonical_id('nano-banana-pro'), 'nano-banana-pro')
        self.assertEqual(canonical_id('doubao/seedream-5.0-flash'), 'seedream-5.0-flash')

    def test_readable_labels(self):
        cases = {
            'bt_gpt_image/gpt-image-2': 'GPT Image 2',
            'bt_gpt_image/gpt-image-2.5': 'GPT Image 2.5',
            'bt_nano_banana/nano-banana-pro': 'Nano Banana Pro',
            'doubao/seedream-5.0-flash': 'Seedream 5.0 Flash',
            'jimeng-image-4k': '即梦 4K',
            'yuanbao/default': '元宝 · 默认',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(suggest_label(raw), expected)

    def test_unknown_model_keeps_its_own_name(self):
        self.assertEqual(canonical_id('kimi_text/kimi'), 'kimi')
        self.assertEqual(suggest_label('kimi_text/kimi'), 'kimi')
        self.assertEqual(suggest_label('vendor/weird-model-x'), 'weird-model-x')

    def test_auto_labels_covers_every_model(self):
        labels = auto_labels(['bt_gpt_image/gpt-image-2', '', 'kimi'])
        self.assertEqual(labels, {'bt_gpt_image/gpt-image-2': 'GPT Image 2', 'kimi': 'kimi'})

    def test_group_models_merges_routes_and_prefers_manual_label(self):
        providers = [
            {'id': 'webai2api', 'name': 'FreeApi', 'enabled': True,
             'image_models': ['bt_gpt_image/gpt-image-2', 'bt_nano_banana/nano-banana-2'],
             'model_labels': {}, 'model_labels_auto': {'bt_gpt_image/gpt-image-2': 'GPT Image 2'}},
            {'id': 'doubao', 'name': '豆包', 'enabled': True,
             'image_models': ['doubao/gpt-image-2'], 'model_labels': {'doubao/gpt-image-2': '我的 GPT'}},
            {'id': 'off', 'name': '停用通道', 'enabled': False, 'image_models': ['gpt-image-2']},
        ]
        groups = group_models(providers, 'image')
        by_id = {item['id']: item for item in groups}
        self.assertEqual(set(by_id), {'gpt-image-2', 'nano-banana-2'})
        gpt = by_id['gpt-image-2']
        self.assertEqual(gpt['label'], 'GPT Image 2')
        self.assertEqual([route['providerId'] for route in gpt['routes']], ['webai2api', 'doubao'])
        self.assertEqual(gpt['routes'][1]['label'], '我的 GPT')
        # 停用的通道不参与排序
        self.assertTrue(all(route['providerId'] != 'off' for route in gpt['routes']))

    def test_group_models_sorted_by_label(self):
        providers = [{'id': 'p', 'name': 'P', 'enabled': True,
                      'image_models': ['doubao/seedream-5.0-flash', 'gpt-image-2']}]
        self.assertEqual([item['label'] for item in group_models(providers)],
                         ['GPT Image 2', 'Seedream 5.0 Flash'])


if __name__ == '__main__':
    unittest.main()
