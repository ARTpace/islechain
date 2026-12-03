"""真实浏览器验收：对话页待办卡 + 输入框 @ 文件 / 斜杠命令。"""

import pathlib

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


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2500)

    # —— 待办卡：走真实 SSE 接口写入同一份状态
    check('待办容器存在', page.locator('#chatTodosHost').count() == 1)
    page.evaluate("""() => window.ChatTodos.apply([
        {text: '拆解需求', status: 'completed'},
        {text: '改代码', status: 'in_progress'},
        {text: '跑验收', status: 'pending'}])""")
    page.wait_for_timeout(300)
    card = page.locator('#chatTodosHost')
    check('待办卡渲染出 3 条', card.locator('.ct-item').count() == 3)
    check('待办进度显示 1/3', '1/3' in card.locator('[data-ct-count]').inner_text())
    check('进行中与已完成状态正确',
          card.locator('.ct-item.is-completed').count() == 1 and card.locator('.ct-item.is-in_progress').count() == 1)
    page.screenshot(path=str(OUT / 'chat-todos.png'))

    # 默认折叠成一行（配合输入区 dock 收紧高度），点开展开、再点收起
    check('待办卡默认折叠', card.locator('.ct-list').is_hidden())
    card.locator('[data-ct-toggle]').click()
    page.wait_for_timeout(200)
    check('待办卡可展开', card.locator('.ct-list').is_visible())
    card.locator('[data-ct-toggle]').click()
    page.wait_for_timeout(200)
    check('待办卡可收起', card.locator('.ct-list').is_hidden())

    # 刷新后从 localStorage 还原（同一会话 id）
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2500)
    check('刷新后待办仍在', page.locator('#chatTodosHost .ct-item').count() == 3,
          'items=%d' % page.locator('#chatTodosHost .ct-item').count())

    # —— 斜杠命令
    prompt = page.locator('#prompt')
    prompt.click()
    page.keyboard.type('/')
    page.wait_for_timeout(400)
    menu = page.locator('#composerAssist')
    check('斜杠命令面板打开', menu.is_visible())
    check('斜杠命令含 /files 与 /clear', '/files' in menu.inner_text() and '/clear' in menu.inner_text())
    page.screenshot(path=str(OUT / 'composer-slash.png'))
    page.keyboard.press('Escape')
    page.wait_for_timeout(200)
    check('Esc 关闭面板', menu.is_hidden())

    # —— @ 文件
    page.evaluate("document.getElementById('prompt').textContent=''")
    prompt.click()
    page.keyboard.type('@')
    # 目录清单要读工作区，服务忙时会慢一点：等条目出现而不是死等固定毫秒
    try:
        page.wait_for_selector('.ca-menu .ca-item', timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(200)
    check('@ 面板打开', menu.is_visible())
    labels = menu.locator('.ca-label').all_inner_texts()
    check('@ 面板列出目录或文件', len(labels) > 0, ','.join(labels[:6]))
    page.screenshot(path=str(OUT / 'composer-mention.png'))

    # 选第一个文件（若有），应插入 /files 三行语法
    file_rows = menu.locator('[data-ca-kind="file"]')
    picked = False
    if file_rows.count():
        file_rows.first.click()
        picked = True
    page.wait_for_timeout(400)
    value = page.evaluate("document.getElementById('prompt').innerText")
    if picked:
        check('选中文件写入 /files 模板', value.startswith('/files "'), repr(value[:60]))
    else:
        check('@ 面板当前目录没有文件（跳过模板断言）', True, '只列到目录')

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
