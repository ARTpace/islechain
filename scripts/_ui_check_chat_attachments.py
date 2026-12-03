"""端到端验收：多格式附件上传 + 文档进对话 + 上游消息拼装。"""
import io
import json
import os
import sys

import httpx

sys.path.insert(0, r'H:\AI-Tools\islechain')
BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
COOKIE = {'xy_auth_token': TOKEN}
ok = True


def check(name, cond, detail=''):
    global ok
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        ok = False


# ── 造素材 ──
from docx import Document
import openpyxl
from pptx import Presentation
from PIL import Image

d = Document()
d.add_paragraph('季度复盘：营收 1.2 亿，同比 +18%。')
t = d.add_table(rows=2, cols=2)
t.cell(0, 0).text = '部门'; t.cell(0, 1).text = '完成率'
t.cell(1, 0).text = '华东'; t.cell(1, 1).text = '92%'
docx_buf = io.BytesIO(); d.save(docx_buf)

wb = openpyxl.Workbook(); ws = wb.active; ws.title = '台账'
ws.append(['日期', '金额']); ws.append(['2026-12-01', 120])
xlsx_buf = io.BytesIO(); wb.save(xlsx_buf)

prs = Presentation(); s = prs.slides.add_slide(prs.slide_layouts[1])
s.shapes.title.text = '第一页标题'; s.placeholders[1].text = '要点一'
pptx_buf = io.BytesIO(); prs.save(pptx_buf)

png_buf = io.BytesIO(); Image.new('RGB', (2400, 1600), (30, 130, 210)).save(png_buf, 'PNG')

files = [
    ('files', ('复盘.docx', docx_buf.getvalue(), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
    ('files', ('台账.xlsx', xlsx_buf.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')),
    ('files', ('演示.pptx', pptx_buf.getvalue(), 'application/vnd.openxmlformats-officedocument.presentationml.presentation')),
    ('files', ('大图.png', png_buf.getvalue(), 'image/png')),
    ('files', ('说明.md', '# 标题\n一、内容'.encode(), 'text/markdown')),
    ('files', ('旧版.doc', b'not-a-real-doc', 'application/msword')),
]

with httpx.Client(timeout=60) as client:
    r = client.post(BASE + '/api/chat/attachments', files=files, cookies=COOKIE)
    check('上传接口 200', r.status_code == 200, r.status_code)
    items = (r.json() or {}).get('items') or []
    check('返回 6 条', len(items) == 6, len(items))
    by_name = {(i.get('source_name') or i.get('name')): i for i in items}
    docx_item = by_name.get('复盘.docx', {})
    check('docx 抽出正文与表', '季度复盘' in docx_item.get('text', '') and '华东' in docx_item.get('text', ''), docx_item.get('meta'))
    xlsx_item = by_name.get('台账.xlsx', {})
    check('xlsx 抽出表格', '2026-12-01' in xlsx_item.get('text', ''), xlsx_item.get('meta'))
    pptx_item = by_name.get('演示.pptx', {})
    check('pptx 抽出幻灯片文字', '第一页标题' in pptx_item.get('text', ''), pptx_item.get('meta'))
    img_item = by_name.get('大图.jpg', {}) or by_name.get('大图.png', {})
    check('图片转成 data URL 并压到 1568', str(img_item.get('data_url', '')).startswith('data:image/')
          and max(img_item.get('width', 0), img_item.get('height', 0)) == 2400, img_item.get('name'))
    md_item = by_name.get('说明.md', {})
    check('md 按文本处理', '一、内容' in md_item.get('text', ''), md_item.get('meta'))
    doc_item = by_name.get('旧版.doc', {})
    check('旧版 doc 明确报错', doc_item.get('kind') == 'error', doc_item.get('error'))

    # ── 带文档发一轮对话 ──
    payload = {
        'message': '帮我总结这份复盘和台账',
        'mode': 'chat',
        'documents': [
            {'name': docx_item.get('name'), 'text': docx_item.get('text'), 'meta': docx_item.get('meta')},
            {'name': xlsx_item.get('name'), 'text': xlsx_item.get('text'), 'meta': xlsx_item.get('meta')},
        ],
    }
    with client.stream('POST', BASE + '/api/chat/stream', json=payload, cookies=COOKIE) as resp:
        check('对话流 200', resp.status_code == 200, resp.status_code)
        conv_id = ''
        for line in resp.iter_lines():
            if not line or not line.startswith('data:'):
                continue
            try:
                event = json.loads(line[5:].strip())
            except Exception:
                continue
            if event.get('type') == 'meta' and event.get('conversation'):
                conv_id = event['conversation'].get('id') or ''
                break
    check('拿到会话 id', bool(conv_id), conv_id)

    if conv_id:
        r2 = client.get(BASE + '/api/conversations/' + conv_id, cookies=COOKIE)
        data = r2.json() if r2.status_code == 200 else {}
        msgs = ((data.get('conversation') or {}).get('messages')) or []
        user = next((m for m in msgs if m.get('role') == 'user'), {})
        check('用户消息里存了 documents', len(user.get('documents') or []) == 2, len(user.get('documents') or []))
        check('documents 带正文', '季度复盘' in ((user.get('documents') or [{}])[0].get('text') or ''))

# ── 上游拼装：文本 part + 图片 part 都在 ──
import main as _main
rec = {
    'role': 'user', 'content': '看看这个',
    'attachments': [{'url': 'data:image/png;base64,iVBORw0KGgo=', 'name': 'p.png'}],
    'documents': [{'name': 'a.docx', 'text': 'X' * 20000, 'meta': '2 段'}],
}
msg = _main.upstream_message_from_record(rec)
parts = msg['content']
check('上游消息是多段 content', isinstance(parts, list) and len(parts) >= 3, len(parts))
check('文档正文被限流', '已省略' in parts[1]['text'])
check('图片仍在', parts[-1]['type'] == 'image_url')

print('\n' + ('全部通过' if ok else '有失败项'))
