import asyncio
import json
import os
import pathlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, r'H:\AI-Tools\islechain')
os.environ['ISLECHAIN_BROWSER_HEADLESS'] = '1'

import main  # noqa: E402
from unittest.mock import patch  # noqa: E402

patch('routers.ability_packs.access_level', return_value='full').start()
from core import agent_runtime  # noqa: E402

HTML = """<!doctype html><html><head><meta charset="utf-8"><title>冒烟页</title></head><body>
<h1>真实分发链路</h1><p id="s">初始</p>
<button id="b" onclick="document.getElementById('s').textContent='点过了'">按钮</button>
</body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        raw = HTML.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


server = ThreadingHTTPServer(('127.0.0.1', 0), H)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()


class FakeState(dict):
    pass


async def run():
    state = FakeState({'persona_id': 'smoke'})
    url = 'http://127.0.0.1:%d/' % port
    opened = json.loads(await agent_runtime._persona_tool_result('browser_open', {'url': url}, state, {}))
    print('open ->', {k: opened.get(k) for k in ('url', 'title', 'needs_user')})

    snap = json.loads(await agent_runtime._persona_tool_result('browser_snapshot', {}, state, {}))
    print('snapshot ->', '真实分发链路' in snap['text'], 'elements=', len(snap['elements']))
    button = next(item for item in snap['elements'] if item.get('label') == '按钮')

    await agent_runtime._persona_tool_result('browser_click', {'selector': '@%d' % button['idx']}, state, {})
    after = json.loads(await agent_runtime._persona_tool_result('browser_snapshot', {}, state, {}))
    print('click 生效 ->', '点过了' in after['text'])

    shot = json.loads(await agent_runtime._persona_tool_result('browser_screenshot', {}, state, {}))
    path = pathlib.Path(main.ability_library_dir()) / shot['path']
    print('screenshot ->', path.is_file(), shot['bytes'], 'bytes', shot['path'])

    from core import browser_tools
    await browser_tools.shutdown()


asyncio.run(run())
server.shutdown()
print('smoke done')
