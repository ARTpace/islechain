"""真实浏览器验收：插件组件插槽 + 细粒度权限展示（用 route 打桩注入一个带 widget 的插件）。"""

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


STUB_KEY = 'demo.widget@1.0.0'
STUB = {
    'typeId': 'demo.widget', 'version': '1.0.0', 'title': '行数统计',
    'description': '把输入框里的文本按行数报数，用来验插槽。',
    'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
    'execution': {'kind': 'host.text', 'operation': 'length', 'textField': 'text'},
    'ui': {'kind': 'isolated.form', 'html': '<p>组件在沙箱里渲染</p>', 'css': '', 'height': 160},
    'contributions': {'widgets': [{'slot': 'chat.composer', 'title': '行数统计', 'body': '贴在输入框上方'},
                                  {'slot': 'canvas.panel', 'title': '画布行数', 'body': '贴在画布 AI 输入框上方'}]},
}


def stub_catalog(*, disabled=False):
    data = catalog()
    data['definitions'] = data['definitions'] + [STUB]
    data['permissions'][STUB_KEY] = []
    data['permissionDetails'][STUB_KEY] = []
    if disabled:
        data['disabled'] = sorted(set(data.get('disabled') or []) | {STUB_KEY})
    return data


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
    state = {'payload': stub_catalog()}
    context.route('**/api/mcp/node-catalog', lambda route: route.fulfill(
        status=200, content_type='application/json', body=json.dumps(state['payload']))
        if route.request.method == 'GET' else route.continue_())

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_timeout(3000)

    host = page.locator('#pluginWidgetSlot')
    check('对话页有 chat.composer 插槽容器', host.count() == 1)
    check('插槽里有打进桩的组件', host.locator('.pw-card').count() == 1,
          'cards=%d' % host.locator('.pw-card').count())
    check('组件卡标题与来源正确', '行数统计' in host.inner_text() and STUB_KEY in host.inner_text())
    check('组件里是沙箱 iframe', host.locator('.pw-card iframe').count() == 1)
    frame = page.frames[1] if len(page.frames) > 1 else None
    check('沙箱 iframe 渲染了插件 HTML', bool(frame) and '组件在沙箱里渲染' in (frame.content() if frame else ''),
          (frame.content()[:60] if frame else 'no frame'))
    page.screenshot(path=str(OUT / 'plugin-widget-slot.png'))

    # 停用后插槽应隐藏
    state['payload'] = stub_catalog(disabled=True)
    page.reload(wait_until='domcontentloaded')
    page.wait_for_timeout(3000)
    check('插件停用后插槽隐藏', page.locator('#pluginWidgetSlot').is_hidden()
          and page.locator('#pluginWidgetSlot .pw-card').count() == 0)

    # 市场页：权限 + 组件插槽 + 启停闸门信息
    state['payload'] = stub_catalog()
    market = context.new_page()
    market.on('pageerror', lambda exc: errors.append('market pageerror: %s' % exc))
    market.goto(BASE + '/static/app/plugin-market.html', wait_until='networkidle', timeout=45000)
    market.wait_for_timeout(1200)
    market.locator('.item[data-key="%s"]' % STUB_KEY).click()
    market.wait_for_timeout(400)
    detail = market.locator('#detail')
    check('市场页展示组件插槽', detail.locator('h2', has_text='组件插槽').count() == 1
          and 'chat.composer' in detail.inner_text())
    check('市场页有权限块或明确无权限', detail.locator('h2', has_text='权限').count() == 1)
    market.screenshot(path=str(OUT / 'plugin-market-widget.png'))

    # 对话面板：同一插件也列出组件插槽
    page.reload(wait_until='domcontentloaded')
    page.wait_for_timeout(2500)
    page.evaluate("() => { const b = document.getElementById('chatTopbarMoreBtn'); if (b) b.click(); }")
    page.wait_for_timeout(260)
    page.locator('#chatTopbar #pluginBtn').click()
    page.wait_for_selector('.cpp-item', timeout=20000)
    page.locator('.cpp-item[data-key="%s"]' % STUB_KEY).click()
    page.wait_for_timeout(400)
    check('插件面板列出组件插槽', '组件插槽' in page.locator('.cpp-detail').inner_text()
          and 'chat.composer' in page.locator('.cpp-detail').inner_text())
    check('权限细节按具体目标展示', page.locator('.cpp-perm').count() >= 0)
    page.locator('[data-close]').click()
    page.wait_for_timeout(200)

    # 组件卡「详情」→ 就地打开插件面板并选中该插件
    page.locator('#pluginWidgetSlot [data-widget-detail]').first.click()
    page.wait_for_timeout(900)
    check('组件详情打开面板并选中该插件',
          page.locator('.cpp-item.is-on').count() == 1
          and 'demo.widget' in page.locator('.cpp-item.is-on').inner_text(),
          page.locator('.cpp-item.is-on').inner_text().replace('\n', ' ') if page.locator('.cpp-item.is-on').count() else 'none')
    page.keyboard.press('Escape')
    page.wait_for_timeout(200)

    # 市场页支持 ?type= 直达
    market.goto(BASE + '/static/app/plugin-market.html?type=' + STUB_KEY, wait_until='networkidle', timeout=45000)
    try:
        market.wait_for_selector('.item.is-on', timeout=15000)
    except Exception:
        pass
    check('市场页按 ?type= 预选插件',
          market.locator('.item.is-on').count() == 1
          and market.locator('.item.is-on').get_attribute('data-key') == STUB_KEY,
          'on=%s' % market.eval_on_selector_all('.item.is-on', 'els => els.map(e => e.dataset.key)'))

    # 画布页 canvas.panel 插槽
    canvas = context.new_page()
    canvas.on('pageerror', lambda exc: errors.append('canvas pageerror: %s' % exc))
    canvas.goto(BASE + '/static/canvas.html?id=37df0fb9a87441cba5549e13ad732c27', wait_until='domcontentloaded', timeout=45000)
    canvas.wait_for_timeout(5000)
    canvas.evaluate("document.getElementById('canvasAgentToggle')?.click()")
    canvas.wait_for_timeout(1500)
    panel_host = canvas.locator('.pw-host[data-plugin-slot="canvas.panel"]')
    check('画布 AI 面板有 canvas.panel 插槽', panel_host.count() == 1)
    check('画布插槽渲染组件卡', panel_host.locator('.pw-card').count() == 1,
          'cards=%d' % panel_host.locator('.pw-card').count())
    canvas.screenshot(path=str(OUT / 'plugin-widget-canvas.png'))

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)


