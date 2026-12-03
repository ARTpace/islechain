"""真实浏览器验收：电脑配对页 + 手机端（配对、会话、发送）。"""

import pathlib

import requests
from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)
HEADERS = {'Origin': BASE, 'Referer': BASE + '/static/app/pair.html',
           'Cookie': 'xy_auth_token=' + TOKEN}
DESK = {'Cookie': 'xy_auth_token=' + TOKEN}

problems = []


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' - ' + detail) if detail else ''))
    if not ok:
        problems.append(name + ((' - ' + detail) if detail else ''))


def new_code():
    return requests.post(BASE + '/api/devices/pair-code', headers=HEADERS, timeout=10).json()['code']


# 清掉上次跑失败的测试设备
for item in (requests.get(BASE + '/api/devices', headers=HEADERS, timeout=10).json().get('devices') or []):
    if item.get('name', '').startswith('UI'):
        requests.delete(BASE + '/api/devices/' + item['id'], headers=HEADERS, timeout=10)

code = new_code()
pair_res = requests.post(BASE + '/api/devices/pair', timeout=10, json={'code': code, 'name': 'UI 手机'})
check('配对成功 200', pair_res.status_code == 200, pair_res.text[:120])
device_token = (pair_res.json() or {}).get('token', '')
device_id = ((pair_res.json() or {}).get('device') or {}).get('id', '')
check('拿到设备令牌', device_token.startswith('dev_'))
same = requests.post(BASE + '/api/devices/pair', timeout=10, json={'code': code, 'name': 'UI 手机2'})
check('配对码只能用一次', same.status_code == 422, str(same.status_code))

# 设备令牌等价登录：接口能通，且是同一个账号
conv = requests.get(BASE + '/api/conversations?limit=1', timeout=10,
                    headers={'Cookie': 'xy_auth_token=' + device_token})
check('设备令牌能读会话列表', conv.status_code == 200, str(conv.status_code))
bad = requests.get(BASE + '/api/conversations?limit=1', timeout=10,
                   headers={'Cookie': 'xy_auth_token=dev_' + 'f' * 32})
check('假令牌被 401', bad.status_code == 401, str(bad.status_code))

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1180, 'height': 900}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))
    page.on('dialog', lambda dialog: dialog.accept())

    # —— 电脑配对页
    page.goto(BASE + '/static/app/pair.html', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#pairCode', timeout=15000)
    page.wait_for_timeout(900)
    page_code = page.locator('#pairCode').inner_text()
    check('配对码是 6 位数字', len(page_code) == 6 and page_code.isdigit(), page_code)
    check('提示里带倒计时', '失效' in page.locator('#pairHint').inner_text(), page.locator('#pairHint').inner_text())
    check('给出了局域网地址', page.locator('#pairUrls a').count() >= 1,
          'count=%d' % page.locator('#pairUrls a').count())
    check('设备列表里能看到刚配对的手机', page.locator('.device', has_text='UI 手机').count() == 1)
    page.screenshot(path=str(OUT / 'pair-code.png'))

    # 用页面上的码再配一台，验证「页面出码 → 真能配对」
    ok = requests.post(BASE + '/api/devices/pair', timeout=10, json={'code': page_code, 'name': 'UI 第二台'})
    check('页面上的码能配对', ok.status_code == 200, ok.text[:100])
    page.locator('#pairNew').click()
    page.wait_for_timeout(900)
    check('重新生成后码变了', page.locator('#pairCode').inner_text() != page_code)
    page.reload(wait_until='domcontentloaded')
    page.wait_for_timeout(1200)
    check('刷新后设备列表有两台', page.locator('.device').count() >= 2,
          'count=%d' % page.locator('.device').count())

    # —— 手机端：配对
    phone = browser.new_context(viewport={'width': 390, 'height': 844}, locale='zh-CN',
                                user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148')
    mobile = phone.new_page()
    mobile_errors = []
    mobile.on('pageerror', lambda exc: mobile_errors.append('pageerror: %s' % exc))
    mobile.goto(BASE + '/static/app/mobile.html', wait_until='domcontentloaded', timeout=45000)
    mobile.wait_for_selector('#pairView', timeout=15000)
    check('手机端先出配对页', mobile.locator('#pairView').is_visible())
    check('对话视图默认隐藏', mobile.locator('#chatView').is_hidden())
    mobile.fill('#pairCodeInput', '000000')
    mobile.fill('#pairNameInput', 'UI 手机浏览器')
    mobile.click('#pairSubmit')
    mobile.wait_for_timeout(900)
    check('错码给出提示', mobile.locator('#pairError').is_visible(), mobile.locator('#pairError').inner_text())

    fresh = new_code()
    mobile.fill('#pairCodeInput', fresh)
    mobile.click('#pairSubmit')
    mobile.wait_for_timeout(1500)
    check('配对成功后进对话视图', mobile.locator('#chatView').is_visible())
    check('顶栏显示设备名', 'UI 手机浏览器' in mobile.locator('#deviceLabel').inner_text(),
          mobile.locator('#deviceLabel').inner_text())
    check('令牌写进 cookie', 'xy_auth_token=dev_' in (mobile.context.cookies() and
          '; '.join('%s=%s' % (c['name'], c['value']) for c in mobile.context.cookies())))
    mobile.screenshot(path=str(OUT / 'mobile-pair.png'))

    # —— 手机端：会话与发送（SSE 用桩）
    mobile.evaluate("""() => {
        const real = window.fetch;
        window.fetch = async (url, options = {}) => {
            const text = String(url);
            if (text.includes('/api/conversations?')) {
                return { ok: true, status: 200, json: async () => ({ conversations: [
                    {id: 'c1', title: '周末计划', updated_at: '2026-12-03 12:00'}
                ]}) };
            }
            if (text.includes('/api/conversations/c1')) {
                return { ok: true, status: 200, json: async () => ({ conversation: {id: 'c1', messages: [
                    {role: 'user', content: '周六去哪'},
                    {role: 'assistant', content: '去山里走走'}
                ]}}) };
            }
            if (text.includes('/api/chat/stream')) {
                const body = new ReadableStream({
                    start(controller) {
                        const enc = new TextEncoder();
                        controller.enqueue(enc.encode('data: {"type":"delta","delta":"好"}\\n\\n'));
                        controller.enqueue(enc.encode('data: {"type":"delta","delta":"的，走起"}\\n\\n'));
                        controller.enqueue(enc.encode('data: {"type":"done","conversation":{"id":"c1"}}\\n\\n'));
                        controller.close();
                    }
                });
                return { ok: true, status: 200, body };
            }
            return real(url, options);
        };
    }""")
    mobile.evaluate("window.MobileApp.loadConversations()")
    mobile.wait_for_timeout(600)
    mobile.click('#convBtn')
    mobile.wait_for_timeout(600)
    check('会话抽屉列出对话', mobile.locator('.conv', has_text='周末计划').count() == 1)
    mobile.locator('.conv', has_text='周末计划').click()
    mobile.wait_for_timeout(900)
    check('正文渲染两条消息', mobile.locator('#thread .bubble').count() == 2,
          'count=%d' % mobile.locator('#thread .bubble').count())
    mobile.fill('#promptInput', '那午饭吃啥')
    mobile.click('#sendBtn')
    mobile.wait_for_timeout(1200)
    bubbles = mobile.locator('#thread .bubble')
    check('发送后多出两条气泡', bubbles.count() == 4, 'count=%d' % bubbles.count())
    check('逐字流式写入回复', '好的，走起' in bubbles.last.inner_text(), bubbles.last.inner_text())
    mobile.screenshot(path=str(OUT / 'mobile-chat.png'))
    check('手机端没有前端报错', not mobile_errors, '; '.join(mobile_errors[:3]))

    # —— 吊销后立刻失效
    if device_id:
        requests.delete(BASE + '/api/devices/' + device_id, headers=HEADERS, timeout=10)
        after = requests.get(BASE + '/api/conversations?limit=1', timeout=10,
                             headers={'Cookie': 'xy_auth_token=' + device_token})
        check('吊销后设备令牌 401', after.status_code == 401, str(after.status_code))

    # —— 对话页顶栏入口
    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2600)
    check('对话页顶栏有手机配对入口', page.locator('#chatTopbar #pairBtn').count() == 1)
    check('电脑端没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

# 收尾
for item in (requests.get(BASE + '/api/devices', headers=HEADERS, timeout=10).json().get('devices') or []):
    if item.get('name', '').startswith('UI'):
        requests.delete(BASE + '/api/devices/' + item['id'], headers=HEADERS, timeout=10)

print('----')
print('FAILED: %d' % len(problems))
for item in problems:
    print(' - ' + item)
