"""验收会话内的浏览器 UI：往 localStorage 塞一条带截图的助手消息，看浮卡之外的部分能不能正常渲染。"""

import json
import pathlib
import sys

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
CANVAS = '2a389a93bd6d4f0aa8e2133389260dee'
SHOT = 'browser/8142391e/shot-01.png'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

seed = {
    'messages': [
        {'id': 'u1', 'role': 'user', 'text': '打开本地页面截个图', 'status': 'completed', 'trace': [], 'references': []},
        {'id': 'a1', 'role': 'assistant', 'text': '这是页面截图。', 'status': 'completed',
         'modelLabel': 'UI 验收', 'trace': [{'name': 'browser_screenshot', 'status': 'completed'}],
         'references': [],
         'shots': [{'id': 'shot-0-a1', 'path': SHOT, 'page': 'http://127.0.0.1:2731/', 'host': '127.0.0.1', 'time': '22:10'}]},
    ],
    'draft': '', 'model': '', 'personaId': '', 'skillName': '', 'skillReference': '', 'serverIds': [],
    'summary': None,
}

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1500, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    context.add_init_script(
        "localStorage.setItem('xy_auth_token', %s);"
        "localStorage.setItem('art-canvas-agent-chat-v1:%s', %s);"
        % (json.dumps(TOKEN), CANVAS, json.dumps(json.dumps(seed, ensure_ascii=False), ensure_ascii=False)))
    page = context.new_page()
    page.goto(BASE + '/static/canvas.html?id=' + CANVAS, wait_until='networkidle', timeout=30000)
    page.wait_for_timeout(2000)
    page.locator('#canvasAgentToggle').click()
    page.wait_for_timeout(2500)

    figure = page.locator('figure.ca-shot')
    check('截图块渲染出来', figure.count() == 1, 'count=%d' % figure.count())
    img = page.locator('figure.ca-shot img')
    loaded = bool(img.count()) and page.evaluate(
        "() => { const i = document.querySelector('figure.ca-shot img');"
        " return !!i && i.complete && i.naturalWidth > 0; }")
    check('截图能通过鉴权取到（有宽度）', loaded)
    caption = page.locator('figure.ca-shot figcaption')
    check('截图脚注有时间与域名', caption.count() == 1 and '127.0.0.1' in (caption.first.inner_text() or ''),
          caption.first.inner_text() if caption.count() else '')
    page.screenshot(path=str(OUT / 'chat-shot.png'))
    browser.close()

print('问题数：', len(problems))
sys.exit(1 if problems else 0)
