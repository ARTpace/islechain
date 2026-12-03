"""真实浏览器前端验收：建一块画布 → 进画布页 → 检查这一轮新增的 UI 与 JS 报错。"""

import json
import os
import pathlib
import sys
import urllib.request

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

def api(path, method='GET', payload=None):
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    request = urllib.request.Request(BASE + path + ('&' if '?' in path else '?') + 'token=' + TOKEN,
                                     data=data, method=method,
                                     headers={'Content-Type': 'application/json',
                                              'Origin': BASE, 'Referer': BASE + '/static/canvas.html'})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode('utf-8'))


def make_canvas():
    """每次跑都临时建一块画布，跑完删掉，避免脚本依赖历史数据。"""
    return api('/api/canvases', 'POST', {'title': 'UI 验收', 'project': 'default'})['canvas']['id']


problems = []
errors = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1500, 'height': 950}, locale='zh-CN')
    context.add_init_script("localStorage.setItem('xy_auth_token', %s);" % json.dumps(TOKEN))
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    page.on('console', lambda msg: errors.append('console.%s: %s' % (msg.type, msg.text)) if msg.type == 'error' else None)
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    page.on('response', lambda r: errors.append('404: %s' % r.url) if r.status == 404 else None)

    canvas_id = os.environ.get('ISLECHAIN_UI_CANVAS') or make_canvas()
    page.goto(BASE + '/static/canvas.html?id=' + canvas_id, wait_until='networkidle', timeout=30000)
    page.wait_for_timeout(2500)

    if 'canvas.html' not in page.url:
        print('被重定向到：', page.url)
        print('页面文本：', page.evaluate('document.body.innerText')[:200].replace('\n', ' | '))

    print('进入页面：', page.url)
    check('进到画布页', 'canvas.html' in page.url, page.url)

    bell = page.locator('button[aria-label="通知"]')
    check('铃铛按钮存在', bell.count() == 1, 'count=%d' % bell.count())
    sched = page.locator('button[aria-label="计划任务"]')
    check('计划任务按钮存在', sched.count() == 1, 'count=%d' % sched.count())

    if bell.count():
        bell.first.click()
        page.wait_for_timeout(900)
        drawer = page.locator('aside[aria-label="通知"], .notify-drawer')
        check('通知抽屉能打开', drawer.count() > 0 and drawer.first.is_visible())
        page.screenshot(path=str(OUT / 'notify-drawer.png'))
        if page.locator('.notify-close').count():
            page.locator('.notify-close').first.click()
            page.wait_for_timeout(300)

    if sched.count():
        sched.first.click()
        page.wait_for_timeout(900)
        panel = page.locator('aside[aria-label="计划任务"], .sched-drawer')
        check('计划抽屉能打开', panel.count() > 0 and panel.first.is_visible())
        page.screenshot(path=str(OUT / 'schedule-drawer.png'))
        if page.locator('.sched-close').count():
            page.locator('.sched-close').first.click()
            page.wait_for_timeout(300)

    toggle = page.locator('#canvasAgentToggle')
    check('画布 AI 开关存在', toggle.count() == 1)
    if toggle.count():
        toggle.first.click()
        page.wait_for_timeout(1500)
        sidebar = page.locator('.canvas-agent-sidebar')
        check('画布 AI 面板能打开', sidebar.count() > 0 and sidebar.first.is_visible())
        ring = page.locator('[data-agent="context-btn"]')
        check('上下文环存在', ring.count() == 1)
        if ring.count():
            ring.first.click()
            page.wait_for_timeout(500)
            menu = page.locator('[data-agent="context-menu"]')
            check('上下文菜单能展开', menu.count() == 1 and menu.first.is_visible())
        bar = page.locator('[data-agent="takeover"]')
        check('接管横条已挂载且默认隐藏', bar.count() == 1 and not bar.first.is_visible())
        card_area = page.locator('.canvas-agent-messages')
        check('消息区有浏览器浮卡挂点', card_area.count() == 1)
        page.screenshot(path=str(OUT / 'agent-panel.png'))

    real_errors = [item for item in errors
                   if 'node-catalog' not in item and 'favicon' not in item and 'vendor/fonts' not in item
                   and 'Failed to load resource' not in item]
    check('页面没有新增 JS 报错', not real_errors, '; '.join(real_errors[:4]))

    browser.close()
    if not os.environ.get('ISLECHAIN_UI_CANVAS'):
        try:
            api('/api/canvases/' + canvas_id, 'DELETE')
        except Exception as error:
            print('临时画布没删掉：', error)

print('\n截图目录：', OUT)
print('问题数：', len(problems))
sys.exit(1 if problems else 0)

