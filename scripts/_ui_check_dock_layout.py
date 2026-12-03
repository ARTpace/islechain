"""验收：对话页 dock 布局（输入框永不被卡片顶出屏幕）+ 顶栏「更多」收纳。

覆盖：1440×950 / 1180×900 / 1024×820 / 820×900 四个宽度，值都是真实布局量出来的。
"""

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
    {name:'desktop_screenshot', status:'completed', seconds:1.6, at:Date.now()-5000},
    {name:'web_fetch', status:'failed', seconds:2.2, at:Date.now()-3000}
  ]));
  localStorage.setItem('xy_chat_run:demo', JSON.stringify({elapsedMs: 18400, steps: 3, at: Date.now()}));
  window.ChatRunCards.switchTo('demo');
  window.ChatTodos.apply([
    {text:'梳理需求', status:'completed'},
    {text:'写后端接口', status:'in_progress'},
    {text:'补前端卡片', status:'pending'}
  ]);
  const host = document.getElementById('pluginWidgetSlot');
  host.hidden = false;
  host.innerHTML = '<section class="pw-card"><div class="pw-head"><span class="pw-title">素材工作台</span>'
    + '<span class="pw-badge">插件</span></div><div class="pw-body"><p class="pw-text">占位</p></div></section>';
  const desk = document.getElementById('deskControlBtn');
  if (desk && desk.getAttribute('aria-pressed') !== 'true') desk.click();
  window.ChatAskForm.open({id:'demo-form', title:'补齐参数',
    fields:[{key:'style', label:'风格', type:'text', placeholder:'如 写实'}]});
}"""

MEASURE = """() => {
  const box = s => { const el = document.querySelector(s); if (!el) return null;
    const r = el.getBoundingClientRect();
    return {x: r.x, y: r.y, w: r.width, h: r.height, bottom: r.bottom, right: r.right,
            hidden: getComputedStyle(el).display === 'none'}; };
  const top = document.getElementById('chatTopbar');
  const panel = document.getElementById('chatTopbarMorePanel');
  const direct = [...top.children].filter(e => e.getBoundingClientRect().width > 1 && !e.hidden);
  const cards = ['#pluginWidgetSlot .pw-card', '#chatRunCardsHost .crc-card', '#chatTodosHost .ct-card']
    .map(box).filter(Boolean);
  return {
    vh: innerHeight, vw: innerWidth,
    composer: box('#generationComposer'), dock: box('#composerDock'), stack: box('#composerDockStack'),
    stackScroll: (() => { const s = document.getElementById('composerDockStack');
      return s ? {scroll: s.scrollHeight, client: s.clientHeight, overflowY: getComputedStyle(s).overflowY} : null; })(),
    cards,
    topbarControls: direct.map(e => (e.id || e.className || e.tagName).toString().slice(0, 24)),
    moreBtn: box('#chatTopbarMoreBtn'),
    panelRows: panel ? panel.querySelectorAll('.ctm-row').length : 0,
    panelInsideTopbar: !!(panel && panel.closest('#chatTopbar')),
    movedInTopbar: ['notifyBtn','scheduleBtn','usageBtn','channelsBtn','pairBtn','chatContextBtn','chatUndoBtn','pluginBtn']
      .filter(id => { const el = document.getElementById(id); return el && !el.closest('.ctm-row'); }),
    askRow: box('#chatThread .caf-row'), askCard: box('#chatThread .caf-card'),
    thread: box('#chatThread'),
  };
}"""


def overlaps(a, b):
    ox = min(a['right'], b['right']) - max(a['x'], b['x'])
    oy = min(a['bottom'], b['bottom']) - max(a['y'], b['y'])
    return ox > 3 and oy > 3


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for width, height, label in [(1440, 950, 'wide'), (1180, 900, 'mid'), (1024, 820, 'narrow'), (820, 900, 'small')]:
        ctx = browser.new_context(viewport={'width': width, 'height': height}, locale='zh-CN')
        ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
        ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(URL, wait_until='domcontentloaded', timeout=45000)
        page.wait_for_selector('#prompt', timeout=20000)
        page.wait_for_timeout(2200)
        page.evaluate(INJECT)
        page.wait_for_timeout(500)
        m = page.evaluate(MEASURE)
        tag = f'[{label} {width}x{height}] '

        composer = m['composer']
        check(tag + '输入框完整在视口内', composer and composer['y'] >= 0 and composer['bottom'] <= m['vh'] + 1,
              'y=%s bottom=%s vh=%s' % (composer and round(composer['y']), composer and round(composer['bottom']), m['vh']))
        check(tag + '输入框在 dock 末尾', m['dock'] and m['composer']['y'] + m['composer']['h'] <= m['dock']['bottom'] + 2)
        stack = m['stackScroll']
        check(tag + '卡片区可滚且高度受限', bool(stack) and stack['overflowY'] == 'auto' and stack['client'] <= height * 0.32 + 2,
              str(stack))
        cards = m['cards']
        clash = [(i, j) for i in range(len(cards)) for j in range(i + 1, len(cards)) if overlaps(cards[i], cards[j])]
        check(tag + '卡片之间零重叠', not clash, str(clash))
        widths = {round(c['w']) for c in cards}
        check(tag + '卡片同宽（不再参差）', len(widths) <= 1, str(widths))

        check(tag + '顶栏常驻控件不超过 8 个', len(m['topbarControls']) <= 8,
              '%s 个: %s' % (len(m['topbarControls']), m['topbarControls']))
        check(tag + '更多入口在顶栏', bool(m['moreBtn']))
        check(tag + '更多面板挂在顶栏内', m['panelInsideTopbar'])
        check(tag + '更多面板收了 8 项', m['panelRows'] == 8, str(m['panelRows']))
        check(tag + '次要按钮已不在顶栏平铺', not m['movedInTopbar'], str(m['movedInTopbar']))
        check(tag + '追问卡在消息流里且不超宽',
              m['askCard'] and m['thread'] and m['askCard']['right'] <= m['thread']['right'] + 1
              and m['askCard']['bottom'] <= m['vh'],
              str(m['askCard']))

        page.evaluate("() => document.getElementById('chatTopbarMoreBtn').click()")
        page.wait_for_timeout(300)
        opened = page.evaluate("() => { const p = document.getElementById('chatTopbarMorePanel');"
                              " const r = p.getBoundingClientRect(); return {hidden: p.hidden, top: r.top,"
                              " right: r.right, bottom: r.bottom, w: r.width}; }")
        check(tag + '更多面板能打开且在视口内',
              not opened['hidden'] and opened['top'] >= 0 and opened['right'] <= width + 1
              and opened['bottom'] <= height + 1, str(opened))
        page.screenshot(path=str(OUT / f'dock-{label}.png'))
        page.evaluate("() => document.getElementById('chatTopbarMoreBtn').click()")
        page.wait_for_timeout(200)
        check(tag + '再点一次可收起', page.evaluate("() => document.getElementById('chatTopbarMorePanel').hidden"))

        if errors:
            check(tag + '无页面报错', False, str(errors[:3]))
        else:
            check(tag + '无页面报错', True)
        ctx.close()
    browser.close()

print('\n' + ('全部通过' if not problems else 'FAILED %d:' % len(problems)))
for item in problems:
    print(' - ' + item)
