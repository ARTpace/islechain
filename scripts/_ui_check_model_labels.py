"""浏览器验收：API 平台设置页 —— 模型显示名留空时自动带上可读名字。

不写真实配置：只切换选中平台并看 DOM 里的 placeholder / 菜单文案。
"""
import pathlib

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/setting/api-settings.html?v=auto-model-label-v1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))

    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('.provider-card', timeout=25000)
    page.wait_for_timeout(2500)

    providers = page.evaluate("() => (typeof providers !== 'undefined' ? providers.map(p => p.id) : [])")
    check('平台列表已加载', bool(providers), providers[:6])

    target = 'webapi' if 'webapi' in providers else (providers[0] if providers else '')
    card = page.locator('.provider-card', has_text='WebAPI')
    if card.count():
        card.first.click()
    else:
        page.evaluate("(id) => { selectProvider(id); }", target)
    page.wait_for_timeout(1500)

    placeholders = page.evaluate(
        "() => Array.from(document.querySelectorAll('.model-row')).map(row => {"
        "  const model = row.querySelector('input');"
        "  const label = row.querySelector('.model-label');"
        "  return { model: model && model.value, placeholder: label && label.placeholder, title: label && label.title };"
        "})")
    check('模型行渲染出来了', bool(placeholders), len(placeholders))
    auto_rows = [row for row in placeholders if str(row.get('placeholder') or '').startswith('自动：')]
    check('留空的显示名带自动名字', bool(auto_rows), [row['placeholder'] for row in auto_rows][:4])
    check('自动名字只出现在模型名前端（不含平台前缀）',
          all('bt_gpt_image/' not in str(row.get('placeholder')) for row in auto_rows))
    check('标题里提示留空的后果',
          all('留空自动使用' in str(row.get('title')) for row in auto_rows))

    shot = OUT / 'api-model-labels-auto.png'
    first_row = page.locator('.model-row').first
    if first_row.count():
        first_row.scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path=str(shot), full_page=False)
    else:
        page.screenshot(path=str(shot), full_page=False)
    check('没有 JS 报错', not errors, errors[:2])
    print('shot:', shot)
    browser.close()

print('\n问题:', problems if problems else '无')
raise SystemExit(1 if problems else 0)
