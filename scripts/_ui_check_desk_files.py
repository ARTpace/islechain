"""真实浏览器验收：对话页「工作区文件」抽屉（树 / 只读查看器 / 分页 / 变更监听）。"""

import json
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


ROOT = 'H:\\AI-Tools\\islechain'


def listing(path):
    if path in ('.', ''):
        return {'path': '.', 'dirs': [
            {'path': 'docs', 'name': 'docs', 'type': 'dir'},
            {'path': 'static', 'name': 'static', 'type': 'dir'},
        ], 'files': [
            {'path': 'README.md', 'name': 'README.md', 'type': 'file', 'size': 2048, 'mtime': 1000},
        ]}
    if path == 'docs':
        return {'path': 'docs', 'dirs': [], 'files': [
            {'path': 'docs/spec.md', 'name': 'spec.md', 'type': 'file', 'size': 512, 'mtime': 2000},
        ]}
    return {'path': path, 'dirs': [], 'files': []}


LINES = ['第 %d 行内容' % index for index in range(1, 801)]
state = {'mtimes': {'README.md': 1000, 'docs/spec.md': 2000}, 'listing_calls': 0}


def text_payload(path, offset, limit):
    start = int(offset or 0)
    chunk = LINES[start:start + int(limit or 400)]
    body = '\n'.join('%6d\t%s' % (start + index + 1, line) for index, line in enumerate(chunk))
    return {'path': path, 'total_lines': len(LINES), 'offset': start, 'returned': len(chunk), 'text': body}


def handle(route):
    from urllib.parse import urlparse, parse_qs
    url = urlparse(route.request.url)
    query = parse_qs(url.query)
    if url.path.endswith('/workspace/list'):
        state['listing_calls'] += 1
        path = (query.get('path') or ['.'])[0]
        data = listing(path)
        for item in data['files']:
            item['mtime'] = state['mtimes'].get(item['path'], item['mtime'])
        body = json.dumps(data)
    else:
        path = (query.get('path') or [''])[0]
        body = json.dumps(text_payload(path, (query.get('offset') or ['0'])[0], (query.get('limit') or ['400'])[0]))
    route.fulfill(status=200, content_type='application/json', body=body)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    context.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    context.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    context.route('**/api/packs/workspace/**', handle)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append('pageerror: %s' % exc))

    page.goto(BASE + '/static/app/generation-workspace.html?chat=1', wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(2500)

    entry = page.locator('#deskFilesBtn')
    check('顶栏有工作区文件入口', entry.count() == 1)
    check('未打开时抽屉隐藏', page.locator('#deskDrawer').is_hidden())

    entry.click()
    page.wait_for_selector('#deskDrawer:not([hidden])', timeout=8000)
    page.wait_for_timeout(500)
    drawer = page.locator('#deskDrawer')
    rows = drawer.locator('.df-row')
    check('抽屉打开并列出目录与文件', rows.count() == 3, 'rows=%d' % rows.count())
    check('目录排在文件前面', drawer.locator('.df-row[data-df-kind="dir"]').count() == 2
          and drawer.locator('.df-row[data-df-kind="file"]').count() == 1)
    page.screenshot(path=str(OUT / 'desk-files-tree.png'))

    # 进子目录
    drawer.locator('.df-row[data-df-kind="dir"]', has_text='docs').click()
    page.wait_for_timeout(500)
    check('可以进入子目录', drawer.locator('.df-row[data-df-path="docs/spec.md"]').count() == 1)
    check('子目录有「上一层」', drawer.locator('.df-row.is-up').count() == 1)

    # 打开文件
    drawer.locator('.df-row[data-df-path="docs/spec.md"]').click()
    page.wait_for_timeout(600)
    code = drawer.locator('[data-df-code]').inner_text()
    check('只读查看器显示带行号的内容', '     1\t第 1 行内容' in code, code[:40])
    check('头部显示文件名与行数', 'docs/spec.md' in drawer.locator('[data-df-name]').inner_text()
          and '800 行' in drawer.locator('[data-df-meta]').inner_text(),
          drawer.locator('[data-df-meta]').inner_text())
    check('还有更多时分页按钮可见', drawer.locator('[data-df-more]').is_visible())
    page.screenshot(path=str(OUT / 'desk-files-view.png'))

    # 加载更多
    drawer.locator('[data-df-more]').click()
    page.wait_for_timeout(600)
    meta = drawer.locator('[data-df-meta]').inner_text()
    check('加载更多追加了下一段', '已显示 800 行' in meta and drawer.locator('[data-df-more]').is_hidden(), meta)
    check('追加后正文里有两段内容', '第 401 行内容' in drawer.locator('[data-df-code]').inner_text())

    # 变更监听：把打开文件的 mtime 改掉，等一轮轮询
    before = state['listing_calls']
    state['mtimes']['docs/spec.md'] = 9999
    state['mtimes']['README.md'] = 7777
    page.wait_for_timeout(5200)
    check('监听在后台轮询目录', state['listing_calls'] > before, 'calls=%d→%d' % (before, state['listing_calls']))
    check('打开的文件被改后给重载提示', drawer.locator('[data-df-update]').is_visible())

    drawer.locator('[data-df-reload-file]').click()
    page.wait_for_timeout(600)
    check('重载提示会收起', drawer.locator('[data-df-update]').is_hidden())

    # Esc 关闭
    page.keyboard.press('Escape')
    page.wait_for_timeout(300)
    check('Esc 关闭抽屉', drawer.is_hidden())

    check('没有前端报错', not errors, '; '.join(errors[:3]))
    browser.close()

print('\n结果：', '全部通过' if not problems else ('失败 %d 项' % len(problems)))
for item in problems:
    print(' -', item)
