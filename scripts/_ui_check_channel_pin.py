"""浏览器验收：生图模型的渠道顺序面板（点「n/m 渠道」徽章打开）。

检查：面板列出各渠道与状态、★ 置顶生效、↑↓ 调顺序落盘、首选渠道跟着变。
测试前后都会把置顶和顺序清空，不留副作用。
"""

import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/app/generation-workspace.html'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)
JSON_HDRS = {'Content-Type': 'application/json'}

problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


def reset_prefs(request):
    return request.put(
        BASE + '/api/image-models/prefs',
        data=json.dumps({'pins': {}, 'routes': {}}),
        headers=JSON_HDRS,
    )


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))

    reset_prefs(page.request)
    page.goto(URL, wait_until='domcontentloaded', timeout=60000)
    page.wait_for_timeout(6000)

    start = page.evaluate("async () => await fetch('/api/image-models').then(r => r.json())")
    check('起始状态没有置顶', not (start.get('pins') or {}).get('gpt-image-2'), start.get('pins'))

    page.evaluate("() => toggleUnifiedModelMenu()")
    page.wait_for_timeout(1200)

    badge = page.locator('#unifiedModelMenu .mp-badge', has_text='渠道').first
    check('多渠道模型带可点徽章', badge.count() > 0)
    badge.click()
    page.wait_for_timeout(1200)

    check('渠道面板打开', page.locator('[data-panel-backdrop]').count() > 0)
    rows = page.evaluate("() => Array.from(document.querySelectorAll('[data-panel-backdrop] [data-pin]')).map(el => el.dataset.pid)")
    check('面板列出两条渠道', set(rows) >= {'webapi', 'gpt-cli'}, rows)
    statuses = page.evaluate("() => document.querySelector('[data-panel-backdrop]').textContent")
    check('显示可用/冷却状态', '可用' in statuses or '冷却' in statuses)
    model_key = page.evaluate("() => document.querySelector('[data-panel-backdrop]').dataset.modelKey")
    check('面板对应当前模型', model_key == 'gpt-image-2', model_key)

    page.locator('[data-panel-backdrop] [data-pin][data-pid="webapi"]').click()
    page.wait_for_timeout(2000)
    payload = page.evaluate("async () => await fetch('/api/image-models').then(r => r.json())")
    group = next((m for m in payload.get('models', []) if m.get('id') == model_key), {})
    check('★ 置顶已落盘', (payload.get('pins') or {}).get(model_key) == 'webapi', payload.get('pins'))
    check('首选渠道切到置顶那条', (group.get('preferred') or {}).get('providerId') == 'webapi', group.get('preferred'))
    check('面板按新顺序重排', (group.get('routes') or [{}])[0].get('providerId') == 'webapi')

    page.locator('[data-panel-backdrop] [data-move="down"][data-pid="webapi"]').click()
    page.wait_for_timeout(2000)
    payload2 = page.evaluate("async () => await fetch('/api/image-models').then(r => r.json())")
    routes = (payload2.get('routes') or {}).get(model_key) or []
    check('↓ 调顺序已落盘', routes[:1] == ['gpt-cli'], routes)
    group2 = next((m for m in payload2.get('models', []) if m.get('id') == model_key), {})
    check('置顶仍然排在调序之前', (group2.get('preferred') or {}).get('providerId') == 'webapi')

    page.screenshot(path=str(OUT / 'model-channel-panel.png'))
    check('没有 JS 报错', not errors, errors[:2])

    reset_prefs(page.request)
    browser.close()

print('shot:', OUT / 'model-channel-panel.png')
print('\n问题:', problems if problems else '无')
raise SystemExit(1 if problems else 0)
