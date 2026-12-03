"""Bounded text extraction from already authorized document bytes."""

from io import BytesIO
import posixpath
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError


DOCUMENT_EXTENSIONS = frozenset({'.pdf', '.docx', '.xlsx', '.pptx'})
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_OFFICE_XML_BYTES = 4 * 1024 * 1024
MAX_OFFICE_ENTRIES = 2048
MAX_OFFICE_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_OFFICE_SECTIONS = 80
MAX_SHEET_ROWS = 1000
MAX_SHEET_CELLS = 8000
MAX_SHEET_ROW_CHARS = 16_000
MAX_PDF_PAGES = 80
_WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_WORD_STRICT = '{http://purl.oclc.org/ooxml/wordprocessingml/main}'
_REL_NS = ('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}',
           '{http://purl.oclc.org/ooxml/officeDocument/relationships}')
_DRAWING_NS = ('{http://schemas.openxmlformats.org/drawingml/2006/main}',
               '{http://purl.oclc.org/ooxml/drawingml/main}')


def _validate_office_archive(archive):
    entries = archive.infolist()
    if len(entries) > MAX_OFFICE_ENTRIES or sum(item.file_size for item in entries) > MAX_OFFICE_EXPANDED_BYTES:
        raise ValueError('Office 文档解压后超过大小或条目限制，请拆分文档')
    seen = set()
    for item in entries:
        name = item.filename.rstrip('/')
        if ('\\' in name or ':' in name or any(part in {'', '.', '..'} for part in name.split('/'))
                or name in seen):
            raise ValueError('Office 文档包含无效的 ZIP 条目路径')
        seen.add(name)


def _office_xml(archive, path):
    entry = archive.getinfo(path)
    if entry.file_size > MAX_OFFICE_XML_BYTES:
        raise ValueError('Office XML 解压后超过 4 MiB，请拆分文档')
    with archive.open(entry) as contents:
        xml = contents.read(MAX_OFFICE_XML_BYTES + 1)
    if len(xml) > MAX_OFFICE_XML_BYTES:
        raise ValueError('Office XML 解压后超过 4 MiB，请拆分文档')
    if b'<!DOCTYPE' in xml.replace(b'\0', b''):
        raise ValueError('Office 正文包含不支持的 XML 文档类型声明')
    return ElementTree.fromstring(xml)


def _word_chunks(archive):
    root = _office_xml(archive, 'word/document.xml')

    namespace = _WORD_STRICT if root.tag.startswith(_WORD_STRICT) else _WORD
    specials = {namespace + 'tab': '\t', namespace + 'br': '\n', namespace + 'cr': '\n'}
    for paragraph in root.iter(namespace + 'p'):
        yield ''.join((part.text or '') if part.tag == namespace + 't' else specials.get(part.tag, '')
                      for part in paragraph.iter())


def _related_parts(archive, path, kind, folder):
    directory, filename = posixpath.split(path)
    relations = _office_xml(archive, f'{directory}/_rels/{filename}.rels')
    found = {}
    for relation in relations:
        if relation.get('Type', '').rsplit('/', 1)[-1] != kind or relation.get('TargetMode') == 'External':
            continue
        target = relation.attrib['Target']
        if any(char in target for char in '\\:%?#'):
            raise ValueError('Office 文档包含无效的内部关系路径')
        part = posixpath.normpath(target.lstrip('/') if target.startswith('/') else f'{directory}/{target}')
        if not part.startswith(folder + '/') or not part.endswith('.xml'):
            raise ValueError('Office 文档包含无效的内部关系路径')
        found[relation.attrib['Id']] = part
    return found


def _part_id(element):
    return next((element.attrib[ns + 'id'] for ns in _REL_NS if ns + 'id' in element.attrib), '')


def _string_text(element):
    parts = []
    for child in element:
        tag = child.tag.rsplit('}', 1)[-1]
        if tag == 't':
            parts.append(child.text or '')
        elif tag == 'r':
            parts.append(child.findtext('./{*}t', default=''))
    return ''.join(parts)


def _sheet_chunks(archive):
    book = 'xl/workbook.xml'
    worksheets = _related_parts(archive, book, 'worksheet', 'xl/worksheets')
    sheets = _office_xml(archive, book).findall('./{*}sheets/{*}sheet')
    try:
        table = _office_xml(archive, 'xl/sharedStrings.xml')
    except KeyError:
        shared = []
    else:
        shared = [_string_text(item) for item in table.findall('./{*}si')]

    seen = set()
    for index, sheet in enumerate(sheets):
        if index >= MAX_OFFICE_SECTIONS:
            yield None
            return
        path = worksheets.get(_part_id(sheet))
        if not path or path in seen:
            continue
        seen.add(path)
        page = _office_xml(archive, path).find('./{*}sheetData')
        if page is None:
            continue
        labelled = False
        inspected = 0
        for number, row in enumerate(page):
            if number >= MAX_SHEET_ROWS:
                yield None
                return
            values = []
            remaining = MAX_SHEET_ROW_CHARS
            clipped = False
            for cell in row:
                inspected += 1
                if inspected > MAX_SHEET_CELLS:
                    yield None
                    return
                value = cell.findtext('./{*}v', default='')
                if cell.get('t') == 'inlineStr':
                    item = cell.find('./{*}is')
                    if item is not None and cell.find('./{*}f') is None:
                        value = _string_text(item)
                elif cell.get('t') == 's' and value:
                    position = int(value)
                    if not 0 <= position < len(shared):
                        raise ValueError('XLSX 共享字符串索引无效')
                    value = shared[position]
                if not value.strip():
                    continue
                address = cell.get('r', '')[:16]
                prefix = f'{address}=' if address else ''
                remaining -= len(prefix) + bool(values)
                clipped = len(value) > remaining
                values.append(prefix + value[:max(0, remaining)])
                remaining -= len(value)
                if clipped:
                    break
            if values:
                if not labelled:
                    yield f'工作表 {sheet.get("name", "")[:100] or index + 1}'
                    labelled = True
                yield '\t'.join(values)
                if clipped:
                    yield None
                    return


def _slide_chunks(archive):
    presentation = 'ppt/presentation.xml'
    parts = _related_parts(archive, presentation, 'slide', 'ppt/slides')
    slides = _office_xml(archive, presentation).findall('./{*}sldIdLst/{*}sldId')
    text_tags = {ns + 't' for ns in _DRAWING_NS}
    paragraph_tags = {ns + 'p' for ns in _DRAWING_NS}
    run_tags = {ns + tag for ns in _DRAWING_NS for tag in ('r', 'fld')}
    seen = set()
    for index, slide in enumerate(slides):
        if index >= MAX_OFFICE_SECTIONS:
            yield None
            return
        path = parts.get(_part_id(slide))
        if not path or path in seen:
            continue
        seen.add(path)
        labelled = False
        for paragraph in _office_xml(archive, path).iter():
            if paragraph.tag not in paragraph_tags:
                continue
            text = ''.join(node.text or '' for run in paragraph if run.tag in run_tags
                           for node in run if node.tag in text_tags).strip()
            if text:
                if not labelled:
                    yield f'幻灯片 {index + 1}'
                    labelled = True
                yield text


def _office_chunks(data, suffix):
    readers = {'.docx': _word_chunks, '.xlsx': _sheet_chunks, '.pptx': _slide_chunks}
    try:
        with ZipFile(BytesIO(data)) as archive:
            _validate_office_archive(archive)
            yield from readers[suffix](archive)
    except (BadZipFile, KeyError, RuntimeError, CompressionError, ElementTree.ParseError) as exc:
        raise ValueError(f'无法读取 {suffix[1:].upper()} 正文，请检查文件') from exc


def _pdf_chunks(data):
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError as exc:
        raise ValueError('PDF 文本读取需要安装更新后的 requirements.txt') from exc

    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ValueError('加密 PDF 需要先解密')
        for index, page in enumerate(reader.pages):
            if index >= MAX_PDF_PAGES:
                yield None
                return
            yield page.extract_text() or ''
    except (PyPdfError, IndexError, KeyError, OSError, RecursionError, TypeError) as exc:
        raise ValueError('无法读取 PDF 正文，请检查文件') from exc


def extract_document(data: bytes, suffix: str, *, max_chars: int = 16000) -> dict:
    """Return plain text and a truncation flag for PDF and supported Office documents."""
    if suffix not in DOCUMENT_EXTENSIONS:
        raise ValueError('支持读取 PDF、DOCX、XLSX 和 PPTX 正文')
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError('文档超过 10 MiB，请拆分后再读取')

    chunks = _pdf_chunks(data) if suffix == '.pdf' else _office_chunks(data, suffix)
    parts = []
    remaining = max_chars
    truncated = False
    for chunk in chunks:
        if chunk is None:
            truncated = True
            break
        text = chunk.strip()
        if not text:
            continue
        if parts:
            text = '\n\n' + text
        if len(text) > remaining:
            parts.append(text[:remaining])
            truncated = True
            break
        parts.append(text)
        remaining -= len(text)

    text = ''.join(parts).strip()
    if not text:
        if suffix == '.pdf':
            raise ValueError('PDF 读取范围内没有可提取的文字，扫描件需先 OCR')
        raise ValueError('Office 文档没有可提取的正文')
    return {'text': text, 'format': suffix[1:], 'truncated': truncated}
