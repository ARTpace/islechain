"""真实浏览器验收：对话页插件面板（打开 / 列表 / 搜索 / 详情 / 沙箱预览 / 启停 / Esc）。"""

import json
import pathlib
import urllib.request

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


def catalog():
    request = urllib.request.Request(BASE + '/api/mcp/node-catalog?token=' + TOKEN,
                                     headers={'Origin': BASE, 'Referer': BASE + '/'})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode('utf-8'))


def set_enabled(defn, enabled):
    payload = json.dumps({'action': 'enabled', 'typeId': defn['typeId'], 'version': defn['version'],
                          'enabled': enabled, 'revision': catalog()['revision']}).encode('utf-8')
    request = urllib.request.Request(BASE + '/api/mcp/node-catalog?token=' + TOKEN, data=payload, method='POST',
                                     headers={'Content-Type': 'application/json', 'X-Art-MCP': '1',
                                              'Origin': BASE, 'Referer': BASE + '/'})
    urllib.request.urlopen(request, timeout=15).read()


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('console', lambda m: errors.append('console.%s: %s' % (m.type, m.text))
            if m.type == 'error' and 'Failed to load resource' not in m.text else None)
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_timeout(2500)

    button = page.locator('#chatTopbar #pluginBtn')
    check('对话顶栏有插件入口', button.count() == 1)
    page.evaluate("() => { const b = document.getElementById('chatTopbarMoreBtn'); if (b) b.click(); }")
    page.wait_for_timeout(260)
    button.click()
    page.wait_for_timeout(600)
    page.locator('.cpp-item').first.wait_for(timeout=15000)

    panel = page.locator('.cpp-overlay')
    check('点开是就地面板而不是新页', panel.is_visible() and '/static/app/plugin-market.html' not in page.url, page.url)

    defs = catalog()['definitions']
    check('列表条数等于目录定义数', page.locator('.cpp-item').count() == len(defs),
          'items=%d defs=%d' % (page.locator('.cpp-item').count(), len(defs)))
    scope = page.locator('[data-scope]').inner_text()
    check('头部有统计', str(len(defs)) in scope and '启用' in scope, scope)

    page.locator('[data-search]').fill('unity')
    page.wait_for_timeout(300)
    narrowed = page.locator('.cpp-item').count()
    check('搜索过滤生效', 0 < narrowed < len(defs), 'narrowed=%d' % narrowed)
    page.locator('[data-search]').fill('')
    page.wait_for_timeout(300)

    page.locator('.cpp-item').first.click()
    page.wait_for_timeout(400)
    check('详情有参数表', page.locator('.cpp-table tbody tr').count() > 0)
    check('详情有沙箱预览区', page.locator('.cpp-detail h3', has_text='界面预览（沙箱）').count() == 1)
    check('无 ui.html 时给只读自动表单', page.locator('.cpp-detail .cpp-form').count() == 1)
    check('详情标题与开关都在', page.locator('.cpp-title h2').count() == 1
          and page.locator('.cpp-switch input[data-toggle]').count() == 1)
    page.screenshot(path=str(OUT / 'chat-plugin-panel.png'))

    # 面板开着时 Ctrl+F 不应被页面查找条抢走
    page.keyboard.press('Control+f')
    page.wait_for_timeout(300)
    check('面板打开时页面查找条让位', page.locator('.ca-find:not([hidden])').count() == 0)

    target = defs[0]
    try:
        page.locator('.cpp-switch').click()
        page.wait_for_timeout(1200)
        off = target['typeId'] + '@' + target['version'] in (catalog().get('disabled') or [])
        check('面板里停用写回目录', off, 'disabled=%s' % catalog().get('disabled'))
        page.locator('.cpp-switch').click()
        page.wait_for_timeout(1200)
        back = target['typeId'] + '@' + target['version'] not in (catalog().get('disabled') or [])
        check('再点恢复启用', back)
    finally:
        if target['typeId'] + '@' + target['version'] in (catalog().get('disabled') or []):
            set_enabled(target, True)
            print('（已把 %s 恢复启用）' % target['typeId'])

    page.keyboard.press('Escape')
    page.wait_for_timeout(300)
    check('Esc 关闭面板', page.locator('.cpp-overlay').is_hidden())
    page.locator('#chatThread').click(position={'x': 60, 'y': 80})
    page.keyboard.press('Control+f')
    page.wait_for_timeout(300)
    check('关掉后页面查找条回来', page.locator('.ca-find:not([hidden])').count() == 1)
    page.keyboard.press('Escape')
    page.wait_for_timeout(200)

    check('没有前端报错', not errors, '; '.join(errors[:3]))

    # 权限闸门：敏感插件首次启用要显式确认
    snapshot = catalog()
    sensitive = [(item, snapshot['permissions'][item['typeId'] + '@' + item['version']])
                 for item in defs if snapshot['permissions'].get(item['typeId'] + '@' + item['version'])]
    fresh = next((item for item in sensitive
                  if item[0]['typeId'] + '@' + item[0]['version'] not in (snapshot.get('confirmed') or [])), None)
    check('目录里有需要确认的敏感插件', bool(sensitive),
          'permissions=%d' % len(snapshot.get('permissions') or {}))

    target = fresh or (sensitive[0] if sensitive else None)
    if target:
        key = target[0]['typeId'] + '@' + target[0]['version']
        if key not in (catalog().get('disabled') or []):
            set_enabled(target[0], False)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_timeout(2500)
        page.evaluate("() => { const b = document.getElementById('chatTopbarMoreBtn'); if (b) b.click(); }")
        page.wait_for_timeout(260)
        page.locator('#chatTopbar #pluginBtn').click()
        page.wait_for_selector('.cpp-item', timeout=20000)
        page.locator('.cpp-item[data-key="%s"]' % key).click()
        page.wait_for_timeout(400)
        page.locator('.cpp-switch').click()
        page.wait_for_timeout(1300)
        confirm_bar = page.locator('.cpp-confirm')
        if fresh:
            check('首次启用给出确认条且没生效',
                  confirm_bar.is_visible() and key in (catalog().get('disabled') or []),
                  'disabled=%s' % catalog().get('disabled'))
            page.screenshot(path=str(OUT / 'chat-plugin-confirm.png'))
            confirm_bar.locator('[data-confirm]').click()
            page.wait_for_timeout(1500)
            check('点确认后真的启用并记住', key not in (catalog().get('disabled') or [])
                  and key in (catalog().get('confirmed') or []), 'confirmed=%s' % catalog().get('confirmed'))
        else:
            check('已确认过的插件不再追问，直接启用', confirm_bar.count() == 0
                  and key not in (catalog().get('disabled') or []), key)

    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)

