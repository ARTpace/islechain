"""附件解析（core/attachments.py）与上游消息拼装（main.upstream_message_from_record）的单元测试。

只测纯函数，不启服务：图片转码、各文档抽文本、错误分支、正文限流。
"""
import base64
import io

import pytest

import main as app_main
from core import attachments as attachments_core


def _png_bytes(size=(2400, 1600)):
    from PIL import Image

    buf = io.BytesIO()
    Image.new('RGB', size, (30, 130, 210)).save(buf, 'PNG')
    return buf.getvalue()


def _docx_bytes():
    import docx

    doc = docx.Document()
    doc.add_paragraph('季度复盘：营收 1.2 亿。')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = '部门'
    table.cell(0, 1).text = '完成率'
    table.cell(1, 0).text = '华东'
    table.cell(1, 1).text = '92%'
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx_bytes():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = '台账'
    ws.append(['日期', '金额'])
    ws.append(['2026-12-01', 120])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pptx_bytes():
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = '第一页标题'
    slide.placeholders[1].text = '要点一'
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_kind_of():
    assert attachments_core.kind_of('a.PNG') == 'image'
    assert attachments_core.kind_of('a.heic') == 'image'
    assert attachments_core.kind_of('a.pdf') == 'document'
    assert attachments_core.kind_of('a.md') == 'text'
    assert attachments_core.kind_of('a.zip') == 'unknown'


def test_image_downscaled_and_reencoded():
    item = attachments_core.prepare_file('大图.png', _png_bytes())
    assert item['kind'] == 'image'
    assert item['name'].endswith('.jpg')
    assert max(item['width'], item['height']) == 2400  # 原尺寸回传
    assert item['data_url'].startswith('data:image/jpeg;base64,')
    raw = base64.b64decode(item['data_url'].split(',', 1)[1])
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as img:
        assert max(img.size) <= attachments_core.IMAGE_MAX_EDGE


def test_image_alpha_kept_as_png():
    from PIL import Image

    buf = io.BytesIO()
    Image.new('RGBA', (300, 300), (0, 0, 0, 0)).save(buf, 'PNG')
    item = attachments_core.prepare_file('透明.png', buf.getvalue())
    assert item['name'].endswith('.png')
    assert item['data_url'].startswith('data:image/png')


def test_docx_text_and_table():
    item = attachments_core.prepare_file('复盘.docx', _docx_bytes())
    assert item['kind'] == 'document'
    assert '季度复盘' in item['text']
    assert '华东' in item['text']
    assert '表' in item['meta']


def test_xlsx_sheet_text():
    item = attachments_core.prepare_file('台账.xlsx', _xlsx_bytes())
    assert '2026-12-01' in item['text']
    assert '工作表' in item['meta']


def test_pptx_slide_text():
    item = attachments_core.prepare_file('演示.pptx', _pptx_bytes())
    assert '第一页标题' in item['text']
    assert '1 页' in item['meta']


def test_plain_text_and_markdown():
    item = attachments_core.prepare_file('说明.md', '# 标题\n一、内容'.encode())
    assert item['kind'] == 'document'
    assert '一、内容' in item['text']
    assert item['meta'].endswith('字')


def test_csv_meta_counts_rows():
    item = attachments_core.prepare_file('数据.csv', 'a,b\n1,2\n'.encode())
    assert '2 行' in item['meta']


def test_legacy_office_rejected_with_hint():
    item = attachments_core.prepare_file('旧.doc', b'x')
    assert item['kind'] == 'error'
    assert 'docx' in item['error']


def test_svg_rejected():
    item = attachments_core.prepare_file('图.svg', b'<svg></svg>')
    assert item['kind'] == 'error'


def test_unknown_binary_rejected():
    item = attachments_core.prepare_file('x.bin', b'\x00\x01\x02\x03')
    assert item['kind'] == 'error'


def test_unknown_text_falls_back_to_text():
    item = attachments_core.prepare_file('notes.weird', b'hello world')
    assert item['kind'] == 'document'
    assert 'hello' in item['text']


def test_oversize_rejected():
    item = attachments_core.prepare_file('big.txt', b'a' * (attachments_core.MAX_FILE_BYTES + 1))
    assert item['kind'] == 'error'
    assert 'MB' in item['error']


def test_truncate_long_text():
    item = attachments_core.prepare_file('long.md', ('字' * 300000).encode())
    assert item['chars'] <= attachments_core.MAX_TEXT_CHARS
    assert '截断' in item['meta']


def test_upstream_message_includes_docs_and_images():
    record = {
        'role': 'user',
        'content': '看看这个',
        'attachments': [{'url': 'data:image/png;base64,iVBORw0KGgo=', 'name': 'p.png'}],
        'documents': [{'name': 'a.docx', 'text': '正文', 'meta': '2 段'}],
    }
    msg = app_main.upstream_message_from_record(record, full_docs=True, keep_media=True)
    parts = msg['content']
    assert parts[0]['type'] == 'text'
    assert any('a.docx' in p['text'] for p in parts if p['type'] == 'text')
    assert parts[-1]['type'] == 'image_url'


def test_upstream_message_limits_doc_budget():
    record = {
        'role': 'user',
        'content': '很长的附件',
        'documents': [{'name': 'long.txt', 'text': 'X' * 50000, 'meta': ''}],
    }
    parts = app_main.upstream_message_from_record(record, full_docs=True)['content']
    body = ''.join(p['text'] for p in parts[1:])
    assert '已省略' in body
    assert len(body) < 30000


def test_upstream_history_uses_digest_and_skips_media():
    """历史轮次只留附件摘要与图片占位，避免每条旧消息都把全文和图片重发一遍。"""
    record = {
        'role': 'user',
        'content': '看文档',
        'attachments': [{'url': 'data:image/png;base64,iVBORw0KGgo=', 'name': 'p.png'}],
        'documents': [{'name': 'long.txt', 'text': 'X' * 50000, 'meta': ''}],
    }
    parts = app_main.upstream_message_from_record(record)['content']
    assert all(part['type'] == 'text' for part in parts)
    body = ''.join(part['text'] for part in parts)
    assert '历史附件' in body and '共 50000 字' in body
    assert '1 张图' in body
    assert len(body) < 600


def test_upstream_message_plain_text_when_no_attachments():
    msg = app_main.upstream_message_from_record({'role': 'user', 'content': '你好'})
    assert msg == {'role': 'user', 'content': '你好'}
