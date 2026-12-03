"""输入框 @ 提及用的目录列表接口：只读、目录在前、越界被拒。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from routers import ability_packs


class WorkspaceListEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'docs').mkdir()
        (self.root / 'docs' / 'brief.md').write_text('交付要附截图', encoding='utf-8')
        (self.root / 'a.txt').write_text('x', encoding='utf-8')
        (self.root / 'node_modules').mkdir()
        self.client = TestClient(main.app)
        self.headers = {'Authorization': 'Bearer test-token', 'Origin': 'http://testserver'}
        self.patches = [
            patch.object(ability_packs, '_username', lambda request: 'tester'),
            patch('core.workspace_files.workspace_root', lambda root=None: self.root.resolve()),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def test_lists_dirs_before_files_and_skips_dependency_dirs(self):
        response = self.client.get('/api/packs/workspace/list?path=.', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual([item['name'] for item in data['dirs']], ['docs'])
        self.assertEqual([item['name'] for item in data['files']], ['a.txt'])

    def test_can_enter_subdirectory(self):
        response = self.client.get('/api/packs/workspace/list?path=docs', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['path'], 'docs')
        self.assertEqual([item['name'] for item in data['files']], ['brief.md'])

    def test_escape_is_rejected(self):
        response = self.client.get('/api/packs/workspace/list?path=../', headers=self.headers)
        self.assertEqual(response.status_code, 422)

    def test_files_carry_mtime_for_the_file_desk_watcher(self):
        response = self.client.get('/api/packs/workspace/list?path=docs', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        files = response.json()['files']
        self.assertTrue(files)
        self.assertIsInstance(files[0]['mtime'], int)
        self.assertGreater(files[0]['mtime'], 0)
        dirs = self.client.get('/api/packs/workspace/list?path=.', headers=self.headers).json()['dirs']
        self.assertTrue(dirs)
        self.assertNotIn('mtime', dirs[0])


class WorkspaceTextEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'notes.md').write_text('第一行\n第二行\n第三行', encoding='utf-8')
        (self.root / 'blob.bin').write_bytes(b'\x00\x01\x02')
        self.client = TestClient(main.app)
        self.headers = {'Authorization': 'Bearer test-token', 'Origin': 'http://testserver'}
        self.patches = [
            patch.object(ability_packs, '_username', lambda request: 'tester'),
            patch('core.workspace_files.workspace_root', lambda root=None: self.root.resolve()),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def test_reads_numbered_lines(self):
        response = self.client.get('/api/packs/workspace/text?path=notes.md', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['total_lines'], 3)
        self.assertIn('     1\t第一行', data['text'])

    def test_paging_reads_next_chunk(self):
        response = self.client.get('/api/packs/workspace/text?path=notes.md&offset=1&limit=1',
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['offset'], 1)
        self.assertEqual(data['returned'], 1)
        self.assertIn('第二行', data['text'])
        self.assertNotIn('第一行', data['text'])

    def test_binary_and_escape_are_rejected(self):
        binary = self.client.get('/api/packs/workspace/text?path=blob.bin', headers=self.headers)
        escape = self.client.get('/api/packs/workspace/text?path=../../etc/passwd', headers=self.headers)
        self.assertEqual(binary.status_code, 422)
        self.assertEqual(escape.status_code, 422)


if __name__ == '__main__':
    unittest.main()
