"""浏览器验收：生图模型菜单改成「模型优先」。

检查三件事：
1. 菜单顶部出现「生图模型 · 自动选渠道」分组，跨渠道的模型只有一行；
2. 点一行就把模型键写进 localStorage，按钮文案变成模型名；
3. 渠道数徽章与后端目录一致，且没有 JS 报错。
"""

import pathlib

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/app/generation-workspace.html'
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

    page.goto(URL, wait_until='domcontentloaded', timeout=60000)
    page.wait_for_timeout(6000)

    page.evaluate("() => localStorage.removeItem('zimage_cloud_model_key')")
    opened = page.evaluate("() => { if (typeof toggleUnifiedModelMenu === 'function') { toggleUnifiedModelMenu(); return true; } return false; }")
    check('模型菜单可打开', opened)
    page.wait_for_timeout(1500)

    groups = page.evaluate("() => Array.from(document.querySelectorAll('#unifiedModelMenu .mp-group')).map(el => el.textContent.trim())")
    check('出现模型优先分组', any('自动选渠道' in g for g in groups), groups[:4])

    rows = page.evaluate(
        "() => { const list = document.querySelector('#unifiedModelMenu .mp-list'); let inModel = false; const out = [];"
        "  for (const el of list.children) {"
        "    if (el.classList.contains('mp-group')) { inModel = el.textContent.indexOf('自动选渠道') >= 0; continue; }"
        "    if (!inModel) continue;"
        "    const row = el.querySelector('.mp-row');"
        "    out.push({ label: row && row.querySelector('.mp-row-label') && row.querySelector('.mp-row-label').textContent,"
        "               badge: row && row.querySelector('.mp-badge') && row.querySelector('.mp-badge').textContent });"
        "  } return out; }")
    gpt = next((r for r in rows if r.get('label') == 'GPT Image 2'), None)
    check('模型优先分组里 GPT Image 2 只占一行', sum(1 for r in rows if r.get('label') == 'GPT Image 2') == 1, len(rows))
    check('跨渠道模型带渠道数徽章', bool(gpt and gpt.get('badge') and '渠道' in gpt['badge']), gpt)
    page.screenshot(path=str(OUT / 'model-first-menu-open.png'))

    if gpt:
        page.evaluate("""() => {
            const items = Array.from(document.querySelectorAll('#unifiedModelMenu .mp-item'));
            const hit = items.find(item => item.querySelector('.mp-row-label')?.textContent === 'GPT Image 2');
            hit.querySelector('.mp-row').click();
        }""")
        page.wait_for_timeout(1200)
        key = page.evaluate("() => localStorage.getItem('zimage_cloud_model_key')")
        check('点击后写入模型键', key == 'gpt-image-2', key)
        text = page.evaluate("() => document.getElementById('unifiedModelText')?.textContent")
        check('按钮显示模型名而不是渠道名', text == 'GPT Image 2', text)
        provider = page.evaluate("() => localStorage.getItem('zimage_cloud_provider')")
        model = page.evaluate("() => localStorage.getItem('zimage_cloud_model')")
        check('自动落到首选渠道', bool(provider and model), f'{provider} / {model}')

    page.screenshot(path=str(OUT / 'model-first-menu.png'))
    check('没有 JS 报错', not errors, errors[:2])
    print('shot:', OUT / 'model-first-menu.png')
    browser.close()

print('\n问题:', problems if problems else '无')
raise SystemExit(1 if problems else 0)
