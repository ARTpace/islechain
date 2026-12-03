"""真实浏览器验收：对话页「桌面控制」开关 + 请求带上 desktop 标志。"""

import pathlib

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
URL = BASE + '/static/app/generation-workspace.html?chat=1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


SEND = """() => {
    const prompt = document.getElementById('prompt');
    prompt.textContent = '把记事本打开';
    prompt.dispatchEvent(new Event('input', {bubbles: true}));
    const btn = document.getElementById('mainGenBtn');
    if (btn) btn.click();
}"""


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))

    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2200)
    page.evaluate("window.localStorage.removeItem('xy_desk_control')")
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2000)

    btn = page.locator('#deskControlBtn')
    check('开关按钮已注入输入区', btn.count() == 1)
    check('按钮已收进输入区「+」菜单', page.evaluate(
        "() => { const b = document.getElementById('deskControlBtn');"
        " const m = document.getElementById('composerMorePanel');"
        " return !!b && !!m && !!b.closest('#composerMorePanel') && !!document.getElementById('composerMoreBtn'); }"))
    check('默认关闭', btn.get_attribute('aria-pressed') == 'false')
    check('默认不显示警示条', page.locator('#deskControlBar').is_hidden())

    page.locator('#composerMoreBtn').click()
    page.wait_for_timeout(300)
    page.locator('#composerMorePanel .ccm-row[data-ccm-for="deskControlBtn"] .ccm-label').click()
    page.wait_for_timeout(300)
    check('点击后打开', btn.get_attribute('aria-pressed') == 'true')
    check('按钮文案变「桌面控制 开」', '开' in btn.evaluate('b => b.textContent'), btn.evaluate('b => b.textContent'))
    bar = page.locator('#deskControlBar')
    check('警示条出现', bar.is_visible())
    check('警示条写明能截屏移动鼠标', '截屏' in bar.inner_text() and '鼠标' in bar.inner_text())
    check('body 打上 desk-ctl-on', page.evaluate("document.body.classList.contains('desk-ctl-on')"))
    check('状态写进 localStorage', page.evaluate("localStorage.getItem('xy_desk_control')") == '1')
    page.screenshot(path=str(OUT / 'desk-control-on.png'))

    # —— 开关在「+」菜单里，点行也应能翻转
    page.locator('#composerMoreBtn').click()
    page.wait_for_timeout(250)
    page.locator('#composerMorePanel .ccm-row[data-ccm-for="deskControlBtn"] .ccm-label').click()
    page.wait_for_timeout(300)
    check('菜单行也能关掉桌面控制', btn.get_attribute('aria-pressed') == 'false')
    page.locator('#composerMoreBtn').click()
    page.wait_for_timeout(250)
    page.locator('#composerMorePanel .ccm-row[data-ccm-for="deskControlBtn"] .ccm-label').click()
    page.wait_for_timeout(300)
    check('菜单行再开回来', btn.get_attribute('aria-pressed') == 'true')

    # —— 刷新后仍保留
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(1800)
    check('刷新后仍为开启', page.locator('#deskControlBtn').get_attribute('aria-pressed') == 'true')
    check('刷新后警示条仍在', page.locator('#deskControlBar').is_visible())

    # —— 拦截请求，看 payload 有没有 desktop
    page.evaluate("""() => {
        window.__cap = null;
        const av = window.ModelAvailability;
        if (av) av.ready = () => false;                 // 别让「没有可用渠道」提前拦住
        window.ChatSession.request = async (opts) => {
            window.__cap = JSON.parse(JSON.stringify(opts.payload || {}));
            throw new Error('UI-CAP');
        };
    }""")
    page.evaluate(SEND)
    try:
        page.wait_for_function("() => !!window.__cap", timeout=8000)
    except Exception:
        page.evaluate(SEND)
        page.wait_for_function("() => !!window.__cap", timeout=8000)
    cap = page.evaluate("window.__cap")
    check('抓到一次对话请求', bool(cap), str(cap)[:120] if cap else '没抓到')
    if cap:
        check('开启时 payload.desktop = true', cap.get('desktop') is True, str(cap.get('desktop')))

    # —— 关掉再发一条，payload 不该带 desktop
    page.locator('#deskControlBar .desk-ctl-off').click()
    page.wait_for_timeout(300)
    check('警示条上的「关掉」能关闭', page.locator('#deskControlBtn').get_attribute('aria-pressed') == 'false')
    check('关闭后 localStorage 记 0', page.evaluate("localStorage.getItem('xy_desk_control')") == '0')
    page.evaluate(SEND)
    try:
        page.wait_for_function("() => !!window.__cap", timeout=8000)
    except Exception:
        page.evaluate(SEND)
        page.wait_for_function("() => !!window.__cap", timeout=8000)
    cap2 = page.evaluate("window.__cap")
    check('关闭时不带 desktop 字段', bool(cap2) and 'desktop' not in cap2, str(cap2)[:120] if cap2 else '没抓到')

    check('全程没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('----')
print('FAILED: %d' % len(problems))
for item in problems:
    print(' - ' + item)
