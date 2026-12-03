"""真实浏览器验收：插件组件回写动作（填输入框 / 复制 / 抛事件 / 详情展示）。"""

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
    'description': '把输入框里的文本按行数报数，用来验组件的回写动作。',
    'fields': [{'id': 'text', 'label': '文本', 'component': 'textarea', 'default': ''}],
    'execution': {'kind': 'host.text', 'operation': 'length', 'textField': 'text'},
    'contributions': {'widgets': [{
        'slot': 'chat.composer', 'title': '行数统计', 'body': '贴在输入框上方',
        'actions': [
            {'key': 'fill', 'label': '填提示词', 'kind': 'prompt', 'text': '帮我统计这段文本的行数'},
            {'key': 'copy', 'label': '复制格式', 'kind': 'copy', 'text': '/files "docs"'},
            {'key': 'pick', 'label': '选中我', 'kind': 'event'},
        ],
    }, {
        'slot': 'canvas.panel', 'title': '画布行数', 'body': '贴在画布 AI 面板',
        'actions': [{'key': 'fill', 'label': '填提示词', 'kind': 'prompt', 'text': '统计行数'}],
    }]},
}


def stub_catalog():
    data = catalog()
    data['definitions'] = data['definitions'] + [STUB]
    data['permissions'][STUB_KEY] = []
    data['permissionDetails'][STUB_KEY] = []
    return data


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=BASE)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    payload = stub_catalog()
    context.route('**/api/mcp/node-catalog', lambda route: route.fulfill(
        status=200, content_type='application/json', body=json.dumps(payload))
        if route.request.method == 'GET' else route.continue_())

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(3000)

    card = page.locator('#pluginWidgetSlot .pw-card')
    check('组件卡渲染', card.count() == 1)
    actions = card.locator('.pw-action')
    check('三个动作按钮都在', actions.count() == 3, 'count=%d' % actions.count())
    check('按钮文案与声明一致', [text.strip() for text in actions.all_inner_texts()] == ['填提示词', '复制格式', '选中我'],
          str(actions.all_inner_texts()))
    page.screenshot(path=str(OUT / 'widget-actions.png'))

    # 填提示词：追加进 #prompt
    page.evaluate("document.getElementById('prompt').textContent='先保留这行'")
    actions.nth(0).click()
    page.wait_for_timeout(500)
    value = page.evaluate("document.getElementById('prompt').innerText")
    check('填提示词把文本追加到输入框', '先保留这行' in value and '帮我统计这段文本的行数' in value, repr(value))
    check('填入后按钮给反馈', actions.nth(0).inner_text().strip() == '已填入', actions.nth(0).inner_text())

    # 复制：剪贴板里是声明的文本
    actions.nth(1).click()
    page.wait_for_timeout(400)
    try:
        clip = page.evaluate('navigator.clipboard.readText()')
    except Exception as exc:
        clip = 'ERR %s' % exc
    check('复制动作写入剪贴板', clip == '/files "docs"', repr(clip))

    # 抛事件：宿主页面能收到 art-widget-action
    page.evaluate("window.__widgetAction=null;window.addEventListener('art-widget-action',e=>{window.__widgetAction=e.detail})")
    actions.nth(2).click()
    page.wait_for_timeout(400)
    detail = page.evaluate('window.__widgetAction')
    check('事件动作带上插件与动作标识',
          bool(detail) and detail.get('key') == STUB_KEY and detail.get('action') == 'pick', str(detail))

    # 详情面板说明动作
    page.locator('#pluginWidgetSlot [data-widget-detail]').first.click()
    page.wait_for_selector('.cpp-item', timeout=20000)
    page.wait_for_timeout(600)
    panel_text = page.locator('.cpp-detail').inner_text()
    check('插件详情里列出动作', '动作：' in panel_text and '填提示词（prompt）' in panel_text, panel_text[:160].replace('\n', ' '))
    page.keyboard.press('Escape')
    page.wait_for_timeout(200)

    # 画布页：没有 #prompt 时填入类动作禁用
    canvas = context.new_page()
    canvas.on('pageerror', lambda exc: errors.append('canvas pageerror: %s' % exc))
    canvas.goto(BASE + '/static/canvas.html?id=37df0fb9a87441cba5549e13ad732c27', wait_until='domcontentloaded', timeout=45000)
    canvas.wait_for_timeout(5000)
    canvas.evaluate("document.getElementById('canvasAgentToggle')?.click()")
    canvas.wait_for_timeout(1500)
    canvas_actions = canvas.locator('.pw-host[data-plugin-slot="canvas.panel"] .pw-action')
    check('画布页没有输入框时填入动作禁用',
          canvas_actions.count() >= 1 and not canvas_actions.first.is_enabled(),
          'count=%d' % canvas_actions.count())

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
