"""插件启用的权限闸门：会碰命令/网络/代码/依赖的插件，首次启用必须显式确认。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import node_catalog as catalog


def text_node():
    return {'typeId': 'demo.text', 'version': '1.0.0', 'title': '文本',
            'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
            'execution': {'kind': 'host.text', 'operation': 'uppercase', 'textField': 'text'}}


def cli_node():
    return {'typeId': 'demo.cli', 'version': '1.0.0', 'title': '命令',
            'fields': [{'id': 'text', 'label': '参数', 'component': 'text', 'default': ''}],
            'execution': {'kind': 'host.cli'}}


class PermissionGateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        replacement = patch.object(catalog, 'catalog_path', return_value=Path(directory.name) / 'catalog.json')
        replacement.start()
        self.addCleanup(replacement.stop)
        catalog.install(text_node())
        catalog.install(cli_node())

    def revision(self):
        return catalog.public_catalog()['revision']

    def test_public_catalog_exposes_permissions(self):
        result = catalog.public_catalog()
        by_id = {item['typeId']: result['permissions'][item['typeId'] + '@' + item['version']]
                 for item in result['definitions'] if item['typeId'] in ('demo.text', 'demo.cli')}
        self.assertEqual(by_id['demo.text'], [])
        self.assertEqual(by_id['demo.cli'], ['local-process'])
        self.assertEqual(result['confirmed'], [])

    def test_enabling_sensitive_plugin_without_confirm_is_refused(self):
        revision = self.revision()
        catalog.set_enabled('demo.cli', '1.0.0', False, revision)
        with self.assertRaises(catalog.ConfirmationRequired) as caught:
            catalog.set_enabled('demo.cli', '1.0.0', True, self.revision())
        self.assertEqual(caught.exception.key, 'demo.cli@1.0.0')
        self.assertEqual(caught.exception.permissions, ['local-process'])
        self.assertIn('需要确认', str(caught.exception))
        self.assertIn('demo.cli@1.0.0', catalog.public_catalog()['disabled'], 'refused enable must not flip state')

    def test_confirm_enables_and_is_remembered(self):
        revision = self.revision()
        catalog.set_enabled('demo.cli', '1.0.0', False, revision)
        result = catalog.set_enabled('demo.cli', '1.0.0', True, self.revision(), confirm=True)
        self.assertNotIn('demo.cli@1.0.0', result['disabled'])
        self.assertEqual(result['confirmed'], ['demo.cli@1.0.0'])
        catalog.set_enabled('demo.cli', '1.0.0', False, result['revision'])
        again = catalog.set_enabled('demo.cli', '1.0.0', True, self.revision())
        self.assertNotIn('demo.cli@1.0.0', again['disabled'], 'second enable reuses the stored confirmation')

    def test_plain_plugin_needs_no_confirmation(self):
        catalog.set_enabled('demo.text', '1.0.0', False, self.revision())
        result = catalog.set_enabled('demo.text', '1.0.0', True, self.revision())
        self.assertNotIn('demo.text@1.0.0', result['disabled'])
        self.assertEqual(result['confirmed'], [], 'safe executors never record a confirmation')


if __name__ == '__main__':
    unittest.main()

