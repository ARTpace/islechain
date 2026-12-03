"""真实浏览器验收：对话页「状态 / 活动」卡。"""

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

    host = page.locator('#chatRunCardsHost')
    check('状态/活动卡容器存在', host.count() == 1)
    check('没跑过时整块隐藏', host.is_hidden())

    # —— 一次运行：begin → tool → progress → tool 结束 → failed → settle
    page.evaluate("""() => {
        window.chatCurrentConversationId = 'ui-check-runcards';
        window.localStorage.removeItem('xy_chat_activity:ui-check-runcards');
        window.localStorage.removeItem('xy_chat_run:ui-check-runcards');
        window.ChatRunCards.switchTo('ui-check-runcards');
        window.ChatRunCards.begin();
        window.ChatRunCards.tool({name: 'web.search', status: 'running'});
        window.ChatRunCards.tool({name: 'web.search', status: 'completed'});
        window.ChatRunCards.progress('正在整理较早对话…');
        window.ChatRunCards.tool({name: 'image.cutout', status: 'running'});
        window.ChatRunCards.tool({name: 'image.cutout', status: 'failed'});
    }""")
    page.wait_for_timeout(400)
    status_card = host.locator('[data-crc-status]')
    check('运行中显示卡片', host.is_visible())
    check('运行中徽标为进行中', status_card.locator('[data-crc-phase]').inner_text() == '进行中',
          status_card.locator('[data-crc-phase]').inner_text())
    check('阶段显示最近 progress', '整理较早对话' in status_card.locator('[data-crc-stage]').inner_text(),
          status_card.locator('[data-crc-stage]').inner_text())
    run_text = status_card.locator('[data-crc-run]').inner_text()
    check('本轮显示 2 次工具与计时', '2 次工具' in run_text and '计时中' in run_text, run_text)
    act = host.locator('[data-crc-activity]')
    check('活动卡列出 2 条', act.locator('.crc-item').count() == 2,
          'count=%d' % act.locator('.crc-item').count())
    check('完成 / 失败状态着色正确',
          act.locator('.crc-item.is-completed').count() == 1 and act.locator('.crc-item.is-failed').count() == 1)
    check('失败项带错误色元信息', '失败' in act.locator('.crc-item.is-failed .crc-meta').inner_text(),
          act.locator('.crc-item.is-failed .crc-meta').inner_text())
    page.screenshot(path=str(OUT / 'chat-run-cards.png'))

    # —— 默认折叠成一行，点开才看到明细，再点收回
    check('状态卡默认折叠', status_card.locator('[data-crc-status-body]').is_hidden())
    status_card.locator('[data-crc-status-toggle]').click()
    page.wait_for_timeout(200)
    check('状态卡可展开', status_card.locator('[data-crc-status-body]').is_visible())
    status_card.locator('[data-crc-status-toggle]').click()
    page.wait_for_timeout(200)
    check('状态卡可收起', status_card.locator('[data-crc-status-body]').is_hidden())

    # —— 结束：停表 + 落盘
    page.evaluate("window.ChatRunCards.settle()")
    page.wait_for_timeout(500)
    check('结束后徽标为已完成', status_card.locator('[data-crc-phase]').inner_text() == '已完成',
          status_card.locator('[data-crc-phase]').inner_text())
    session_text = status_card.locator('[data-crc-session]').inner_text()
    check('会话行有内容（用量或读取提示）', bool(session_text.strip()) and session_text.strip() != '—', session_text)

    stored = page.evaluate("JSON.parse(localStorage.getItem('xy_chat_run:ui-check-runcards')||'null')")
    check('耗时已落 localStorage', bool(stored) and stored.get('elapsedMs', 0) > 0, str(stored))

    # —— 刷新后还原
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2500)
    page.evaluate("window.ChatRunCards.switchTo('ui-check-runcards')")
    page.wait_for_timeout(300)
    check('刷新后活动仍在', page.locator('#chatRunCardsHost .crc-item').count() == 2,
          'count=%d' % page.locator('#chatRunCardsHost .crc-item').count())

    # —— 新会话清洗
    page.evaluate("window.ChatRunCards.switchTo('')")
    page.wait_for_timeout(200)
    check('切到新会话后隐藏', page.locator('#chatRunCardsHost').is_hidden())

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
