"""附件解析：把用户丢进来的各种格式变成「AI 读得懂」的东西。

两类出口：
- 图片 → 统一转成 JPEG/PNG（长边 ≤1568）的 data URL，交给参考图链路（模型走 image_url）
- 文档/文本 → 抽成纯文本 + 一句元信息（页数/表数/字数），作为 text part 附进消息

设计原则：
- 只做格式归一，不猜内容；抽不出来就明确报错，不返回空字符串糊弄模型
- 每个文件的失败都只影响它自己，批量上传里其它文件照常返回
"""
from __future__ import annotations

import base64
import io
import os
import re
from typing import Any

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
IMAGE_MAX_EDGE = 1568

IMAGE_EXTS = {
    '.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.avif',
    '.heic', '.heif', '.tif', '.tiff', '.ico',
}
# 浏览器/Pillow 都读不了、只能先转格式的
RASTER_UNSUPPORTED = {'.svg', '.psd', '.raw', '.cr2', '.nef', '.dng'}

PLAIN_TEXT_EXTS = {
    '.txt', '.md', '.markdown', '.csv', '.tsv', '.json', '.jsonl', '.yaml', '.yml',
    '.xml', '.html', '.htm', '.css', '.scss', '.less', '.js', '.mjs', '.cjs', '.jsx',
    '.ts', '.tsx', '.vue', '.svelte', '.py', '.rb', '.go', '.rs', '.java', '.kt',
    '.c', '.h', '.cpp', '.hpp', '.cs', '.php', '.swift', '.sh', '.bash', '.ps1',
    '.sql', '.toml', '.ini', '.cfg', '.conf', '.log', '.env', '.gitignore',
    '.srt', '.vtt', '.tex', '.r', '.lua', '.dart', '.scala', '.m', '.mm',
}

DOCUMENT_EXTS = {'.pdf', '.docx', '.xlsx', '.xlsm', '.xls', '.pptx', '.doc', '.ppt'}


def _ext(name: str) -> str:
    return os.path.splitext(str(name or ''))[1].lower()


def kind_of(name: str) -> str:
    ext = _ext(name)
    if ext in IMAGE_EXTS or ext in RASTER_UNSUPPORTED:
        return 'image'
    if ext in DOCUMENT_EXTS:
        return 'document'
    if ext in PLAIN_TEXT_EXTS:
        return 'text'
    return 'unknown'


def _decode_text(data: bytes) -> str:
    for enc in ('utf-8-sig', 'utf-8', 'gb18030', 'utf-16'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _strip_html(text: str) -> str:
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, 'html.parser')
        for tag in soup(['script', 'style', 'noscript']):
            tag.decompose()
        return re.sub(r'\n{3,}', '\n\n', soup.get_text('\n')).strip()
    except Exception:
        return re.sub(r'<[^>]+>', ' ', text)


def _truncate(text: str, note: str = '') -> tuple[str, str]:
    text = (text or '').strip()
    if len(text) > MAX_TEXT_CHARS:
        cut = text[:MAX_TEXT_CHARS]
        return cut, (note + '，' if note else '') + '已截断到前 %d 字' % MAX_TEXT_CHARS
    return text, note


# ── 图片 ──────────────────────────────────────────────────────────

def _open_image(data: bytes):
    from PIL import Image, ImageOps
    try:
        Image.MAX_IMAGE_PIXELS = 200_000_000
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        try:
            import pillow_heif  # noqa: F401  HEIC/HEIF 需要注册 opener
            pillow_heif.register_heif_opener()
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception as exc:
            raise ValueError('无法解码这张图片（HEIC 需 pillow-heif，SVG/PSD 请先转 PNG）') from exc
    return ImageOps.exif_transpose(img)


def prepare_image(name: str, data: bytes) -> dict[str, Any]:
    from PIL import Image

    img = _open_image(data)
    width, height = img.size
    img.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE), Image.Resampling.LANCZOS)
    has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
    buf = io.BytesIO()
    if has_alpha:
        img.convert('RGBA').save(buf, format='PNG', optimize=True)
        mime = 'image/png'
    else:
        img.convert('RGB').save(buf, format='JPEG', quality=88, optimize=True)
        mime = 'image/jpeg'
    payload = buf.getvalue()
    stem = os.path.splitext(os.path.basename(name))[0] or 'image'
    out_name = stem + ('.png' if has_alpha else '.jpg')
    return {
        'kind': 'image',
        'name': out_name,
        'source_name': name,
        'data_url': 'data:%s;base64,%s' % (mime, base64.b64encode(payload).decode('ascii')),
        'width': width,
        'height': height,
        'bytes': len(payload),
    }


# ── 文档 ──────────────────────────────────────────────────────────

def _pdf_text(data: bytes) -> tuple[str, str]:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    pages = len(reader.pages)
    chunks = []
    for i, page in enumerate(reader.pages):
        try:
            txt = page.extract_text() or ''
        except Exception:
            txt = ''
        txt = txt.strip()
        if txt:
            chunks.append('--- 第 %d 页 ---\n%s' % (i + 1, txt))
    text = '\n\n'.join(chunks)
    note = '%d 页' % pages
    if not text:
        note += '，无可抽取文字（可能是扫描件，需要 OCR）'
    return text, note


def _docx_text(data: bytes) -> tuple[str, str]:
    import docx
    document = docx.Document(io.BytesIO(data))
    parts = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    tables = 0
    for table in document.tables:
        tables += 1
        rows = []
        for row in table.rows[:200]:
            cells = [c.text.strip().replace('\n', ' ') for c in row.cells]
            rows.append(' | '.join(cells))
        if rows:
            parts.append('\n[表 %d]\n%s' % (tables, '\n'.join(rows)))
    note = '%d 段' % len([p for p in document.paragraphs if p.text and p.text.strip()])
    if tables:
        note += '，%d 张表' % tables
    return '\n'.join(parts), note


def _sheet_text(data: bytes, name: str) -> tuple[str, str]:
    ext = _ext(name)
    if ext in ('.xlsx', '.xlsm'):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        chunks = []
        total_rows = 0
        for ws in wb.worksheets:
            rows = []
            for row in ws.iter_rows(values_only=True, max_row=2000):
                cells = ['' if v is None else str(v) for v in row]
                if any(c.strip() for c in cells):
                    rows.append(' | '.join(cells).rstrip(' |'))
                if len(rows) >= 400:
                    rows.append('…（本表只取前 400 行）')
                    break
            total_rows += len(rows)
            if rows:
                chunks.append('--- 工作表「%s」---\n%s' % (ws.title, '\n'.join(rows)))
        wb.close()
        return '\n\n'.join(chunks), '%d 个工作表，约 %d 行' % (len(chunks), total_rows)
    import pandas as pd
    sheets = pd.read_excel(io.BytesIO(data), sheet_name=None)
    chunks = []
    for title, frame in sheets.items():
        frame = frame.head(400)
        chunks.append('--- 工作表「%s」---\n%s' % (title, frame.to_csv(index=False, sep=' | ')))
    return '\n\n'.join(chunks), '%d 个工作表' % len(sheets)


def _pptx_text(data: bytes) -> tuple[str, str]:
    from pptx import Presentation
    prs = Presentation(io.BytesIO(data))
    chunks = []
    for i, slide in enumerate(prs.slides):
        lines = []
        for shape in slide.shapes:
            if getattr(shape, 'has_text_frame', False):
                txt = (shape.text_frame.text or '').strip()
                if txt:
                    lines.append(txt)
            if getattr(shape, 'has_table', False):
                for row in shape.table.rows:
                    lines.append(' | '.join(c.text.strip() for c in row.cells))
        if lines:
            chunks.append('--- 第 %d 页 ---\n%s' % (i + 1, '\n'.join(lines)))
    return '\n\n'.join(chunks), '%d 页' % len(prs.slides)


def _plain_text(data: bytes, name: str) -> tuple[str, str]:
    text = _decode_text(data)
    ext = _ext(name)
    if ext in ('.html', '.htm'):
        text = _strip_html(text)
    elif ext == '.csv':
        lines = text.splitlines()
        note = '%d 行' % len(lines)
        return '\n'.join(lines[:2000]), note
    return text, '%d 字' % len(text)


def prepare_document(name: str, data: bytes) -> dict[str, Any]:
    ext = _ext(name)
    if ext == '.pdf':
        text, note = _pdf_text(data)
    elif ext == '.docx':
        text, note = _docx_text(data)
    elif ext in ('.xlsx', '.xlsm', '.xls'):
        text, note = _sheet_text(data, name)
    elif ext == '.pptx':
        text, note = _pptx_text(data)
    elif ext in ('.doc', '.ppt'):
        raise ValueError('旧版 .doc/.ppt 请先另存为 .docx/.pptx')
    else:
        text, note = _plain_text(data, name)
    text, note = _truncate(text, note)
    if not text:
        raise ValueError('这个文件没抽出文字（可能是扫描件或空文档）')
    return {
        'kind': 'document',
        'name': os.path.basename(name) or 'document',
        'text': text,
        'meta': note,
        'chars': len(text),
    }


def prepare_file(name: str, data: bytes) -> dict[str, Any]:
    """单个文件的统一入口，异常都在这里收口成 item 内的 error 字段。"""
    base = str(name or 'file')
    if len(data) > MAX_FILE_BYTES:
        return {'kind': 'error', 'name': base, 'error': '文件超过 %d MB' % (MAX_FILE_BYTES // 1024 // 1024)}
    ext = _ext(base)
    if ext in RASTER_UNSUPPORTED:
        return {'kind': 'error', 'name': base, 'error': '这种格式读不了，请先转成 PNG/JPEG（SVG 可用截图另存）'}
    kind = kind_of(base)
    if kind == 'unknown':
        # 未知扩展名：能当文本读就给文本，读不了再拒
        try:
            text, note = _plain_text(data, base)
            if text and '\x00' not in text[:2000]:
                text, note = _truncate(text, note)
                return {'kind': 'document', 'name': base, 'text': text, 'meta': note, 'chars': len(text)}
        except Exception:
            pass
        return {'kind': 'error', 'name': base, 'error': '暂不支持这种格式'}
    try:
        if kind == 'image':
            return prepare_image(base, data)
        return prepare_document(base, data)
    except ValueError as exc:
        return {'kind': 'error', 'name': base, 'error': str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {'kind': 'error', 'name': base, 'error': '%s: %s' % (type(exc).__name__, exc)}
