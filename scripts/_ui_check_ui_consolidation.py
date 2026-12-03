"""验收：输入区「+」收纳、状态卡合并、⌘K 命令面板。"""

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


INJECT = """() => {
  localStorage.setItem('xy_chat_activity:demo', JSON.stringify([
    {name:'fs_list', status:'completed', seconds:0.4, at:Date.now()-9000},
    {name:'web_fetch', status:'failed', seconds:2.2, at:Date.now()-3000}
  ]));
  localStorage.setItem('xy_chat_run:demo', JSON.stringify({elapsedMs: 18400, steps: 2, at: Date.now()}));
  window.ChatRunCards.switchTo('demo');
  window.ChatTodos.apply([{text:'梳理需求', status:'completed'}, {text:'写接口', status:'in_progress'}]);
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for width, height, label in [(1440, 950, 'wide'), (1024, 820, 'narrow')]:
        ctx = browser.new_context(viewport={'width': width, 'height': height}, locale='zh-CN')
        ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
        ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(URL, wait_until='domcontentloaded', timeout=45000)
        page.wait_for_selector('#prompt', timeout=20000)
        page.wait_for_timeout(2400)
        tag = f'[{label}] '

        # —— 输入区「+」
        check(tag + '「+」在输入按钮行首个位置',
              page.evaluate("() => { const r = document.querySelector('#generationComposer .prompt-row');"
                            " return !!r && r.firstElementChild && r.firstElementChild.id === 'composerMoreBtn'; }"))
        check(tag + '提示词 / 参考图 / 桌面控制 已搬进菜单',
              page.evaluate("""() => ['promptPickerBtn','refImageBtn','deskControlBtn']
                .every(id => { const el = document.getElementById(id); return !!el && !!el.closest('#composerMorePanel'); })"""))
        inline = page.evaluate("""() => [...document.querySelectorAll('#generationComposer .prompt-row button')]
            .filter(b => b.getBoundingClientRect().width > 2 && !b.closest('#composerMorePanel')).length""")
        check(tag + '行内按钮不超过 6 个', inline <= 6, '%d 个' % inline)

        page.locator('#composerMoreBtn').click()
        page.wait_for_timeout(300)
        opened = page.evaluate("""() => { const p = document.getElementById('composerMorePanel');
            const r = p.getBoundingClientRect();
            return {hidden: p.hidden, rows: p.querySelectorAll('.ccm-row').length,
                    top: r.top, bottom: r.bottom, vh: innerHeight}; }""")
        check(tag + '菜单打开且在视口内', not opened['hidden'] and opened['top'] >= 0 and opened['bottom'] <= opened['vh'] + 1, str(opened))
        check(tag + '菜单三行', opened['rows'] == 3, str(opened['rows']))
        page.screenshot(path=str(OUT / f'composer-more-{label}.png'))

        # 点行标签能触发原按钮（用桌面控制开关验证：点一下 aria-pressed 应该翻转）
        page.evaluate("() => { window.__mf = 0; const b = document.getElementById('deskControlBtn');"
                      " b.addEventListener('click', () => window.__mf += 1); }")
        before = page.get_attribute('#deskControlBtn', 'aria-pressed')
        page.locator('#composerMorePanel .ccm-row[data-ccm-for="deskControlBtn"] .ccm-label').click()
        page.wait_for_timeout(400)
        check(tag + '点菜单行触发原按钮', page.evaluate("() => window.__mf") == 1)
        check(tag + '桌面控制状态被翻转',
              page.get_attribute('#deskControlBtn', 'aria-pressed') != before,
              '%s -> %s' % (before, page.get_attribute('#deskControlBtn', 'aria-pressed')))
        check(tag + '触发后菜单收起', page.evaluate("() => document.getElementById('composerMorePanel').hidden"))
        page.locator('#deskControlBtn').evaluate("b => b.click()")  # 复位，别让后续截图带警示条
        page.keyboard.press('Escape')

        # —— 状态 + 活动合并成一张卡
        page.evaluate(INJECT)
        page.wait_for_timeout(400)
        cards = page.locator('#chatRunCardsHost .crc-card').count()
        check(tag + '状态与活动只剩一张卡', cards == 1, 'cards=%d' % cards)
        head = page.locator('#chatRunCardsHost .crc-head').first
        head_text = head.inner_text().replace('\n', ' ')
        check(tag + '折叠态一行含状态与步数', '状态' in head_text and '步' in head_text, head_text)
        check(tag + '默认不展开明细', page.locator('#chatRunCardsHost [data-crc-status-body]').is_hidden())
        page.locator('#chatRunCardsHost [data-crc-status-toggle]').click()
        page.wait_for_timeout(250)
        check(tag + '展开后能看到动作列表', page.locator('#chatRunCardsHost .crc-item').first.is_visible())
        page.locator('#chatRunCardsHost [data-crc-status-toggle]').click()
        page.wait_for_timeout(200)

        composer = page.evaluate("() => { const r = document.getElementById('generationComposer').getBoundingClientRect();"
                                 " return {top: r.top, bottom: r.bottom, vh: innerHeight}; }")
        check(tag + '合并后输入框仍完整可见', composer['bottom'] <= composer['vh'] + 1 and composer['top'] >= 0, str(composer))

        # —— ⌘/Ctrl+K 命令面板
        page.keyboard.press('Control+k')
        page.wait_for_timeout(300)
        check(tag + '⌘K 打开命令面板', page.evaluate("() => !document.getElementById('chatPalette').hidden"))
        page.keyboard.type('用量')
        page.wait_for_timeout(300)
        labels = page.locator('#chatPaletteList .cp-label').all_inner_texts()
        check(tag + '搜索命中用量账本', labels and labels[0] == '用量账本', ','.join(labels[:4]))
        page.evaluate("() => { window.__usage = 0; document.getElementById('usageBtn').addEventListener('click', () => window.__usage += 1); }")
        page.keyboard.press('Enter')
        page.wait_for_timeout(500)
        check(tag + '回车执行命令', page.evaluate("() => window.__usage") == 1)
        check(tag + '执行后面板关闭', page.evaluate("() => document.getElementById('chatPalette').hidden"))

        page.keyboard.press('Control+k')
        page.wait_for_timeout(200)
        page.keyboard.press('Escape')
        page.wait_for_timeout(200)
        check(tag + 'Esc 收起面板', page.evaluate("() => document.getElementById('chatPalette').hidden"))
        page.screenshot(path=str(OUT / f'palette-{label}.png'))

        check(tag + '无页面报错', not errors, str(errors[:3]))
        ctx.close()
    browser.close()

print('\n' + ('全部通过' if not problems else 'FAILED %d:' % len(problems)))
for item in problems:
    print(' - ' + item)
