"""浏览器验收：+ 菜单「添加文件」→ 多格式上传 → chip → 发消息带 documents。"""
import io
import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/app/generation-workspace.html?chat=1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
FIX = pathlib.Path(r'H:\AI-Tools\islechain\.cache\attach-fixtures')
OUT.mkdir(parents=True, exist_ok=True)
FIX.mkdir(parents=True, exist_ok=True)

problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


# ── 素材 ──
from docx import Document
from PIL import Image

doc = Document()
doc.add_paragraph('季度复盘：营收 1.2 亿，同比 +18%。')
(Document).__name__
doc.save(FIX / '复盘.docx')
Image.new('RGB', (1800, 1200), (40, 140, 220)).save(FIX / '示例图.png')
(FIX / '说明.md').write_text('# 标题\n一、这是 markdown 内容', encoding='utf-8')

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#prompt', timeout=20000)
    page.wait_for_timeout(6500)  # 等画廊扫描等重请求跑完，否则上传会排在服务端队列后面

    check('模块已加载', page.evaluate("() => !!window.ChatAttachments"))
    accept = page.get_attribute('#chatAttachInput', 'accept') or ''
    check('accept 覆盖文档格式', all(x in accept for x in ['.pdf', '.docx', '.xlsx', '.pptx', '.md']), accept[:80])

    # + 菜单里的行已改名
    page.locator('#composerMoreBtn').click()
    page.wait_for_timeout(300)
    row_text = page.locator('#composerMorePanel .ccm-row[data-ccm-for="refImageBtn"]').inner_text()
    check('菜单行改名为「添加文件」', '添加文件' in row_text and 'PDF' in row_text, row_text.replace('\n', ' '))
    page.keyboard.press('Escape')

    # 先打字再塞文件：Playwright 的 fill 会重写 contenteditable，把已插入的 chip 一起抹掉
    page.click('#prompt')
    page.keyboard.type('帮我总结一下')

    # 直接塞文件（等价于点选择器选文件）
    page.set_input_files('#chatAttachInput', [str(FIX / '复盘.docx'), str(FIX / '说明.md'), str(FIX / '示例图.png')])
    for _ in range(25):
        page.wait_for_timeout(1000)
        if not page.evaluate('() => window.ChatAttachments.busy()'):
            break

    docs = page.evaluate("() => window.ChatAttachments.docs().map(d => ({name:d.name, chars:d.chars, meta:d.meta}))")
    check('两个文档进了附件列表', len(docs) == 2, docs)
    check('docx 抽到正文', any('复盘' in (d['name'] or '') and d['chars'] > 3 for d in docs), docs)
    check('md 抽到正文', any((d['name'] or '').endswith('.md') for d in docs), docs)

    bar = page.locator('#chatDocBar')
    check('文档 chip 栏可见', bar.is_visible())
    check('chip 数量为 2', page.locator('#chatDocBar .chat-doc').count() == 2)
    check('图片走了参考图链路', page.locator('#chatRefPreview .ref-thumb, #refImagePreview .ref-thumb').count() >= 1)
    page.screenshot(path=str(OUT / 'chat-attachments-bar.png'))

    # 拦截请求，看 payload 有没有 documents
    page.evaluate("""() => {
        window.__payload = null;
        const original = window.ChatSession.request;
        window.ChatSession.request = async (opts) => {
            window.__payload = JSON.parse(JSON.stringify(opts.payload || {}));
            throw new Error('UI-ATTACH');
        };
    }""")
    page.locator('#mainGenBtn').click()
    page.wait_for_timeout(1500)
    payload = page.evaluate("() => window.__payload")
    check('请求带 documents', bool(payload) and len(payload.get('documents') or []) == 2,
          [d.get('name') for d in (payload or {}).get('documents', [])] if payload else None)
    check('documents 带正文', bool(payload) and '复盘' in (payload['documents'][0].get('text') or ''))
    check('图片仍在 reference_images', bool(payload) and len(payload.get('reference_images') or []) >= 1)
    page.wait_for_timeout(600)
    check('发送后 chip 栏清空', page.evaluate("() => window.ChatAttachments.docs().length") == 0)
    check('用户气泡里有附件列表', page.locator('#chatThread .chat-row.user .chat-docs .chat-doc').count() >= 1)

    # 移除按钮
    page.set_input_files('#chatAttachInput', [str(FIX / '说明.md')])
    page.wait_for_timeout(2000)
    page.locator('#chatDocBar .chat-doc-x').first.click()
    page.wait_for_timeout(300)
    check('✕ 能移除附件', page.evaluate("() => window.ChatAttachments.docs().length") == 0)

    check('无页面报错', not errors, errors[:3])
    page.screenshot(path=str(OUT / 'chat-attachments-final.png'))
    ctx.close()
    browser.close()

print('\n' + ('全部通过' if not problems else 'FAILED %d' % len(problems)))
for x in problems:
    print(' - ' + x)


