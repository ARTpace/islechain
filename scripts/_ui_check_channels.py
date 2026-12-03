"""真实浏览器验收：通道会话页 + 对话页顶栏入口。"""

import json
import pathlib

import requests
from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)
HEADERS = {'Origin': BASE, 'Referer': BASE + '/static/app/channels.html',
           'Cookie': 'xy_auth_token=' + TOKEN}
BOT = '123456789:AAH-ui-check-8842'

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


# —— 0. 清掉上次失败留下的测试通道
for item in (requests.get(BASE + '/api/channels', headers=HEADERS, timeout=10).json().get('channels') or []):
    if item.get('name') == 'UI 测试通道':
        requests.delete(BASE + '/api/channels/' + item['id'], headers=HEADERS, timeout=10)

# —— 1. 真接口：创建、脱敏、删除
created = requests.post(BASE + '/api/channels', headers=HEADERS, timeout=10,
                        json={'kind': 'telegram', 'name': 'UI 测试通道', 'token': BOT})
check('创建通道 200', created.status_code == 200, str(created.status_code))
check('响应里没有明文 token', BOT not in created.text, created.text[:120])
channel_id = (created.json().get('channel') or {}).get('id') if created.status_code == 200 else ''
listed = requests.get(BASE + '/api/channels', headers=HEADERS, timeout=10)
check('列表里也只有尾号', listed.status_code == 200 and BOT not in listed.text)
check('尾号对得上', bool(channel_id) and BOT[-4:] in listed.text, listed.text[:160])

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    page.on('dialog', lambda dialog: dialog.accept())

    page.goto(BASE + '/static/app/channels.html', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#chList', timeout=15000)
    page.wait_for_timeout(1200)

    card = page.locator('.chan', has_text='UI 测试通道')
    check('通道卡片出现', card.count() == 1)
    if card.count():
        page.screenshot(path=str(OUT / 'channels-list.png'))
        check('卡片显示尾号', BOT[-4:] in card.first.inner_text(), card.first.inner_text().replace('\n', ' · '))
        check('页面上没有明文 token', BOT not in page.content())
        card.locator('button[data-op="edit"]').click()
        page.wait_for_timeout(300)
        check('编辑弹窗打开', page.locator('#chDialog').is_visible())
        check('token 输入框留空并提示已保存', page.locator('#chToken').input_value() == ''
              and '已保存' in page.locator('#chToken').get_attribute('placeholder'))
        check('自动回复默认关', page.locator('#chAutoReply').is_checked() is False)
        page.locator('#chCancel').click()
        page.wait_for_timeout(200)

    # —— 2. 用桩数据看会话列表与正文
    page.evaluate("""() => {
        const real = window.fetch;
        window.__sent = null;
        window.fetch = async (url, options = {}) => {
            const text = String(url);
            const ok = body => ({ ok: true, status: 200, json: async () => body });
            if (text.includes('/chats/') && text.endsWith('/send')) {
                window.__sent = JSON.parse(options.body || '{}');
                return ok({ sent: true, message_id: 1 });
            }
            if (/\\/api\\/channels\\/[^/]+\\/chats$/.test(text)) {
                return ok({ chats: [
                    {chat_id: '1001', title: '张三', last_at: '2026-12-03 10:02:11',
                     last_text: '帮我看看这张图', last_role: 'user', count: 3},
                    {chat_id: '1002', title: '设计群', last_at: '2026-12-03 09:40:00',
                     last_text: '收到', last_role: 'assistant', count: 8}
                ]});
            }
            if (/\\/api\\/channels\\/[^/]+\\/chats\\/1001$/.test(text)) {
                return ok({chat_id: '1001', messages: [
                    {role: 'user', name: '张三', text: '帮我看看这张图', at: '2026-12-03 10:01:00'},
                    {role: 'assistant', text: '图里是一只橘猫。', at: '2026-12-03 10:02:11'}
                ]});
            }
            return real(url, options);
        };
    }""")
    page.locator('.chan').first.click()          # 重选通道，让会话列表走桩数据
    page.wait_for_timeout(600)
    page.locator('.chat-item', has_text='张三').click()
    page.wait_for_timeout(900)
    check('会话正文渲染出两条', page.locator('#threadBody .bubble').count() == 2,
          'count=%d' % page.locator('#threadBody .bubble').count())
    check('对方气泡显示名字', '张三' in page.locator('#threadBody .bubble.user').inner_text())
    check('我方气泡靠左显示「我」', '我' in page.locator('#threadBody .bubble.assistant').inner_text())
    check('标题换成会话名', page.locator('#threadTitle').inner_text() == '张三',
          page.locator('#threadTitle').inner_text())
    page.screenshot(path=str(OUT / 'channels-thread.png'))

    page.fill('#sendText', '好的，我看看')
    page.click('#sendBtn')
    page.wait_for_timeout(900)
    check('发送带上文本', (page.evaluate('window.__sent') or {}).get('text') == '好的，我看看',
          str(page.evaluate('window.__sent')))
    check('发送后清空输入框', page.locator('#sendText').input_value() == '')

    # —— 3. 删通道
    page.evaluate("window.fetch = window.fetch")   # 桩保留也无妨，删除会落到真接口
    card = page.locator('.chan', has_text='UI 测试通道')
    card.locator('button[data-op="delete"]').click()
    page.wait_for_timeout(1200)
    check('删除后卡片消失', page.locator('.chan', has_text='UI 测试通道').count() == 0)

    # —— 4. 对话页顶栏入口
    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2600)
    check('对话页顶栏有通道入口', page.locator('#channelsBtn').count() == 1)
    check('入口在对话顶栏里', page.locator('#chatTopbar #channelsBtn').count() == 1)
    page.screenshot(path=str(OUT / 'channels-entry.png'))
    check('全程没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

# 收尾：确保测试通道不留在用户数据里
if channel_id:
    requests.delete(BASE + '/api/channels/' + channel_id, headers=HEADERS, timeout=10)

print('----')
print('FAILED: %d' % len(problems))
for item in problems:
    print(' - ' + item)

