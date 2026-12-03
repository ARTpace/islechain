"""浏览器验收：上下文面板 —— 环、面板（构成/摘要块/下次压缩）、展开、命令面板入口。

接口用 page.route 打成固定数据，断言只看前端渲染与请求，不依赖真实模型。
"""
import json
import pathlib
import re

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/app/generation-workspace.html?chat=1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

problems = []
compact_posts = []
decompress_posts = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


def stats(percent=42, tokens=53760, window=128000, compacted=12, chars=1180, blocks=None):
    if blocks is None:
        blocks = [
            {'id': 'b1', 'tokens': 18000, 'chars': 620, 'from': 0, 'to': 8,
             'topic': '先做 token 估算，决定窗口表', 'at': 1764700000000, 'latest': False},
            {'id': 'b2', 'tokens': 12000, 'chars': 1180, 'from': 8, 'to': 12,
             'topic': '上下文环接真数据', 'at': 1764700100000, 'latest': True},
        ]
    return {
        'tokens': tokens, 'window': window, 'usable': window - 8000, 'percent': percent,
        'messages': 28, 'turns': 14, 'compact_at': 102000, 'keep_recent': 48000,
        'session': {'tokens': 96000, 'messages': 28, 'turns': 14},
        'breakdown': [
            {'key': 'system', 'label': '系统提示', 'tokens': 1500, 'percent': 3},
            {'key': 'summary', 'label': '摘要', 'tokens': 1180, 'percent': 2},
            {'key': 'media', 'label': '附件与图片', 'tokens': 8000, 'percent': 15},
            {'key': 'text', 'label': '对话文本', 'tokens': 43080, 'percent': 80},
        ],
        'blocks': blocks,
        'nudge': {'threshold': 102000, 'remaining': 48240, 'ready': False},
        'summary': {'count': compacted, 'chars': chars, 'at': 1764700000000,
                    'text': '用户在做上下文改造，决定按 token 算历史；未完成项：手动压缩入口。'},
        'model': 'gpt-4o',
    }


payload = {'value': stats()}

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))

    def handle_context(route):
        route.fulfill(status=200, content_type='application/json', body=json.dumps(payload['value']))

    def handle_compact(route):
        compact_posts.append(json.loads(route.request.post_data or '{}'))
        payload['value'] = stats(percent=8, tokens=10240, compacted=20, chars=1240)
        route.fulfill(status=200, content_type='application/json', body=json.dumps(
            {'ok': True, 'compacted': 20, 'kept': 8, 'summary': {'count': 20, 'chars': 1240, 'at': 1},
             'context': payload['value']}))

    def handle_decompress(route):
        decompress_posts.append(json.loads(route.request.post_data or '{}'))
        route.fulfill(status=200, content_type='application/json', body=json.dumps(
            {'ok': True, 'expanded': 'b2', 'context': payload['value']}))

    page.route(re.compile(r'.*/api/conversations/[^/]+/context\?.*$'), handle_context)
    page.route(re.compile(r'.*/api/conversations/[^/]+/context$'), handle_context)
    page.route(re.compile(r'.*/api/conversations/[^/]+/context/compact$'), handle_compact)
    page.route(re.compile(r'.*/api/conversations/[^/]+/context/decompress$'), handle_decompress)

    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#chatThread', timeout=20000)
    page.wait_for_timeout(7000)   # 等画廊扫描跑完

    check('上下文模块已加载', page.evaluate('() => !!window.ChatContext'))
    check('环按钮在 DOM 里', page.locator('#chatContextBtn').count() == 1)

    # 给页面按一个当前会话，然后按固定数据刷一次
    page.evaluate("""async () => {
        window.chatCurrentConversationId = 'conv-test';
        window.chatContextSystemChars = 2000;
        await window.ChatContext.refresh();
    }""")
    page.wait_for_timeout(300)

    count = page.locator('#chatContextBtn [data-count]').inner_text().strip()
    ring = page.get_attribute('#chatContextBtn [data-ring]', 'stroke-dasharray') or ''
    check('环上显示百分比', count == '42', count)
    check('环弧按百分比画', ring.startswith('23.7'), ring)
    title = page.get_attribute('#chatContextBtn', 'title') or ''
    check('悬停提示带 token 与窗口', '53,760' in title and '128,000' in title, title)

    # 输入区那条细状态（对标 host footer）
    mini = page.locator('.chat-ctx-mini')
    check('输入区有细状态条', mini.count() == 1 and mini.is_visible())
    mini_text = mini.inner_text()
    check('细状态显示百分比与 token', '42%' in mini_text and '53.8k / 128k' in mini_text, mini_text)

    # 打开菜单
    page.evaluate("() => document.getElementById('chatContextBtn').click()")
    page.wait_for_timeout(400)
    menu = page.locator('.chat-ctx-menu')
    check('菜单已展开', menu.is_visible())
    text = menu.inner_text()
    check('菜单显示百分比', '42%' in text, text.replace('\n', ' ')[:140])
    check('菜单显示已发 token / 窗口', '已发 53.8k / 128k' in text, text.replace('\n', ' ')[:140])
    check('菜单显示会话累计', '会话累计 96k · 14 轮 · 28 条' in text, text.replace('\n', ' ')[:160])
    check('菜单有构成条形图', menu.locator('.chat-ctx-break li').count() == 4)
    break_text = menu.locator('.chat-ctx-break').inner_text()
    check('构成含系统/摘要/附件/文本', all(label in break_text for label in ('系统提示', '摘要', '附件与图片', '对话文本')),
          break_text.replace('\n', ' ')[:120])
    check('构成行带数值', '43.1k · 80%' in break_text, break_text.replace('\n', ' ')[:120])
    check('菜单显示下次压缩还差多少', '下次自动压缩还差 48.2k' in text, text.replace('\n', ' ')[:160])
    check('摘要块账本有标题', '摘要块 2 个 · 30k → 1180 字' in text, text.replace('\n', ' ')[:160])
    check('摘要块逐条列出', menu.locator('.chat-ctx-blocks li').count() == 2)
    block_text = menu.locator('.chat-ctx-blocks').inner_text()
    check('块行有大小与话题', '12k → 1180 字' in block_text and '上下文环接真数据' in block_text,
          block_text.replace('\n', ' ')[:120])
    check('只有最近一块可展开', menu.locator('.chat-ctx-blocks [data-expand]').count() == 1)
    check('压缩条在 42% 位置', page.evaluate(
        "() => document.querySelector('.chat-ctx-bar > i').style.width") == '42%')
    check('有立即压缩按钮', menu.locator('[data-compact]').count() == 1)
    check('有查看摘要按钮', menu.locator('[data-view-summary]').is_visible())
    page.screenshot(path=str(OUT / 'context-menu.png'))

    # 查看摘要
    menu.locator('[data-view-summary]').click()
    page.wait_for_timeout(200)
    modal = page.locator('.chat-ctx-modal')
    check('摘要弹层能看到内容', modal.is_visible() and '按 token 算历史' in modal.inner_text())
    modal.locator('.chat-ctx-close').click()
    page.wait_for_timeout(150)
    check('摘要弹层能关掉', not modal.is_visible())

    # 展开最近一块
    page.evaluate("() => document.getElementById('chatContextBtn').click()")
    page.wait_for_timeout(300)
    page.locator('.chat-ctx-menu [data-expand]').click()
    page.wait_for_timeout(500)
    check('展开请求发到接口', len(decompress_posts) == 1 and decompress_posts[0].get('block_id') == 'b2',
          decompress_posts)

    # 立即压缩
    page.evaluate("() => document.getElementById('chatContextBtn').click()")
    page.wait_for_timeout(300)
    page.locator('.chat-ctx-menu [data-compact]').click()
    page.wait_for_timeout(700)
    check('压缩请求发到接口', len(compact_posts) == 1, compact_posts)
    count = page.locator('#chatContextBtn [data-count]').inner_text().strip()
    check('压缩后环刷新到 8%', count == '8', count)
    page.evaluate("() => document.getElementById('chatContextBtn').click()")
    page.wait_for_timeout(300)
    menu_text = page.locator('.chat-ctx-menu').inner_text()
    check('压缩后菜单跟着刷新', '已发 10.2k / 128k' in menu_text, menu_text.replace('\n', ' ')[:140])
    page.screenshot(path=str(OUT / 'context-menu-after.png'))

    # 高占用时变红
    payload['value'] = stats(percent=91, tokens=116480,
                             blocks=[dict(b, latest=(i == 0)) for i, b in enumerate(
                                 [{'id': 'b1', 'tokens': 30000, 'chars': 1240, 'from': 0, 'to': 20,
                                   'topic': '上下文改造', 'at': 1}])])
    page.evaluate("async () => { await window.ChatContext.refresh(); }")
    page.wait_for_timeout(300)
    cls = page.get_attribute('#chatContextBtn', 'class') or ''
    check('超过 85% 标红', 'is-hot' in cls, cls)
    check('细状态条也跟着变红', 'is-hot' in (page.get_attribute('.chat-ctx-mini', 'class') or ''))
    page.evaluate("() => document.getElementById('chatContextBtn').click()")
    page.wait_for_timeout(300)
    level = page.evaluate("() => document.querySelector('.chat-ctx-bar > i').dataset.level")
    check('进度条进入 hot 档', level == 'hot', level)
    page.keyboard.press('Escape')
    page.screenshot(path=str(OUT / 'context-ring-hot.png'))

    # 命令面板里有压缩入口
    page.keyboard.press('Escape')
    page.keyboard.press('Control+k')
    page.wait_for_timeout(400)
    page.fill('#chatPaletteInput', '压缩')
    page.wait_for_timeout(300)
    items = page.locator('#chatPaletteList .cp-item')
    labels = [items.nth(i).inner_text() for i in range(items.count())]
    check('命令面板有「压缩上下文」', any('压缩上下文' in label for label in labels), labels[:3])
    before = len(compact_posts)
    page.keyboard.press('Enter')
    page.wait_for_timeout(600)
    check('回车真的触发压缩', len(compact_posts) == before + 1, len(compact_posts))
    check('页面无 JS 报错', not errors, errors[:2])

    browser.close()

print('\n' + ('全部通过' if not problems else '失败：' + '、'.join(problems)))
raise SystemExit(0 if not problems else 1)
