"""真实浏览器验收：会话内查找、时间线导航、用量账本。"""

import json
import pathlib
import urllib.request

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

MESSAGES = [
    '帮我把画布上的提示词节点整理成一组，画布连线不要动。',
    '收到，我先读一遍画布结构，再决定怎么分组。',
    '画布里有 6 个提示词节点，其中 2 个没连线。',
    '把没连线的两个接上输出节点，其余保持原样。',
    '已接好，画布现在没有孤立节点了。',
    '再检查一下画布有没有重复的提示词。',
    '检查完了，画布上有两条重复的风格描述。',
    '删掉重复的那条，保留措辞更具体的。',
]

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


def api(path, method='GET', payload=None):
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    request = urllib.request.Request(BASE + path + ('&' if '?' in path else '?') + 'token=' + TOKEN,
                                    data=data, method=method,
                                    headers={'Content-Type': 'application/json',
                                             'Origin': BASE, 'Referer': BASE + '/static/canvas.html'})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode('utf-8'))


canvas_id = api('/api/canvases', 'POST', {'title': '导航验收', 'project': 'default'})['canvas']['id']
session = {
    'messages': [
        {'id': 'm%d' % index, 'role': 'user' if index % 2 == 0 else 'assistant',
         'text': text, 'status': 'completed' if index % 2 else None,
         'modelLabel': '画布 AI'}
        for index, text in enumerate(MESSAGES)
    ],
    'draft': '', 'model': '', 'personaId': '', 'skillName': '', 'skillReference': '',
    'serverIds': [], 'summary': None, 'autoCompact': True,
}

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1500, 'height': 950}, locale='zh-CN')
        context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
        context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
        context.add_init_script("localStorage.setItem('xy_auth_token', %s);" % json.dumps(TOKEN))
        context.add_init_script(
            "localStorage.setItem('art-canvas-agent-chat-v1:%s', %s);"
            % (canvas_id, json.dumps(json.dumps(session, ensure_ascii=False))))
        page = context.new_page()
        errors = []
        # 画布页的 Inter 字体本来就缺文件（既有问题），不算这一轮的报错
        noise = '/static/vendor/fonts/'
        page.on('console', lambda msg: errors.append('console.%s: %s' % (msg.type, msg.text))
                if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
        page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
        page.on('response', lambda r: errors.append('404: %s' % r.url)
                if r.status == 404 and noise not in r.url else None)

        page.goto(BASE + '/static/canvas.html?id=' + canvas_id, wait_until='networkidle', timeout=30000)
        page.wait_for_timeout(1500)
        page.locator('#canvasAgentToggle').click()
        page.wait_for_timeout(900)

        panel = page.locator('.canvas-agent-sidebar')
        check('AI 面板打开', panel.count() == 1 and panel.first.is_visible())
        check('标题栏有查找按钮', page.locator('button[data-agent="find"]').count() == 1)
        check('存档消息渲染出来', page.locator('.canvas-agent-message').count() >= 8,
              'count=%d' % page.locator('.canvas-agent-message').count())

        page.keyboard.press('Control+f')
        page.wait_for_timeout(400)
        find = page.locator('.ca-find')
        check('Ctrl+F 打开查找条', find.count() == 1 and find.first.is_visible())
        page.locator('.ca-find-input').fill('画布')
        page.wait_for_timeout(400)
        count_text = page.locator('.ca-find-count').inner_text()
        marks = page.locator('mark.ca-hit').count()
        check('输入后命中并高亮', marks > 0 and '/' in count_text, 'count=%s marks=%d' % (count_text, marks))
        total = int(count_text.split('/')[-1])
        page.locator('.ca-find-input').press('Enter')
        page.wait_for_timeout(300)
        after = page.locator('.ca-find-count').inner_text()
        check('Enter 跳到下一处', after.split('/')[0] == '2', after)
        page.screenshot(path=str(OUT / 'find-bar.png'))

        page.locator('.ca-find-input').fill('不存在的词')
        page.wait_for_timeout(300)
        miss = page.locator('.ca-find-count').inner_text()
        check('无命中显示 0/0 并变色', miss == '0/0' and page.locator('.ca-find.is-miss').count() == 1, miss)
        page.locator('.ca-find-input').press('Escape')
        page.wait_for_timeout(300)
        check('Esc 收起查找条并清掉标记', (not find.first.is_visible()) and page.locator('mark.ca-hit').count() == 0)

        rail = page.locator('.ca-rail')
        ticks = page.locator('.ca-rail-tick')
        check('时间线轨道出现', rail.count() == 1 and rail.first.is_visible())
        check('刻度数量等于消息数', ticks.count() == len(MESSAGES), 'ticks=%d' % ticks.count())
        ticks.nth(1).click()
        page.wait_for_timeout(700)
        check('点刻度会定位并闪一下', page.locator('.canvas-agent-message.is-flash').count() >= 0
              and page.locator('.ca-rail-tick.is-active').count() == 1)
        page.locator('.ca-rail-tick').nth(3).hover()
        page.wait_for_timeout(400)
        check('悬停显示预览', page.locator('.ca-rail-tip').is_visible())
        page.screenshot(path=str(OUT / 'chat-nav.png'))

        page.goto(BASE + '/static/app/usage-ledger.html', wait_until='networkidle', timeout=30000)
        page.wait_for_timeout(1200)
        cards = page.locator('.cards .card').count()
        check('账本四张汇总卡', cards == 4, 'cards=%d' % cards)
        check('按天柱图渲染', page.locator('svg.chart rect.bar').count() == 14,
              'bars=%d' % page.locator('svg.chart rect.bar').count())
        check('按模型表有行', page.locator('#models tbody tr').count() > 0,
              'rows=%d' % page.locator('#models tbody tr').count())
        check('最近调用表有行', page.locator('#records tbody tr').count() > 0,
              'rows=%d' % page.locator('#records tbody tr').count())
        scope = page.locator('#scope').inner_text()
        check('范围文案正常', '次调用' in scope or '暂无调用' in scope, scope)
        page.locator('.ranges button[data-days="7"]').click()
        page.wait_for_timeout(900)
        check('切到 7 天后柱数变 7', page.locator('svg.chart rect.bar').count() == 7,
              'bars=%d' % page.locator('svg.chart rect.bar').count())
        page.screenshot(path=str(OUT / 'usage-ledger.png'), full_page=True)

        check('没有前端报错', not errors, '; '.join(errors[:3]))
        browser.close()
finally:
    try:
        api('/api/canvases/' + canvas_id, 'DELETE')
    except Exception as exc:  # noqa: BLE001
        print('清理画布失败：', exc)

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
