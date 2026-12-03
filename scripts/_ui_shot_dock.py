"""截图：顶栏「更多」弹层打开态 + 卡片堆叠（含待办），用于人工验收。"""

import pathlib

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
URL = BASE + '/static/app/generation-workspace.html?chat=1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-audit')
OUT.mkdir(parents=True, exist_ok=True)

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
    + '<span class="pw-badge">插件</span></div><div class="pw-body"><p class="pw-text">占位：插件面板内容</p>'
    + '<button type="button" class="pw-btn">打开面板</button></div></section>';
  const desk = document.getElementById('deskControlBtn');
  if (desk && desk.getAttribute('aria-pressed') !== 'true') desk.click();
}"""

MEASURE = """() => {
  const r = s => { const el = document.querySelector(s); if (!el) return null;
    const b = el.getBoundingClientRect(); return {y: Math.round(b.y), h: Math.round(b.height), bottom: Math.round(b.bottom)}; };
  const vis = [...document.querySelectorAll('#chatTopbar > *')].filter(e => e.getBoundingClientRect().width > 1).length;
  return {composer: r('#generationComposer'), dock: r('#composerDock'), stack: r('#composerDockStack'),
          header: r('header'), topbarVisible: vis, vh: innerHeight,
          moreRows: document.querySelectorAll('#chatTopbarMorePanel .ctm-row').length};
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for width, height, label in [(1440, 950, 'wide'), (1024, 820, 'narrow')]:
        ctx = browser.new_context(viewport={'width': width, 'height': height})
        ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1', '1'); } catch (e) {}")
        ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(URL, wait_until='domcontentloaded', timeout=45000)
        page.wait_for_selector('#prompt', timeout=20000)
        page.wait_for_timeout(2200)
        page.evaluate(INJECT)
        page.wait_for_timeout(600)
        print(label, page.evaluate(MEASURE))
        page.screenshot(path=str(OUT / f'dock-{label}.png'))
        page.locator('#chatTopbarMoreBtn').dispatch_event('click')
        page.wait_for_timeout(350)
        print(label, 'panel open:', page.evaluate("() => !document.getElementById('chatTopbarMorePanel').hidden"))
        page.screenshot(path=str(OUT / f'more-{label}.png'), clip={'x': width - 420, 'y': 0, 'width': 420, 'height': 520})
        if errors:
            print('errors', errors[:3])
        ctx.close()
    browser.close()
