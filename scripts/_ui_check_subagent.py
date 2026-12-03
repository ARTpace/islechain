"""真实浏览器验收：子代理会话预览抽屉（对话生图页接入）。"""

import json
import pathlib

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

STEP_PAYLOAD = {
    'run_id': 'r-demo',
    'run_status': 'running',
    'party_name': '验收小队',
    'task': '画一张冰川遗迹的冷色原画，别用暖光。',
    'summary': '',
    'step': {
        'id': 's1', 'title': '出图', 'owner': 'draw', 'ownerName': '出图员',
        'kind': 'image', 'status': 'running',
        'brief': '按色板出图：冰川蓝为主，少量暖色只做点缀，构图留出天空。',
        'result': '已经把冰川主体铺完，正在补前景碎石和反光，稍后给三张候选。',
        'error': '', 'model': 'agnes-image-2.5-flash',
        'artifacts': [{'name': 'ice-01.png', 'url': '/files/ice-01.png'}],
        'approval': {'state': 'open', 'tool': 'gen_image'},
    },
}

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1500, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('console', lambda msg: errors.append('console.%s: %s' % (msg.type, msg.text))
            if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    page.on('response', lambda r: errors.append('404: %s' % r.url)
            if r.status == 404 and '/static/vendor/fonts/' not in r.url
            and '/api/prompt-module/' not in r.url else None)

    page.route('**/api/party/run/*/step/*',
               lambda route: route.fulfill(status=200, content_type='application/json',
                                           body=json.dumps(STEP_PAYLOAD, ensure_ascii=False)))

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='networkidle', timeout=45000)
    page.wait_for_timeout(2000)
    page.wait_for_selector('#chatThread', timeout=15000)

    check('预览模块已加载', page.evaluate("typeof window.ChatSubagentPreview === 'object'"))
    check('初始不显示', page.locator('.csp-overlay').count() == 0 or page.locator('.csp-overlay').is_hidden())

    opened = page.evaluate("window.ChatSubagentPreview.open({runId: 'r-demo', stepId: 's1'})")
    page.wait_for_timeout(700)
    overlay = page.locator('.csp-overlay')
    check('open 返回 true 且抽屉可见', opened is True and overlay.is_visible())
    check('标题是成员名与状态', '出图员' in page.locator('.csp-name').inner_text()
          and '执行中' in page.locator('.csp-badge').inner_text(),
          page.locator('.csp-name').inner_text() + ' / ' + page.locator('.csp-badge').inner_text())
    body_text = page.locator('.csp-body').inner_text()
    check('渲染分工简报', '冰川蓝为主' in body_text)
    check('渲染产出全文', '正在补前景碎石' in body_text)
    check('渲染产物链接', page.locator('.csp-artifacts a').count() == 1)
    check('没有多余的错误块', page.locator('.csp-block[data-tone="danger"]').count() == 0)
    check('底栏提示跟随刷新', '刷新' in page.locator('.csp-foot').inner_text(),
          page.locator('.csp-foot').inner_text())
    page.screenshot(path=str(OUT / 'subagent-preview.png'))

    # 抽屉内的查找：Esc 只关查找条，不该把抽屉一起关掉
    page.locator('.csp-body').click()
    page.keyboard.press('Control+f')
    page.wait_for_timeout(500)
    check('抽屉里也能开查找条', page.locator('.csp-body .ca-find').count() == 1
          and page.locator('.csp-body .ca-find').is_visible())
    page.locator('.csp-body .ca-find-input').fill('冰川')
    page.wait_for_timeout(400)
    marks = page.locator('.csp-body mark.ca-hit').count()
    check('命中落在预览正文里', marks >= 2, 'marks=%d' % marks)
    page.locator('.csp-body .ca-find-input').press('Escape')
    page.wait_for_timeout(300)
    check('Esc 只关查找条', (not page.locator('.csp-body .ca-find').is_visible()) and overlay.is_visible())

    page.keyboard.press('Escape')
    page.wait_for_timeout(300)
    check('再按 Esc 关掉抽屉', not overlay.is_visible())

    page.evaluate("window.ChatSubagentPreview.open({runId: 'r-demo', stepId: 's1'})")
    page.wait_for_timeout(400)
    page.locator('[data-csp="backdrop"]').click(position={'x': 40, 'y': 400})
    page.wait_for_timeout(300)
    check('点遮罩也能关', not page.locator('.csp-overlay').is_visible())

    reloaded = page.evaluate("window.ChatSubagentPreview.open({})")
    check('缺参数不打开', reloaded is False and not page.locator('.csp-overlay').is_visible())

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
