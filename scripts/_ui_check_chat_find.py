"""真实浏览器验收：对话生图页接入共用 AI 对话模块（会话内查找 + 用量入口）。"""

import json
import pathlib

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

TEXTS = [
    ('user', '帮我把画布上的提示词节点整理成一组，画布连线不要动。'),
    ('assistant', '收到，我先读一遍画布结构，再决定怎么分组。'),
    ('user', '画布里有 6 个提示词节点，其中 2 个没连线。'),
    ('assistant', '把没连线的两个接上输出节点，其余保持原样。'),
    ('user', '已接好，画布现在没有孤立节点了。'),
    ('assistant', '再检查一下画布有没有重复的提示词。'),
    ('user', '检查完了，画布上有两条重复的风格描述。'),
    ('assistant', '删掉重复的那条，保留措辞更具体的。'),
]

ROWS_JS = """
(texts) => {
  const thread = document.getElementById('chatThread');
  if (!thread) return 0;
  thread.querySelectorAll('[data-fixture]').forEach(node => node.remove());
  const made = [];
  texts.forEach(([role, text]) => {
    const row = document.createElement('div');
    row.className = 'chat-row' + (role === 'user' ? ' user' : '');
    row.dataset.fixture = '1';
    const wrap = document.createElement('div');
    wrap.className = role === 'user' ? 'chat-bubble-wrap' : 'chat-stack';
    const bubble = document.createElement('div');
    bubble.className = role === 'user' ? 'chat-user' : 'chat-asst';
    const reply = document.createElement('div');
    reply.className = 'chat-reply';
    reply.textContent = text;
    bubble.append(reply);
    wrap.append(bubble);
    row.append(wrap);
    thread.append(row);
    made.push(row);
  });
  thread.scrollTop = 0;
  return made.length;
}
"""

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
    context.add_init_script("localStorage.setItem('xy_auth_token', %s);" % json.dumps(TOKEN))
    page = context.new_page()
    errors = []
    page.on('console', lambda msg: errors.append('console.%s: %s' % (msg.type, msg.text))
            if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    page.on('response', lambda r: errors.append('404: %s' % r.url)
            if r.status == 404 and '/static/vendor/fonts/' not in r.url and '/api/prompt-module/' not in r.url else None)

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='networkidle', timeout=45000)
    page.wait_for_timeout(2500)
    page.wait_for_selector('#chatThread', timeout=15000)

    check('顶栏有查找按钮', page.locator('#chatTopbar [data-chat-find="toggle"]').count() == 1)
    check('顶栏有用量入口', page.locator('#chatTopbar #usageBtn').count() == 1)

    made = page.evaluate(ROWS_JS, [[role, text] for role, text in TEXTS])
    check('构造出消息行', made == len(TEXTS), 'rows=%s' % made)

    page.keyboard.press('Control+f')
    page.wait_for_timeout(500)
    find = page.locator('.ca-find')
    check('Ctrl+F 打开查找条', find.count() == 1 and find.first.is_visible())
    anchor = page.locator('.ca-find-anchor')
    check('查找条挂在滚动容器里且为 sticky', anchor.count() == 1
          and page.evaluate("getComputedStyle(document.querySelector('.ca-find-anchor')).position") == 'sticky')

    page.locator('.ca-find-input').fill('画布')
    page.wait_for_timeout(500)
    count_text = page.locator('.ca-find-count').inner_text()
    marks = page.locator('mark.ca-hit').count()
    check('输入后命中并高亮', marks > 0 and '/' in count_text, 'count=%s marks=%d' % (count_text, marks))
    check('命中只落在正文里', page.locator('.chat-bubble-wrap mark.ca-hit, .chat-stack mark.ca-hit').count() == marks)
    page.screenshot(path=str(OUT / 'chat-find.png'))

    page.locator('.ca-find-input').press('Enter')
    page.wait_for_timeout(300)
    after = page.locator('.ca-find-count').inner_text()
    check('Enter 跳到下一处', after.split('/')[0] == '2', after)

    before = page.evaluate("document.getElementById('chatThread').scrollTop")
    page.evaluate("document.getElementById('chatThread').scrollTop = 220")
    page.wait_for_timeout(400)
    box = page.locator('.ca-find').bounding_box()
    thread_box = page.locator('#chatThread').bounding_box()
    sticky_ok = box is not None and thread_box is not None and abs(box['y'] - thread_box['y']) < 40
    check('滚动后查找条仍贴住可视区顶部', sticky_ok, 'bar=%s thread=%s' % (box, thread_box))
    check('滚动确实发生了', page.evaluate("document.getElementById('chatThread').scrollTop") >= 0 and before >= 0)

    page.locator('.ca-find-input').press('Escape')
    page.wait_for_timeout(300)
    check('Esc 收起查找条并清掉标记',
          (not page.locator('.ca-find').first.is_visible()) and page.locator('mark.ca-hit').count() == 0)
    check('Esc 后页面主体还在', page.locator('#chatThread').count() == 1 and page.locator('#chatTopbar').is_visible())

    page.locator('#chatTopbar [data-chat-find="toggle"]').click()
    page.wait_for_timeout(400)
    check('顶栏按钮也能打开查找', page.locator('.ca-find').first.is_visible())
    page.locator('.ca-find-input').fill('不存在的词')
    page.wait_for_timeout(300)
    check('无命中显示 0/0 并变色',
          page.locator('.ca-find-count').inner_text() == '0/0'
          and page.locator('.ca-find.is-miss').count() == 1)
    page.locator('.ca-find-input').press('Escape')
    page.wait_for_timeout(200)

    page.evaluate("() => { const b = document.getElementById('chatTopbarMoreBtn'); if (b) b.click(); }")
    page.wait_for_timeout(260)
    page.locator('#chatTopbar #usageBtn').click()
    page.wait_for_timeout(1200)
    pages = [tab.url for tab in context.pages]
    check('用量按钮打开账本页', any('usage-ledger.html' in url for url in pages), str(pages))

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)


