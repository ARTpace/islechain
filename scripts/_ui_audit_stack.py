"""复现对话页卡片叠加：注入状态/活动/待办/追问/桌面警示条，量重叠并截图。"""

import json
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
    {name:'fs_read', status:'completed', seconds:0.2, at:Date.now()-7000},
    {name:'desktop_screenshot', status:'completed', seconds:1.6, at:Date.now()-5000},
    {name:'web_fetch', status:'failed', seconds:2.2, at:Date.now()-3000},
    {name:'image_generate', status:'running', seconds:0, at:Date.now()}
  ]));
  localStorage.setItem('xy_chat_run:demo', JSON.stringify({elapsedMs: 18400, steps: 5, at: Date.now()}));
  window.ChatRunCards.switchTo('demo');
  window.ChatTodos.apply([
    {text:'梳理需求', status:'completed'},
    {text:'写后端接口', status:'in_progress'},
    {text:'补前端卡片', status:'pending'},
    {text:'跑测试', status:'pending'}
  ]);
  window.ChatAskForm.open({id:'demo-form', title:'补齐生成参数', note:'选好下面两项我就继续。',
    fields:[{key:'style', label:'风格', type:'select', options:['写实','插画']},
            {key:'size', label:'尺寸', type:'text', placeholder:'如 1024x1024'}]});
  const host = document.getElementById('pluginWidgetSlot');
  if (host) {
    host.hidden = false;
    host.innerHTML = `<section class="pw-card"><div class="pw-head"><span class="pw-title">素材工作台</span>
      <span class="pw-badge">插件</span></div><div class="pw-body"><p class="pw-text">占位：插件面板内容</p>
      <button type="button" class="pw-btn">打开面板</button></div></section>`;
  }
  const desk = document.getElementById('deskControlBtn');
  if (desk && desk.getAttribute('aria-pressed') !== 'true') desk.click();
  return true;
}"""

MEASURE = """() => {
  const rect = el => { const r = el.getBoundingClientRect(); return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)}; };
  const hosts = ['#pluginWidgetSlot','#chatRunCardsHost','#chatTodosHost','#deskControlBar','#generationComposer','header'];
  const rows = hosts.map(s => { const el=document.querySelector(s); if(!el) return {sel:s,missing:true};
    const r = rect(el); return {sel:s, ...r, hidden: el.hidden, display: getComputedStyle(el).display, scrollH: el.scrollHeight, clientH: el.clientHeight}; });
  const buttons = [...document.querySelectorAll('#generationComposer .prompt-row button, #generationComposer .control-bar button')]
    .filter(b => b.getBoundingClientRect().width > 2)
    .map(b => ({label:(b.innerText||b.getAttribute('title')||b.id||'').trim().slice(0,18), ...rect(b)}));
  const header  = document.querySelector('#chatTopbar');
  const hbtns = [...header.querySelectorAll('button, select, .chat-model-pick')].map(b => ({label:(b.innerText||b.getAttribute('aria-label')||b.title||b.id||'').trim().slice(0,14), ...rect(b)}));
  return {hosts: rows, buttons, hbtns, header: rect(header), docH: document.documentElement.scrollHeight, vh: innerHeight};
}"""


def overlaps(a, b):
    ox = min(a['x'] + a['w'], b['x'] + b['w']) - max(a['x'], b['x'])
    oy = min(a['y'] + a['h'], b['y'] + b['h']) - max(a['y'], b['y'])
    return ox * oy if ox > 2 and oy > 2 else 0


def run(width, height, label):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={'width': width, 'height': height}, locale='zh-CN')
        ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(URL, wait_until='domcontentloaded', timeout=45000)
        page.wait_for_selector('#prompt', timeout=20000)
        page.wait_for_timeout(2200)
        page.evaluate(INJECT)
        page.wait_for_timeout(700)
        data = page.evaluate(MEASURE)
        page.screenshot(path=str(OUT / f'stack-{label}.png'))
        more = page.locator('#chatTopbarMoreBtn')
        if more.count():
            more.click()
            page.wait_for_timeout(320)
            page.screenshot(path=str(OUT / f'more-{label}.png'))
            page.keyboard.press('Escape')

        combos = []
        groups = {'composer': data['buttons'], 'header': data['hbtns']}
        for gname, items in groups.items():
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    area = overlaps(items[i], items[j])
                    if area > 20:
                        combos.append((gname, area, items[i], items[j]))

        print(f'\n===== {label} {width}x{height} =====')
        for h in data['hosts']:
            if h.get('missing'):
                print('  MISSING', h['sel']); continue
            print(f"  {h['sel']:<22} y={h['y']:>4} h={h['h']:>4} hidden={h['hidden']} scroll={h['scrollH']}/{h['clientH']}")
        print(f"  顶栏 {data['header']['h']}px 高，卡片区合计占用 {sum(h['h'] for h in data['hosts'] if h.get('sel') in ('#pluginWidgetSlot','#chatRunCardsHost','#chatTodosHost','#deskControlBar'))}px；视口 {data['vh']}，文档 {data['docH']}")
        print(f"-- 同类控件重叠 {len(combos)} 处 --")
        for gname, area, a, b in sorted(combos, key=lambda x: -x[1])[:12]:
            print(f"  [{gname}] {area}px² {a['label']}({a['x']},{a['y']},{a['w']}x{a['h']}) × {b['label']}({b['x']},{b['y']},{b['w']}x{b['h']})")
        print(f"  输入区按钮 {len(data['buttons'])} 个；顶栏控件 {len(data['hbtns'])} 个")
        if errors:
            print('  pageerror:', errors[:3])
        browser.close()
    (OUT / f'stack-{label}.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


for width, height, label in [(1440, 950, 'wide'), (1180, 900, 'mid'), (1024, 820, 'narrow'), (820, 900, 'small')]:
    run(width, height, label)

