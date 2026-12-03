import io
import json
import stat
import unittest
import zipfile

from core.node_plugin_package import export_package, import_package
from core import node_catalog


def sample():
    return {'typeId': 'test.package', 'version': '1.0.0', 'title': '打包测试',
            'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
            'execution': {'kind': 'host.text', 'textField': 'text', 'operation': 'uppercase'}}


class PackageTests(unittest.TestCase):
    def package(self, files):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, value in files:
                archive.writestr(name, value)
        return stream.getvalue()

    def files(self):
        with zipfile.ZipFile(io.BytesIO(export_package(sample(), [{'expectedText': ''}]))) as archive:
            return [(name, archive.read(name)) for name in archive.namelist()]

    def test_round_trip_preserves_identity_and_test_data_without_authorization(self):
        item, tests = import_package(export_package(sample(), [{'params': {'text': 'hi'}, 'expectedText': 'HI'}]))
        self.assertEqual(item['typeId'], 'test.package')
        self.assertEqual(tests[0]['expectedText'], 'HI')
        self.assertNotIn('trustedRevision', item)

    def test_card_contribution_is_bound_to_definition_and_plain_text(self):
        base = node_catalog.definition(sample())
        self.assertNotIn('contributions', base)
        card = {'title': '说明', 'body': 'A < B\n安装说明'}
        with_card = {**sample(), 'contributions': {'card': card}}
        item, _ = import_package(export_package(with_card, []))
        self.assertEqual(item['contributions']['card'], card)
        self.assertNotEqual(node_catalog.digest(base), node_catalog.digest(item))
        self.assertEqual(node_catalog.permissions(item), [])
        with self.assertRaises(ValueError):
            export_package({**sample(), 'contributions': {'card': {**card, 'html': '<p>extra</p>'}}}, [])

    def test_page_contribution_reuses_package_hash_and_text_contract(self):
        page = {'title': '插件用法', 'body': '先填写要处理的文本。'}
        item, _ = import_package(export_package({**sample(), 'contributions': {'page': page}}, []))
        self.assertEqual(item['contributions'], {'page': page})
        self.assertEqual(node_catalog.permissions(item), [])
        with self.assertRaises(ValueError):
            export_package({**sample(), 'contributions': {'page': {**page, 'script': 'console.log(1)'}}}, [])

    def test_declared_text_route_is_hashed_and_rejects_side_effects_and_handlers(self):
        item = sample()
        card = {'title': '说明', 'body': '步骤'}
        card_only = node_catalog.definition({**item, 'contributions': {'card': card}})
        self.assertEqual(card_only['contributions'], {'card': card})
        route = {'name': 'format'}
        with_route = {**item, 'contributions': {'route': route}}
        round_trip, _ = import_package(export_package(with_route, []))
        self.assertEqual(round_trip['contributions'], {'route': route})
        self.assertNotEqual(node_catalog.digest(round_trip), node_catalog.digest(node_catalog.definition(item)))
        with self.assertRaises(ValueError):
            export_package({**item, 'contributions': {'route': {**route, 'handler': 'entry.py'}}}, [])
        with self.assertRaisesRegex(ValueError, '仅支持文本'):
            export_package({**with_route, 'execution': {'kind': 'host.cli'}}, [])

    def test_paths_symlinks_duplicates_and_expansion_are_rejected(self):
        link = zipfile.ZipInfo('worker/main.py')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for extra in [('../escape.py', b'bad'), ('C:/escape.py', b'bad'), ('node.json', b'{}'),
                      (link, b'../../target'), ('ui/style.css', b'x' * 65537)]:
            with self.subTest(name=str(extra[0])), self.assertRaises(ValueError):
                import_package(self.package([*self.files(), extra]))

    def test_hashes_identity_permissions_and_host_compatibility(self):
        for key, changed in [('apiVersion', 2), ('definitionHash', 'wrong'),
                             ('permissions', ['network']), ('id', 'wrong')]:
            files = self.files()
            manifest = json.loads(dict(files)['manifest.json'])
            manifest[key] = changed
            files = [(name, json.dumps(manifest).encode() if name == 'manifest.json' else data) for name, data in files]
            with self.subTest(key=key), self.assertRaises(ValueError):
                import_package(self.package(files))
        files = [(name, b'{}' if name == 'node.json' else data) for name, data in self.files()]
        with self.assertRaises(ValueError):
            import_package(self.package(files))

    def test_broken_archive_and_size_limits(self):
        for data in (b'not zip', b'x' * 262145):
            with self.assertRaises(ValueError):
                import_package(data)
