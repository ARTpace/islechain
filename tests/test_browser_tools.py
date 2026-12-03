import asyncio
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入

try:  # 没装 playwright 的机器直接跳过
    import playwright.async_api  # noqa: F401
    HAS_PLAYWRIGHT = True
except Exception:  # pragma: no cover
    HAS_PLAYWRIGHT = False

from core import browser_tools

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>测试页</title></head><body>
<h1>islechain 浏览器测试</h1>
<p id="state">未点击</p>
<input id="name" placeholder="姓名">
<button id="go" onclick="document.getElementById('state').textContent='已点击'">点我</button>
<a href="/second">第二页</a>
</body></html>"""

SECOND = """<!doctype html><html><head><meta charset="utf-8"><title>第二页</title></head>
<body><h1>第二页</h1><p>请先登录后继续</p><input type="password"></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = SECOND if self.path.startswith('/second') else PAGE
        raw = body.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class BrowserToolTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.loop = asyncio.new_event_loop()
        self.env = patch.dict(os.environ, {'ISLECHAIN_BROWSER_HEADLESS': '1'})
        self.env.start()

    def tearDown(self):
        self.loop.run_until_complete(browser_tools.shutdown())
        self.loop.close()
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def run_tool(self, coro):
        return self.loop.run_until_complete(coro)

    def test_open_snapshot_click_type_screenshot(self):
        with patch('routers.ability_packs.access_level', return_value='full'), \
             patch.object(browser_tools, 'shots_root', lambda library_root=None: self.root / 'browser'), \
             patch.object(browser_tools, '_library_dir', lambda: self.root):
            opened = self.run_tool(browser_tools.call('browser_open', {'url': 'http://127.0.0.1:%d/' % self.port}))
            self.assertTrue(opened['url'].startswith('http://127.0.0.1'))
            self.assertFalse(opened['needs_user'])
            self.assertEqual(opened['title'], '测试页')

            snap = self.run_tool(browser_tools.call('browser_snapshot', {}))
            self.assertIn('islechain 浏览器测试', snap['text'])
            labels = [item.get('label') or '' for item in snap['elements']]
            self.assertIn('点我', labels)
            button = next(item for item in snap['elements'] if item.get('label') == '点我')

            self.run_tool(browser_tools.call('browser_click', {'selector': '@%d' % button['idx']}))
            after = self.run_tool(browser_tools.call('browser_snapshot', {}))
            self.assertIn('已点击', after['text'])

            typed = self.run_tool(browser_tools.call('browser_type', {'selector': '#name', 'text': '小猫咪'}))
            self.assertEqual(typed['title'], '测试页')
            snap2 = self.run_tool(browser_tools.call('browser_snapshot', {}))
            self.assertTrue(any(item.get('label') == '小猫咪' for item in snap2['elements']))

            shot = self.run_tool(browser_tools.call('browser_screenshot', {}))
            self.assertTrue((self.root / shot['path']).is_file())
            self.assertIn('browser=', shot['link'])
            self.assertGreater(shot['bytes'], 1000)

            second = self.run_tool(browser_tools.call('browser_open', {'url': 'http://127.0.0.1:%d/second' % self.port}))
            self.assertTrue(second['needs_user'])
            self.assertIn('登录', second['hint'])

    def test_rejects_bad_address_and_missing_page(self):
        with patch('routers.ability_packs.access_level', return_value='full'):
            with self.assertRaises(ValueError):
                self.run_tool(browser_tools.call('browser_open', {'url': 'file:///C:/windows/win.ini'}))
            with self.assertRaises(ValueError):
                self.run_tool(browser_tools.call('browser_snapshot', {}))

    def test_requires_full_access(self):
        with patch('routers.ability_packs.access_level', return_value='workspace'):
            with self.assertRaises(ValueError) as ctx:
                self.run_tool(browser_tools.call('browser_open', {'url': 'http://127.0.0.1:%d/' % self.port}))
            self.assertIn('完全访问', str(ctx.exception))

    def test_shot_path_guard(self):
        with patch.object(browser_tools, 'shots_root', lambda library_root=None: self.root / 'browser'):
            inside = browser_tools.resolve_shot('browser/abcd/shot-01.png')
            self.assertTrue(str(inside).endswith('shot-01.png'))
            with self.assertRaises(ValueError):
                browser_tools.resolve_shot('browser/../../etc/passwd')
            with self.assertRaises(ValueError):
                browser_tools.resolve_shot('browser/abcd/note.txt')


@unittest.skipUnless(HAS_PLAYWRIGHT, '未安装 playwright')
class BrowserToolSchemaTests(unittest.TestCase):
    def test_tools_hidden_without_full_access(self):
        from core.persona_runtime import fixed_tool_specs

        with patch('routers.ability_packs.access_level', return_value='workspace'):
            names = {item['function']['name'] for item in fixed_tool_specs()}
        self.assertFalse({name for name in names if name.startswith('browser_')})

        with patch('routers.ability_packs.access_level', return_value='full'):
            names = {item['function']['name'] for item in fixed_tool_specs()}
        self.assertEqual({name for name in names if name.startswith('browser_')},
                         {'browser_open', 'browser_snapshot', 'browser_click', 'browser_type',
                          'browser_screenshot'})


if __name__ == '__main__':
    unittest.main()
