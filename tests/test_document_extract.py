from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from core import document_extract, party_files


def office_document(parts):
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return output.getvalue()


def word_document(body):
    return office_document({'word/document.xml': body})


_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_SHEET = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def spreadsheet_parts(rows):
    return {
        'xl/workbook.xml': f'<workbook xmlns="{_SHEET}" xmlns:r="{_REL}"><sheets>'
                           '<sheet name="素材" sheetId="1" r:id="r1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': f'<Relationships><Relationship Id="r1" Type="{_REL}/worksheet" '
                                     'Target="worksheets/sheet9.xml"/></Relationships>',
        'xl/sharedStrings.xml': f'<sst xmlns="{_SHEET}"><si><r><t>石</t></r><r><t>板</t></r></si></sst>',
        'xl/worksheets/sheet9.xml': f'<worksheet xmlns="{_SHEET}"><sheetData>{rows}</sheetData></worksheet>',
    }


def presentation_document():
    return office_document({
        'ppt/presentation.xml': f'<p:presentation xmlns:p="urn:presentation" xmlns:r="{_REL}">'
                                '<p:sldIdLst><p:sldId r:id="r2"/><p:sldId r:id="r1"/></p:sldIdLst></p:presentation>',
        'ppt/_rels/presentation.xml.rels': f'<Relationships><Relationship Id="r1" Type="{_REL}/slide" '
                                          f'Target="slides/slide1.xml"/><Relationship Id="r2" Type="{_REL}/slide" '
                                          'Target="/ppt/slides/slide2.xml"/></Relationships>',
        'ppt/slides/slide1.xml': '<slide xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                                 '<a:p><a:r><a:t>结论</a:t></a:r></a:p></slide>',
        'ppt/slides/slide2.xml': '<slide xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                                 '<a:p><a:r><a:t>实</a:t></a:r><a:r><a:t>例</a:t></a:r></a:p><a:p/></slide>',
    })


def pdf_document(text='', *, password=None, extra_pages=0):
    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
    if text:
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/F1'): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(f'BT /F1 12 Tf 10 10 Td ({text}) Tj ET'.encode('ascii'))
        page.replace_contents(stream)
    for _ in range(extra_pages):
        writer.add_blank_page(width=100, height=100)
    if password:
        writer.encrypt(password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_docx_extracts_paragraphs_and_table_cells_with_bounded_output():
    data = word_document('''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body><w:p><w:r><w:t>场景</w:t><w:tab/><w:t>设计</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>石板</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body>
    </w:document>''')
    assert document_extract.extract_document(data, '.docx') == {
        'format': 'docx', 'text': '场景\t设计\n\n石板', 'truncated': False,
    }
    assert document_extract.extract_document(data, '.docx', max_chars=4) == {
        'format': 'docx', 'text': '场景\t设', 'truncated': True,
    }


def test_pdf_extracts_text_and_distinguishes_encrypted_and_image_only_documents():
    assert document_extract.extract_document(pdf_document('Layout notes'), '.pdf') == {
        'format': 'pdf', 'text': 'Layout notes', 'truncated': False,
    }
    with pytest.raises(ValueError, match='OCR'):
        document_extract.extract_document(pdf_document(), '.pdf')
    with pytest.raises(ValueError, match='解密'):
        document_extract.extract_document(pdf_document(password='Secret'), '.pdf')


def test_pdf_marks_page_limited_output(monkeypatch):
    monkeypatch.setattr(document_extract, 'MAX_PDF_PAGES', 1)
    assert document_extract.extract_document(pdf_document('First page', extra_pages=1), '.pdf') == {
        'format': 'pdf', 'text': 'First page', 'truncated': True,
    }


def test_selected_directory_reads_only_authorized_documents(tmp_path):
    (tmp_path / 'design.pdf').write_bytes(pdf_document('Layout notes'))
    (tmp_path / 'brief.docx').write_bytes(word_document('''
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:r><w:t>场景设计</w:t></w:r></w:p></w:body>
        </w:document>'''))
    report = party_files.authorize_inputs(tmp_path, ['design.pdf', 'brief.docx'])
    assert party_files.read_report_inputs(report['root'], report['snapshot']) == [
        {'name': 'design.pdf', 'text': 'Layout notes', 'truncated': False},
        {'name': 'brief.docx', 'text': '场景设计', 'truncated': False},
    ]
    (tmp_path / 'brief.docx').write_bytes(b'updated')
    with pytest.raises(ValueError, match='资料文件已变化'):
        party_files.read_report_inputs(report['root'], report['snapshot'])


def test_document_rejects_invalid_formats_oversize_and_unsafe_xml(monkeypatch):
    with pytest.raises(ValueError, match='XLSX 和 PPTX'):
        document_extract.extract_document(b'not a document', '.xls')
    with pytest.raises(ValueError, match='DOCX'):
        document_extract.extract_document(b'not a document', '.docx')
    with pytest.raises(ValueError, match='XML'):
        document_extract.extract_document(word_document('<!DOCTYPE doc><doc/>'), '.docx')
    good_data = word_document('<doc/>' + ' ' * 10)
    monkeypatch.setattr(document_extract, 'MAX_OFFICE_XML_BYTES', 10)
    with pytest.raises(ValueError, match='解压后超过'):
        document_extract.extract_document(good_data, '.docx')
    monkeypatch.setattr(document_extract, 'MAX_DOCUMENT_BYTES', 10)
    with pytest.raises(ValueError, match='文档超过'):
        document_extract.extract_document(good_data, '.docx')


def test_selected_directory_extracts_sheet_values_and_ordered_slide_text(tmp_path):
    rows = ('<row><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>路缘</t></is></c></row>'
            '<row><c r="A2"><f>SUM(B2:C2)</f><v>18</v></c><c r="B2"><f>SECRET()</f></c></row>')
    (tmp_path / 'design.xlsx').write_bytes(office_document(spreadsheet_parts(rows)))
    (tmp_path / 'review.pptx').write_bytes(presentation_document())
    report = party_files.authorize_inputs(tmp_path, ['design.xlsx', 'review.pptx'])
    records = party_files.read_report_inputs(report['root'], report['snapshot'])
    assert records[0]['text'] == '工作表 素材\n\nA1=石板\tC1=路缘\n\nA2=18'
    assert records[1]['text'] == '幻灯片 1\n\n实例\n\n幻灯片 2\n\n结论'
    assert not any(record['truncated'] for record in records)


def test_spreadsheet_bounds_rows_and_rejects_empty_sheets(monkeypatch):
    with pytest.raises(ValueError, match='没有可提取'):
        document_extract.extract_document(office_document(spreadsheet_parts('<row/>')), '.xlsx')
    monkeypatch.setattr(document_extract, 'MAX_SHEET_ROWS', 1)
    rows = '<row><c r="A1"><v>1</v></c></row><row><c r="A2"><v>2</v></c></row>'
    extracted = document_extract.extract_document(office_document(spreadsheet_parts(rows)), '.xlsx')
    assert extracted == {'format': 'xlsx', 'text': '工作表 素材\n\nA1=1', 'truncated': True}


def test_office_rejects_bad_paths_and_archive_limits(monkeypatch):
    parts = spreadsheet_parts('')
    relation_path = 'xl/_rels/workbook.xml.rels'
    bad_relation = parts[relation_path].replace('worksheets/sheet9.xml', '../ppt/slides/slide1.xml')
    with pytest.raises(ValueError, match='关系路径'):
        document_extract.extract_document(office_document({**parts, relation_path: bad_relation}), '.xlsx')
    with pytest.raises(ValueError, match='ZIP 条目路径'):
        document_extract.extract_document(office_document({**parts, '../outside.xml': ''}), '.xlsx')
    monkeypatch.setattr(document_extract, 'MAX_OFFICE_EXPANDED_BYTES', 32)
    with pytest.raises(ValueError, match='条目限制'):
        document_extract.extract_document(office_document(parts), '.xlsx')
