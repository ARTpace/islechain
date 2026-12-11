"""浏览器验收：API 设置首页的「生图模型顺序」配置区。

流程：进设置首页 → 看到模型顺序列表 → 点第一行 ↓ → 顺序落盘 → 刷新页面顺序保持 → 复原。
"""
import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/setting/api-settings.html?v=model-order-v1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


def api_state(page):
    resp = page.request.get(BASE + '/api/image-models')
    return resp.json()


def api_set_order(page, order):
    return page.request.put(
        BASE + '/api/image-models/prefs',
        data=json.dumps({'order': order}),
        headers={'Content-Type': 'application/json'},
    )


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))

    # 干净起点：清空自定义排序
    api_set_order(page, [])
    catalog = api_state(page)
    ids = [m['id'] for m in catalog['models']]
    check('目录里有多个生图模型', len(ids) >= 3, ids)
    first_id, second_id = ids[0], ids[1]

    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('.provider-card', timeout=25000)
    page.wait_for_selector('.model-order-row', timeout=15000)
    page.wait_for_timeout(600)

    rows = page.evaluate("() => Array.from(document.querySelectorAll('.model-order-row')).map(r => ({"
                         "name: (r.querySelector('.model-order-name')||{}).textContent,"
                         "meta: (r.querySelector('.model-order-meta')||{}).textContent || '',"
                         "up: !!r.querySelector('[data-move=\"-1\"]:not([disabled])'),"
                         "down: !!r.querySelector('[data-move=\"1\"]:not([disabled])')}))")
    check('设置首页出现模型顺序列表', len(rows) == len(ids), (len(rows), len(ids)))
    check('第一行没有上移按钮', rows and rows[0]['up'] is False)
    check('最后一行没有下移按钮', rows and rows[-1]['down'] is False)
    check('多渠道模型显示渠道数', any('渠道' in r['meta'] for r in rows),
          [r['meta'] for r in rows if r['meta']][:3])

    shot = OUT / 'api-model-order.png'
    page.screenshot(path=str(shot), full_page=False)

    page.locator('.model-order-row').first.locator('[data-move="1"]').click()
    page.wait_for_timeout(1200)
    order = api_state(page)['order']
    check('点 ↓ 后顺序写进后端', order[:2] == [second_id, first_id], order)

    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('.model-order-row', timeout=20000)
    page.wait_for_timeout(800)
    names_after = page.evaluate("() => Array.from(document.querySelectorAll('.model-order-name')).map(n => n.textContent)")
    labels = {m['id']: m['label'] for m in api_state(page)['models']}
    check('刷新后顺序保持', names_after[:2] == [labels[second_id], labels[first_id]], names_after[:2])

    # 复原
    api_set_order(page, [])
    check('复原成功', api_state(page)['order'] == [])
    check('没有 JS 报错', not errors, errors[:2])
    print('shot:', shot)
    browser.close()

print('\n问题:', problems if problems else '无')
raise SystemExit(1 if problems else 0)
