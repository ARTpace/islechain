"""画布素材 URL 映射回归：映射表只建一次，URL 仍要和旧逻辑一致。"""
import importlib
import os
import tempfile
import unittest
from pathlib import Path

C = importlib.import_module('routers.canvases')


class CanvasMediaUrlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'a').mkdir()
        self.file = self.root / 'a' / '画 图 1.png'
        self.file.write_bytes(b'x')

    def tearDown(self):
        self.tmp.cleanup()

    def test_prefix_list_is_reused_for_every_file(self):
        prefixes = [(self.root / 'a', '/output/owner/画 布/')]
        item = C._media_entry(str(self.file), prefixes)
        self.assertIsNotNone(item)
        self.assertTrue(item['url'].startswith('/output/owner/'), item['url'])
        self.assertIn('%E7%94%BB', item['url'])
        self.assertTrue(item['url'].endswith('%E5%9B%BE%201.png'), item['url'])

    def test_first_matching_prefix_wins_and_others_are_ignored(self):
        prefixes = [(self.root / 'b', '/output/owner/b/'), (self.root / 'a', '/output/owner/a/')]
        item = C._media_entry(str(self.file), prefixes)
        self.assertTrue(item['url'].startswith('/output/owner/a/'), item['url'])

    def test_unknown_extension_is_skipped(self):
        other = self.root / 'a' / 'note.txt'
        other.write_text('x', encoding='utf-8')
        self.assertIsNone(C._media_entry(str(other), [(self.root, '/output/x/')]))

    def test_url_prefix_cache_hits_and_expires(self):
        import time as _time
        sentinel = [((self.root, ), '/output/sentinel/')]
        C._URL_PREFIX_CACHE.update(at=_time.monotonic(), prefixes=sentinel)
        self.assertIs(C._canvas_url_prefixes(ttl=60.0), sentinel, 'TTL 内必须直接复用，不再扫盘')
        C._URL_PREFIX_CACHE.update(at=0.0, prefixes=sentinel)
        rebuilt = C._canvas_url_prefixes(ttl=60.0)
        self.assertIsNot(rebuilt, sentinel, '过了 TTL 必须重新扫描，不能吃到旧映射')


if __name__ == '__main__':
    unittest.main()
