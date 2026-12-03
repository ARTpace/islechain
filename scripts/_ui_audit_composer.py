"""审计对话生图页的按钮/卡片布局：枚举可视控件、检测重叠与溢出，并出多宽度截图。"""

import json
import pathlib

from playwright.sync_api import sync_playwright

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
BASE = 'http://127.0.0.1:7000'
URL = BASE + '/static/app/generation-workspace.html?chat=1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-audit')
OUT.mkdir(parents=True, exist_ok=True)

COLLECT = """() => {
  const sel = 'button, [role="button"], a[href], input[type="range"], .chip, .pill';
  const nodes = [...document.querySelectorAll(sel)];
  const out = [];
  for (const el of nodes) {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (r.width < 2 || r.height < 2) continue;
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
    if (r.bottom < 0 || r.top > innerHeight) continue;
    const label = (el.innerText || el.getAttribute('aria-label') || el.id || el.className || '').trim().replace(/\\s+/g, ' ').slice(0, 22);
    out.push({
      id: el.id || '',
      cls: (el.className || '').toString().slice(0, 40),
      role: el.tagName.toLowerCase(),
      label,
      x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
      inHeader: !!el.closest('header'),
      inComposer: !!el.closest('#generationComposer'),
      inDock: !!el.closest('#composerDock, #chatDock'),
      fixed: cs.position === 'fixed' || cs.position === 'absolute',
    });
  }
  return {
    items: out,
    hosts: ['#chatRunCardsHost', '#chatTodosHost', '#pluginWidgetSlot', '#deskControlBar', '#generationComposer', '.prompt-row', 'header.topbar, header']
      .map(s => {
        const el = document.querySelector(s);
        if (!el) return {sel: s, missing: true};
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        return {sel: s, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
                display: cs.display, hidden: el.hidden, vis: cs.visibility, kids: el.children.length};
      }),
  };
}"""


def overlaps(a, b):
    ox = min(a['x'] + a['w'], b['x'] + b['w']) - max(a['x'], b['x'])
    oy = min(a['y'] + a['h'], b['y'] + b['h']) - max(a['y'], b['y'])
    if ox > 3 and oy > 3:
        return ox * oy
    return 0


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
        page.wait_for_timeout(2500)
        data = page.evaluate(COLLECT)
        items = data['items']

        pairs = []
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                area = overlaps(a, b)
                if area > 24:
                    pairs.append((area, a, b))

        overflow = [it for it in items if it['x'] < -1 or it['x'] + it['w'] > width + 1]
        page.screenshot(path=str(OUT / f'composer-{label}.png'), clip=None)
        page.locator('#generationComposer').screenshot(path=str(OUT / f'composer-{label}-dock.png'))
        browser.close()

    print(f'\n===== {label} {width}x{height} =====')
    print(f'对话框内按钮 {sum(1 for i in items if i["inComposer"])} 个 / 顶栏 {sum(1 for i in items if i["inHeader"])} 个 / 合计可视 {len(items)}')
    for h in data['hosts']:
        print('  host', h)
    print(f'-- 重叠 {len(pairs)} 处 --')
    for area, a, b in sorted(pairs, key=lambda x: -x[0])[:14]:
        print(f'  {area:5d}px²  [{a["label"]}|{a["x"]},{a["y"]},{a["w"]}x{a["h"]}]  ×  [{b["label"]}|{b["x"]},{b["y"]},{b["w"]}x{b["h"]}]')
    print(f'-- 溢出视口 {len(overflow)} 个 --')
    for it in overflow[:12]:
        print(f'  {it["label"]} x={it["x"]} w={it["w"]}')
    if errors:
        print('-- 页面错误 --')
        for e in errors[:5]:
            print(' ', e)
    (OUT / f'report-{label}.json').write_text(json.dumps({'width': width, 'items': items, 'hosts': data['hosts']}, ensure_ascii=False, indent=1), encoding='utf-8')


for width, height, label in [(1440, 950, 'wide'), (1180, 900, 'mid'), (1024, 820, 'narrow'), (820, 900, 'small')]:
    run(width, height, label)
