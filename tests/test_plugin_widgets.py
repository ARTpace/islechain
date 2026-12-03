"""插件组件（贡献插槽）与细粒度权限细节：schema 校验 + 目录透传 + 目标文案。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from core import node_catalog as catalog


def widget_node(widgets, type_id='demo.widget'):
    return {'typeId': type_id, 'version': '1.0.0', 'title': '组件插件',
            'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
            'execution': {'kind': 'host.text', 'operation': 'uppercase', 'textField': 'text'},
            'contributions': {'widgets': widgets}}


def http_node():
    return {'typeId': 'demo.http', 'version': '1.0.0', 'title': '远程改写',
            'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
            'execution': {'kind': 'host.http', 'textField': 'text',
                          'url': 'https://api.example.com/v1/rewrite',
                          'credentialRef': 'example-token',
                          'bodyFields': {'text': 'text'},
                          'polling': {'url': 'https://api.example.com/poll/{jobId}', 'jobIdPath': ['id']}}}


def cli_node():
    return {'typeId': 'unity.cli', 'version': '9.0.0', 'title': 'Unity 命令',
            'fields': [{'id': 'method', 'label': '方法', 'component': 'text', 'default': ''}],
            'execution': {'kind': 'host.cli'}}


def worker_node():
    return {'typeId': 'demo.worker', 'version': '1.0.0', 'title': 'Python 插件',
            'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
            'execution': {'kind': 'worker.python', 'textField': 'text', 'code': 'print(1)',
                          'dependencies': [{'name': 'numpy', 'version': '1.26.0'}]}}


class WidgetTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        replacement = patch.object(catalog, 'catalog_path', return_value=Path(directory.name) / 'catalog.json')
        replacement.start()
        self.addCleanup(replacement.stop)

    def test_widgets_survive_install_and_public_catalog(self):
        definition = widget_node([{'slot': 'chat.composer', 'title': '行数统计', 'body': '贴在输入框上方'}])
        catalog.install(definition)
        stored = catalog.public_catalog()['definitions'][0]
        self.assertEqual(stored['contributions']['widgets'],
                         [{'slot': 'chat.composer', 'title': '行数统计', 'body': '贴在输入框上方'}])

    def test_duplicate_slots_and_unknown_slots_are_rejected(self):
        with self.assertRaises(ValidationError):
            catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A'},
                                            {'slot': 'chat.composer', 'title': 'B'}]))
        with self.assertRaises(ValidationError):
            catalog.definition(widget_node([{'slot': 'chat.nowhere', 'title': 'A'}]))

    def test_widget_only_contribution_is_enough(self):
        definition = catalog.definition(widget_node([{'slot': 'canvas.panel', 'title': '侧栏'}]))
        self.assertEqual([item['slot'] for item in definition['contributions']['widgets']], ['canvas.panel'])


class WidgetActionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        replacement = patch.object(catalog, 'catalog_path', return_value=Path(directory.name) / 'catalog.json')
        replacement.start()
        self.addCleanup(replacement.stop)

    def test_actions_survive_install_and_public_catalog(self):
        actions = [{'key': 'fill', 'label': '填到输入框', 'kind': 'prompt', 'text': '统计这段的行数'},
                   {'key': 'copy', 'label': '复制格式', 'kind': 'copy', 'text': 'JSON'},
                   {'key': 'pick', 'label': '选我', 'kind': 'event'}]
        definition = widget_node([{'slot': 'chat.composer', 'title': '行数统计', 'actions': actions}])
        catalog.install(definition)
        stored = catalog.public_catalog()['definitions'][0]['contributions']['widgets'][0]
        self.assertEqual(stored['actions'], actions)

    def test_empty_actions_are_not_persisted(self):
        # 老插件不带 actions 时不能多出空数组，否则定义哈希变化会重新弹权限确认
        definition = catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A'}]))
        self.assertNotIn('actions', definition['contributions']['widgets'][0])

    def test_duplicate_action_keys_are_rejected(self):
        with self.assertRaises(ValidationError):
            catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A', 'actions': [
                {'key': 'go', 'label': '一', 'kind': 'event'},
                {'key': 'go', 'label': '二', 'kind': 'event'}]}]))

    def test_text_is_required_except_for_events(self):
        with self.assertRaises(ValidationError):
            catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A', 'actions': [
                {'key': 'fill', 'label': '填入', 'kind': 'prompt'}]}]))
        definition = catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A', 'actions': [
            {'key': 'pick', 'label': '选中', 'kind': 'event'}]}]))
        self.assertEqual(definition['contributions']['widgets'][0]['actions'][0]['kind'], 'event')

    def test_unknown_kind_and_too_many_actions_are_rejected(self):
        with self.assertRaises(ValidationError):
            catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A', 'actions': [
                {'key': 'x', 'label': 'X', 'kind': 'shell', 'text': 'rm -rf /'}]}]))
        with self.assertRaises(ValidationError):
            catalog.definition(widget_node([{'slot': 'chat.composer', 'title': 'A', 'actions': [
                {'key': 'a%d' % index, 'label': 'A', 'kind': 'event'} for index in range(5)]}]))


class PermissionDetailTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        replacement = patch.object(catalog, 'catalog_path', return_value=Path(directory.name) / 'catalog.json')
        replacement.start()
        self.addCleanup(replacement.stop)

    def details(self, definition):
        catalog.install(definition)
        key = definition['typeId'] + '@' + definition['version']
        return catalog.public_catalog()['permissionDetails'][key]

    def test_http_details_name_host_and_credential(self):
        labels = [item['label'] for item in self.details(http_node())]
        self.assertEqual(labels, ['向 api.example.com 发 HTTPS 请求', '引用本机凭据 example-token',
                                  '轮询 api.example.com 的任务状态'])

    def test_cli_and_worker_details_are_specific(self):
        self.assertEqual([item['label'] for item in self.details(cli_node())], ['调用 Unity batchmode'])
        catalog.install(worker_node())
        key = 'demo.worker@1.0.0'
        labels = [item['label'] for item in catalog.public_catalog()['permissionDetails'][key]]
        self.assertEqual(labels, ['在隔离 Python 进程里跑这个插件的代码', '加载依赖：numpy'])

    def test_confirmation_message_lists_concrete_targets(self):
        catalog.install(http_node())
        with self.assertRaises(catalog.ConfirmationRequired) as caught:
            catalog.set_enabled('demo.http', '1.0.0', True, catalog.public_catalog()['revision'])
        message = str(caught.exception)
        self.assertIn('api.example.com', message)
        self.assertIn('example-token', message)
        self.assertEqual([item['kind'] for item in caught.exception.details],
                         ['http-post', 'credential-reference', 'http-post'])

    def test_safe_plugins_report_no_details(self):
        definition = widget_node([{'slot': 'chat.composer', 'title': 'A'}])
        self.assertEqual(self.details(definition), [])


if __name__ == '__main__':
    unittest.main()


