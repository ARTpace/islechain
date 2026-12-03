"""真实浏览器验收：插件市场（列表 / 搜索 / 详情 / 沙箱预览 / 启停 / 安装校验）。"""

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
                                     headers={'Origin': BASE, 'Referer': BASE + '/static/app/plugin-market.html'})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode('utf-8'))


TARGET = {'typeId': 'local.text-format', 'version': '1.0.0'}

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1400, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('console', lambda msg: errors.append('console.%s: %s' % (msg.type, msg.text))
            if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    page.on('response', lambda r: errors.append('404: %s' % r.url)
            if r.status == 404 and '/static/vendor/fonts/' not in r.url else None)

    page.goto(BASE + '/static/app/plugin-market.html', wait_until='networkidle', timeout=45000)
    page.wait_for_timeout(1200)

    scope = page.locator('#scope').inner_text()
    total = len(catalog()['definitions'])
    check('目录读取且有数量', '个插件' in scope and str(total) in scope, scope)
    check('列表条数等于目录定义数', page.locator('.item').count() == total,
          'items=%d total=%d' % (page.locator('.item').count(), total))

    page.locator('#search').fill('unity')
    page.wait_for_timeout(300)
    filtered = page.locator('.item').count()
    check('搜索按名称/ID过滤', 0 < filtered < total, 'filtered=%d' % filtered)
    page.locator('#search').fill('')
    page.wait_for_timeout(300)

    page.locator('[data-filter="off"]').click()
    page.wait_for_timeout(250)
    check('筛选已停用为空态或只剩停用项', page.locator('.item').count() == 0
          or page.locator('.item .dot.is-on').count() == 0)
    page.locator('[data-filter="all"]').click()
    page.wait_for_timeout(250)

    page.locator('.item').first.click()
    page.wait_for_timeout(400)
    check('详情有参数表', page.locator('#detail section.block table tbody tr').count() > 0)
    check('详情有沙箱预览区', page.locator('#detail h2', has_text='界面预览（沙箱）').count() == 1)
    check('无自定义界面时用自动表单', page.locator('#detail .preview .form').count() == 1)
    page.screenshot(path=str(OUT / 'plugin-market.png'))

    # 启停：关掉再开回来，失败也要尽力恢复
    was_enabled = page.locator('#enabledToggle').is_checked()
    try:
        page.locator('#detail label.switch').click()
        page.wait_for_timeout(900)
        off_now = TARGET in [{'typeId': item.split('@')[0], 'version': item.split('@')[1]}
                            for item in catalog().get('disabled', [])]
        check('停用后目录里进了 disabled', off_now or not was_enabled,
              'disabled=%s' % catalog().get('disabled'))
        if page.locator('#enabledToggle').count():
            page.locator('#detail label.switch').click()
            page.wait_for_timeout(900)
        back = TARGET not in [{'typeId': item.split('@')[0], 'version': item.split('@')[1]}
                             for item in catalog().get('disabled', [])]
        check('再打开后恢复启用', back)
    finally:
        # 兜底：无论断言结果如何都把它恢复成启用
        if TARGET in [{'typeId': item.split('@')[0], 'version': item.split('@')[1]}
                      for item in catalog().get('disabled', [])]:
            payload = json.dumps({'action': 'enabled', 'typeId': TARGET['typeId'],
                                  'version': TARGET['version'], 'enabled': True,
                                  'revision': catalog()['revision']}).encode('utf-8')
            request = urllib.request.Request(
                BASE + '/api/mcp/node-catalog?token=' + TOKEN, data=payload, method='POST',
                headers={'Content-Type': 'application/json', 'Origin': BASE,
                         'Referer': BASE + '/static/app/plugin-market.html'})
            urllib.request.urlopen(request, timeout=15).read()
            print('（已把 %s 恢复启用）' % TARGET['typeId'])

    page.locator('#installBtn').click()
    page.wait_for_timeout(400)
    check('安装对话框打开', page.locator('#installDialog').is_visible())
    page.locator('#installText').fill('{不是 JSON')
    page.locator('#installSubmit').click()
    page.wait_for_timeout(300)
    check('非法 JSON 给中文提示', page.locator('#installError').is_visible()
          and 'JSON' in page.locator('#installError').inner_text(),
          page.locator('#installError').inner_text()[:60])
    page.locator('#installDialog [data-close]').click()
    page.wait_for_timeout(300)
    check('对话框可关闭', not page.locator('#installDialog').is_visible())

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)

