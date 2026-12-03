"""真实浏览器验收：对话页结构化追问表单（渲染 / 必填校验 / 提交 / 失效）。"""

import pathlib

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

FORM = {
    'id': 'ui-check-ask',
    'session': 'ui-check',
    'title': '出图前确认风格',
    'note': '选好我就直接出',
    'fields': [
        {'key': 'style', 'label': '风格', 'type': 'select', 'options': ['国风', '赛博'], 'required': True},
        {'key': 'count', 'label': '张数', 'type': 'text', 'required': True},
        {'key': 'extras', 'label': '附加', 'type': 'multi', 'options': ['加水印', '去背景'], 'required': False},
        {'key': 'ok', 'label': '可以开始', 'type': 'confirm', 'required': True},
    ],
}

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
    posted = {}

    def handle_ask(route):
        posted.update(route.request.post_data_json or {})
        route.fulfill(status=200, content_type='application/json', body='{"ok":true}')

    page.route('**/api/chat/ask/**', handle_ask)

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2500)

    page.evaluate('(form) => window.ChatAskForm.open(form)', FORM)
    page.wait_for_timeout(400)
    card = page.locator('.caf-row[data-caf-form="ui-check-ask"] .caf-card')
    check('表单卡已渲染', card.count() == 1)
    check('标题与说明正确', '出图前确认风格' in card.locator('.caf-title').inner_text()
          and '选好我就直接出' in card.locator('.caf-note').inner_text())
    check('四种字段都渲染', card.locator('.caf-field').count() == 4,
          'count=%d' % card.locator('.caf-field').count())
    check('必填标记出现 3 处', card.locator('.caf-req').count() == 3,
          'count=%d' % card.locator('.caf-req').count())
    page.screenshot(path=str(OUT / 'chat-ask-form.png'))

    # —— 必填校验
    card.locator('[data-caf-submit]').click()
    page.wait_for_timeout(300)
    error_text = card.locator('[data-caf-error]').inner_text()
    check('空提交被拦下并提示缺失字段', '风格' in error_text and '张数' in error_text, error_text)
    check('空提交不发请求', not posted)

    # —— 填完再提交
    card.locator('select[data-caf-key="style"]').select_option('国风')
    card.locator('input[data-caf-key="count"]').fill('2')
    card.locator('input[data-caf-key="extras"]').first.check()
    card.locator('input[data-caf-key="ok"][value="是"]').check()
    card.locator('[data-caf-submit]').click()
    page.wait_for_timeout(500)
    answers = posted.get('answers') or {}
    check('提交带上全部答案', answers.get('style') == '国风' and answers.get('count') == '2'
          and answers.get('extras') == ['加水印'] and answers.get('ok') == '是', str(answers))
    check('提交后冻结成已提交', card.locator('[data-caf-status]').inner_text().startswith('已提交'))
    check('冻结后按钮不可再点', card.locator('[data-caf-submit]').is_disabled())
    page.screenshot(path=str(OUT / 'chat-ask-form-done.png'))

    # —— 本轮结束：未提交的表标失效
    page.evaluate('(form) => window.ChatAskForm.open({...form, id: "ui-check-ask-2"})', FORM)
    page.wait_for_timeout(300)
    page.evaluate('window.ChatAskForm.expire()')
    page.wait_for_timeout(200)
    second = page.locator('.caf-row[data-caf-form="ui-check-ask-2"] .caf-card')
    check('未提交的表标记为已结束', second.locator('.caf-badge').inner_text() == '已结束')
    check('失效后按钮禁用', second.locator('[data-caf-submit]').is_disabled())

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
