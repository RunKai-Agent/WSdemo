"""Phase 1 multi-industry format matrix and A1-A19 acceptance tests."""
import io
import unittest
import zipfile
from unittest.mock import patch

from openpyxl import Workbook
from PIL import Image, ImageDraw
from reportlab.pdfgen.canvas import Canvas

from backend.ingestion.auto_label import propose
from backend.ingestion.segments import contextual_blocks, is_noise_text, segments
from backend.ingestion.structured import parse_structured
from backend.tools.service import quote_rows


W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A_NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
C_NS = 'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'


def _para(text: str) -> str:
    return f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'


def _make_docx(body: str, extra: dict[str, bytes | str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('word/document.xml', f'<w:document {W_NS}><w:body>{body}</w:body></w:document>')
        for name, content in (extra or {}).items():
            z.writestr(name, content)
    return buf.getvalue()


def _make_xlsx(rows: list[list], *, title: str = '分项报价表') -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class Phase1MatrixTests(unittest.TestCase):
    def test_a1_a2_a3_word_textbox_sdt_smartart_chart_and_embedded_excel_and_ole_icons(self):
        # A1: Textbox (<w:txbxContent>) and Content Control (<w:sdtContent>) without duplicate extraction.
        body = (
            _para('某工程实验室采购响应文件')
            + '<w:p><w:r><w:drawing><w:txbxContent>' + _para('文本框投标人：宏达实验设备有限公司') + '</w:txbxContent></w:drawing></w:r></w:p>'
            + '<w:sdt><w:sdtContent>' + _para('内容控件标段：L08') + '</w:sdtContent></w:sdt>'
            + '<w:p><w:r><w:object><v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
              '<v:imagedata xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId1"/>'
              '</v:shape></w:object></w:r></w:p>'
        )
        # A2: SmartArt + Chart XML text.
        diagram_xml = f'<dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" {A_NS}><a:t>项目总工：李明</a:t></dgm:dataModel>'
        chart_xml = f'<c:chartSpace {C_NS} {A_NS}><a:t>声学屏蔽室报价分布</a:t><c:v>2400000</c:v></c:chartSpace>'
        # A3: Embedded Excel (parsed recursively) + Embedded CAD/ZIP OLE attachment (recorded neutrally).
        emb_xlsx = _make_xlsx([['序号', '设备名称', '单位', '数量', '单价', '合价'], ['1', '隔声屏蔽门', '套', 2, 15000, 30000]])
        rels = (
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/icon1.wmf"/>'
            '</Relationships>'
        )
        raw = _make_docx(body, extra={
            'word/_rels/document.xml.rels': rels,
            'word/media/icon1.wmf': b'\xd7\xcd\xc6\x9a' + b'\x00' * 32,
            'word/diagrams/data1.xml': diagram_xml,
            'word/charts/chart1.xml': chart_xml,
            'word/embeddings/quote.xlsx': emb_xlsx,
            'word/embeddings/drawing.dwg': b'AC1027-fake-cad',
        })
        parsed = parse_structured(raw, '.docx')
        full = parsed['pages'][0]['text']
        self.assertEqual(full.count('文本框投标人：宏达实验设备有限公司'), 1)
        self.assertIn('内容控件标段：L08', full)
        self.assertIn('项目总工：李明', full)
        self.assertIn('声学屏蔽室报价分布', full)
        self.assertIn('2400000', full)
        self.assertTrue(any('隔声屏蔽门' in str(c['raw']) for c in parsed['cells']))
        self.assertIn('drawing.dwg', parsed.get('embedded_attachments', []))
        self.assertNotIn('docx_images_unchecked', parsed['quality_flags'])

    def test_a4_rtf_and_html_disguised_doc(self):
        rtf = '{\\rtf1\\ansi 谈判采购文件\\par 采购人：测试建设有限公司\\par}'.encode('utf-8')
        parsed_rtf = parse_structured(rtf, '.doc')
        self.assertIn('谈判采购文件', parsed_rtf['pages'][0]['text'])
        html = '<html><body><h1>竞争性磋商文件</h1><table><tr><td>项目编号</td><td>CG-2026-09</td></tr></table></body></html>'.encode('gb18030')
        parsed_html = parse_structured(html, '.doc')
        self.assertIn('竞争性磋商文件', parsed_html['pages'][0]['text'])
        self.assertTrue(any(c['raw'] == 'CG-2026-09' for c in parsed_html['cells']))

    def test_a5_a6_full_procurement_auto_label_without_toc_conflict(self):
        # Mirrors the N007 real procurement doc structure: cover + TOC containing 响应文件格式 / 分项报价表.
        parsed = {
            'blocks': [
                {'text': '北京润亚建设工程发展有限责任公司'},
                {'text': '某工程实验室材料、设施采购项目'},
                {'text': '谈判采购文件'},
                {'text': '目录'},
                {'text': '第一章 谈判采购公告...........................................2'},
                {'text': '第六章 响应文件格式..........................................56'},
                {'text': '（二）分项报价表.............................................68'},
                {'text': '第六章 响应文件格式'},
                {'text': '（二）分项报价表'},
            ],
            'cells': [],
            'quality_flags': ['legacy_doc_converted'],
        }
        res = propose('N007 谈判采购文件 发售稿.doc', parsed)
        self.assertEqual(res['role'], 'tender_template')
        self.assertFalse(res['needs_review'], res['reasons'])

    def test_a7_multi_industry_quote_table_with_title_row_and_dual_price_columns(self):
        # Title on Row 1, real header on Row 2, both 单价 and 合价 present, no 清单编码/规格 column.
        raw = _make_xlsx([
            ['实验室材料、设施报价表', None, None, None, None, None],
            ['序号', '材料、设施所属房间名称', '单位', '数量', '单价（元）', '合价（元）'],
            ['1', '小动物听觉诱发电位实验室1', '间', '1', '120000', '120000'],
            ['2', '电生理屏蔽室1', '间', '1', '135000', '135000'],
        ])
        parsed = parse_structured(raw, '.xlsx')
        doc = {
            'id': 'f1', 'case_id': 'c1', 'name': '分项报价.xlsx', 'kind': '.xlsx',
            'role': 'quote', 'bidder_id': '甲公司', 'lot_id': 'L01',
            'cells': [{**c, 'source': f'e{i}'} for i, c in enumerate(parsed['cells'], 1)],
        }
        rows, warnings = quote_rows(doc)
        self.assertEqual(warnings, [])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['code'], '1')
        self.assertEqual(rows[0]['spec'], '小动物听觉诱发电位实验室1')
        self.assertEqual(rows[0]['amount'], '120000')
        self.assertEqual(rows[0]['price_basis'], 'unit_price')

    def test_a13_pdf_oversized_scan_page_adaptive_scale_and_annotations(self):
        # Huge engineering drawing page (4000 x 3000 pts -> 4000*3000*4 = 48M > 25M old hard crash!).
        buf = io.BytesIO()
        c = Canvas(buf, pagesize=(4000, 3000))
        c.rect(100, 100, 200, 200)  # no text layer -> triggers scan render path
        c.showPage()
        c.save()
        with patch('backend.ingestion.structured._recognize', return_value=type('R', (), {'txts': ['图纸说明'], 'boxes': [[[0, 0], [10, 0], [10, 10], [0, 10]]]})()):
            parsed = parse_structured(buf.getvalue(), '.pdf')
        self.assertEqual(len(parsed['pages']), 1)
        self.assertIn('图纸说明', parsed['pages'][0]['text'])

    def test_a14_gbk_csv_and_excel_formula_dual_value(self):
        csv_gbk = '序号,设备名称,单位,单价\n1,声学测试仪,台,88000\n'.encode('gb18030')
        parsed_csv = parse_structured(csv_gbk, '.csv')
        self.assertIn('声学测试仪', parsed_csv['pages'][0]['text'])
        self.assertTrue(any(c['raw'] == '88000' for c in parsed_csv['cells']))
        # Excel formula cell preserves raw formula string while keeping formula_requires_verification flag.
        raw_xlsx = _make_xlsx([['序号', '数量', '单价', '合价'], [1, 2, 100, '=B2*C2']])
        parsed_xlsx = parse_structured(raw_xlsx, '.xlsx')
        fcell = next(c for c in parsed_xlsx['cells'] if c['address'] == 'D2')
        self.assertEqual(fcell['raw'], '=B2*C2')
        self.assertIn('formula_requires_verification', fcell['quality_flags'])

    def test_a15_a16_image_webp_bmp_tiff_clarity_and_orientation_fallback(self):
        # WEBP and multi-page TIFF decode cleanly.
        webp_buf = io.BytesIO()
        im = Image.new('RGB', (400, 200), 'white')
        draw = ImageDraw.Draw(im)
        for y in range(20, 180, 20):
            draw.line((20, y, 380, y), fill='black', width=3)
        im.save(webp_buf, format='WEBP')
        fake_ocr = type('R', (), {'txts': ['北京测试科技有限公司'], 'boxes': [[[10, 10], [200, 10], [200, 40], [10, 40]]]})()
        with patch('backend.ingestion.structured._recognize', return_value=fake_ocr):
            parsed_webp = parse_structured(webp_buf.getvalue(), '.webp')
        self.assertIn('北京测试科技有限公司', parsed_webp['pages'][0]['text'])
        # Crisp high-contrast image with extracted text should NOT get image_quality_unverified.
        self.assertNotIn('image_quality_unverified', parsed_webp['quality_flags'])

        # Multi-page TIFF produces 2 pages.
        tiff_buf = io.BytesIO()
        im.save(tiff_buf, format='TIFF', save_all=True, append_images=[im.copy()])
        with patch('backend.ingestion.structured._recognize', return_value=fake_ocr):
            parsed_tiff = parse_structured(tiff_buf.getvalue(), '.tiff')
        self.assertEqual(len(parsed_tiff['pages']), 2)

        # A16: Auto-orientation fallback when 0-deg OCR returns empty and 90-deg returns text.
        empty_ocr = type('R', (), {'txts': [], 'boxes': []})()
        calls = {'n': 0}
        def _rot_ocr(_img):
            calls['n'] += 1
            return empty_ocr if calls['n'] == 1 else fake_ocr
        with patch('backend.ingestion.structured._recognize', side_effect=_rot_ocr):
            parsed_rot = parse_structured(webp_buf.getvalue(), '.webp')
        self.assertEqual(parsed_rot['pages'][0]['auto_rotation'], 90)
        self.assertIn('北京测试科技有限公司', parsed_rot['pages'][0]['text'])

    def test_a17_a18_chunk_compression_noise_filtering_and_formula_preservation(self):
        # Build a realistic document with headers, page numbers, TOC dots, fragmented body lines, and a 6-col x 10-row table.
        blocks = [
            {'text': '谈判采购文件', 'source': 'h1', 'location': {'page': 1, 'role': 'header'}},
            {'text': '1', 'source': 'p1', 'location': {'page': 1}},
            {'text': '第一章 谈判采购公告...........................................2', 'source': 'toc1', 'location': {'page': 1}},
            {'text': '第五章 采购需求', 'source': 'hd1', 'location': {'page': 2}},
            {'text': '本项目拟采购声学屏蔽实验室设备共计十八间，', 'source': 'b1', 'location': {'page': 2, 'bbox': [0.1, 0.1, 0.9, 0.15]}},
            {'text': '其中单价计算公式为 1200 × 15 = 18000 元，', 'source': 'b2', 'location': {'page': 2, 'bbox': [0.1, 0.16, 0.9, 0.21]}},
            {'text': '所有材料须符合国家环保和声学检测标准。', 'source': 'b3', 'location': {'page': 2, 'bbox': [0.1, 0.22, 0.9, 0.27]}},
        ]
        # Add 10 table rows x 6 columns = 60 table cell blocks.
        headers = ['序号', '房间名称', '单位', '数量', '单价', '合价']
        for col, h in enumerate(headers, 1):
            blocks.append({'text': h, 'source': f't0_{col}', 'location': {'sheet': 'T1', 'row': 1, 'column': col}, 'layout': {'table_id': 'T1', 'table_row': 1, 'table_column': col}})
        for row in range(2, 12):
            vals = [str(row - 1), f'声学实验室{row - 1}', '间', '1', '120000', '120000']
            for col, v in enumerate(vals, 1):
                blocks.append({'text': v, 'source': f't{row}_{col}', 'location': {'sheet': 'T1', 'row': row, 'column': col}, 'layout': {'table_id': 'T1', 'table_row': row, 'table_column': col}})
        raw_count = len(blocks)  # 7 + 66 = 73 blocks
        out = list(contextual_blocks({'blocks': blocks, 'cells': []}))
        # A17: Compression >= 50% (73 -> ~13 chunks!).
        self.assertLessEqual(len(out), raw_count * 0.5)
        # A18: Zero header/page-number/TOC noise chunks.
        all_texts = [blk['text'] for blk, _, _ in out]
        self.assertFalse(any(t == '谈判采购文件' or t == '1' or '....' in t for t in all_texts))
        # Formula preserved intact across segments().
        body_chunk = next(t for t in all_texts if '1200 × 15 = 18000' in t)
        segs = [part for _, part in segments(body_chunk)]
        self.assertTrue(any('1200 × 15 = 18000' in s for s in segs))
        # Noise helper sanity.
        self.assertTrue(is_noise_text('第 12 页'))
        self.assertTrue(is_noise_text('____年__月__日'))

    def test_independent_review_a3_a4_mhtml_and_ole_bin(self):
        # Standard MIME-wrapped MHTML starting with From: header before MIME-Version.
        mhtml = (
            'From: <Saved by WPS>\r\n'
            'Subject: Test\r\n'
            'MIME-Version: 1.0\r\n'
            'Content-Type: multipart/related; boundary="BOUND"\r\n\r\n'
            '--BOUND\r\n'
            'Content-Type: text/html; charset="utf-8"\r\n'
            'Content-Transfer-Encoding: base64\r\n\r\n'
            'PGh0bWw+PGJvZHk+PHA+5rWL6K+VTUhUTUzmlofmoaM8L3A+PC9ib2R5PjwvaHRtbD4=\r\n'
            '--BOUND--\r\n'
        ).encode('ascii')
        parsed = parse_structured(mhtml, '.doc')
        self.assertIn('测试MHTML文档', parsed['pages'][0]['text'])
        # .bin OLE container wrapping an .xlsx Package stream is recursively extracted.
        emb_xlsx = _make_xlsx([['序号', '名称', '单价'], ['1', '内嵌设备', '9999']])
        class _FakeOle:
            def __init__(self, _bio): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def exists(self, name): return name == 'Package'
            def openstream(self, name): return io.BytesIO(emb_xlsx)
        raw = _make_docx(_para('正文'), extra={'word/embeddings/oleObject1.bin': bytes.fromhex('D0CF11E0A1B11AE1') + b'\x00' * 64})
        with patch('olefile.OleFileIO', _FakeOle):
            parsed_bin = parse_structured(raw, '.docx')
        self.assertTrue(any(c['raw'] == '内嵌设备' for c in parsed_bin['cells']))
        self.assertNotIn('oleObject1.bin', parsed_bin.get('embedded_attachments', []))

    def test_independent_review_a5_clarification_titles(self):
        for title in ('某项目答疑澄清文件', '竞争性谈判采购澄清公告'):
            res = propose(title + '.pdf', {'blocks': [{'text': title}], 'cells': [], 'quality_flags': []})
            self.assertEqual(res['role'], 'tender_template', title)
            self.assertFalse(res['needs_review'], res['reasons'])

    def test_independent_review_a7_a14_industry_quote_and_cached_formula(self):
        from backend.tools.pricing import compare_quotes
        rows_a = [
            ['实验室报价表', None, None, None, None, None],
            ['序号', '设备名称', '单位', '数量', '含税单价（元）', '合价（元）'],
            ['1', '设备A', '台', '1', '1000', '1000'],
            ['2', '设备B', '台', '1', '2000', '2000'],
            ['3', '设备C', '台', '1', '3000', '3000'],
            ['4', '设备D', '台', '1', '4000', '4000'],
            ['5', '设备E', '台', '1', '5000', '5000'],
        ]
        rows_b = [
            ['实验室报价表', None, None, None, None, None],
            ['序号', '设备名称', '单位', '数量', '含税单价（元）', '合价（元）'],
            ['1', '设备A', '台', '1', '1050', '1050'],
            ['2', '设备B', '台', '1', '2100', '2100'],
            ['3', '设备C', '台', '1', '3150', '3150'],
            ['4', '设备D', '台', '1', '4200', '4200'],
            ['5', '设备E', '台', '1', '5250', '5250'],
        ]
        pa = parse_structured(_make_xlsx(rows_a), '.xlsx')
        pb = parse_structured(_make_xlsx(rows_b), '.xlsx')
        # Simulate a cached formula value on row 3 of A.
        for c in pa['cells']:
            if c['row'] == 3 and c['column'] == 5:
                c['raw'] = '=1000*1'
                c['value'] = '1000'
                c['quality_flags'] = ['formula_requires_verification']
        doc_a = {'id': 'fa', 'case_id': 'c1', 'name': 'A.xlsx', 'kind': '.xlsx', 'role': 'quote', 'bidder_id': '甲', 'lot_id': 'L1', 'cells': [{**c, 'source': f'a{i}'} for i, c in enumerate(pa['cells'], 1)]}
        doc_b = {'id': 'fb', 'case_id': 'c1', 'name': 'B.xlsx', 'kind': '.xlsx', 'role': 'quote', 'bidder_id': '乙', 'lot_id': 'L1', 'cells': [{**c, 'source': f'b{i}'} for i, c in enumerate(pb['cells'], 1)]}
        qa, wa = quote_rows(doc_a)
        qb, wb = quote_rows(doc_b)
        self.assertEqual(wa, []); self.assertEqual(wb, [])
        self.assertFalse(qa[0]['formula_unverified'])
        cmp_res = compare_quotes(qa, qb, 1)
        self.assertEqual(cmp_res.status, 'ok')
        self.assertEqual(len(cmp_res.metrics['items']), 5)

    def test_independent_review_a9_a17_a18_header_textbox_table_flow_section_and_addition(self):
        hdr = (
            '<w:hdr ' + W_NS + '>'
            '<w:p><w:r><w:drawing><w:txbxContent>' + _para('页眉文本框噪声') + '</w:txbxContent></w:drawing></w:r></w:p>'
            '<w:tbl><w:tr><w:tc>' + _para('页眉表左') + '</w:tc><w:tc>' + _para('页眉表右') + '</w:tc></w:tr></w:tbl>'
            '</w:hdr>'
        )
        body = _para('第一页正文内容。') + '<w:p><w:r><w:br w:type="page"/><w:t>第二页正文内容。</w:t></w:r></w:p>'
        raw = _make_docx(body, extra={'word/header1.xml': hdr})
        parsed = parse_structured(raw, '.docx')
        doc_blocks = [
            {
                'text': b['text'], 'source': f's{i}',
                'location': {'role': b.get('role'), 'part': b.get('part')},
                'layout': {k: b[k] for k in ('flow_section', 'table_id', 'table_row', 'table_column', 'role') if k in b},
            }
            for i, b in enumerate(parsed['blocks'], 1)
        ]
        chunks = [blk['text'] for blk, _, _ in contextual_blocks({'blocks': doc_blocks, 'cells': []})]
        # Header textbox and header 2-col table must be filtered out completely.
        self.assertFalse(any('页眉' in t for t in chunks), chunks)
        # Word page break (flow_section 0 vs 1) must NOT be coalesced into one chunk.
        self.assertEqual(len(chunks), 2, chunks)
        # Multi-term addition formula must not be split at segment boundary.
        long_text = '前导说明' * 40 + ' 100 + 200 + 300 = 600 ' + '后续说明。'
        segs = [part for _, part in segments(long_text)]
        self.assertTrue(any('100 + 200 + 300 = 600' in s for s in segs), segs)

    def test_independent_review_a15_large_pure_white_png_no_math_domain_error(self):
        # 4000 x 3178 = 12.71 MP pure white PNG must downsample and parse cleanly without math domain error.
        buf = io.BytesIO()
        Image.new('RGB', (4000, 3178), 'white').save(buf, format='PNG')
        empty_ocr = type('R', (), {'txts': [], 'boxes': []})()
        with patch('backend.ingestion.structured._recognize', return_value=empty_ocr):
            parsed = parse_structured(buf.getvalue(), '.png')
        self.assertEqual(len(parsed['pages']), 1)
        self.assertLessEqual(parsed['pages'][0]['width'] * parsed['pages'][0]['height'], 12_500_000)
        self.assertIn('no_text', parsed['quality_flags'])

    def test_round2_ole10native_excel_and_currency_and_no_tax_bleed(self):
        from backend.tools.pricing import compare_quotes
        # 1) Ole10Native stream inside .bin OLE container wrapping an .xlsx file.
        emb_xlsx = _make_xlsx([['序号', '名称', '单价'], ['1', 'Ole10Native设备', '7777']])
        native_body = (
            b'\x02\x00'
            + b'quote.xlsx\x00'
            + b'C:\\quote.xlsx\x00'
            + b'\x00\x00\x03\x00'
            + b'C:\\tmp\\quote.xlsx\x00'
            + len(emb_xlsx).to_bytes(4, 'little')
            + emb_xlsx
        )
        native_stream = len(native_body).to_bytes(4, 'little') + native_body
        class _FakeOleNative:
            def __init__(self, _bio): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def exists(self, name): return name == '\x01Ole10Native'
            def openstream(self, name): return io.BytesIO(native_stream)
        raw = _make_docx(_para('正文'), extra={'word/embeddings/oleObject2.bin': bytes.fromhex('D0CF11E0A1B11AE1') + b'\x00' * 64})
        with patch('olefile.OleFileIO', _FakeOleNative):
            parsed = parse_structured(raw, '.docx')
        self.assertTrue(any(c['raw'] == 'Ole10Native设备' for c in parsed['cells']))
        self.assertNotIn('oleObject2.bin', parsed.get('embedded_attachments', []))

        # 2) CNY vs 人民币 must be treated as the same currency in quote comparison.
        rows_a = [
            ['序号', '设备名称', '单位', '数量', '币种', '税口径', '单价'],
            *[[str(i), f'设备{i}', '台', '1', 'CNY', '含税', str(1000 * i)] for i in range(1, 6)],
        ]
        rows_b = [
            ['序号', '设备名称', '单位', '数量', '含税单价（元）'],
            *[[str(i), f'设备{i}', '台', '1', str(1050 * i)] for i in range(1, 6)],
        ]
        pa = parse_structured(_make_xlsx(rows_a), '.xlsx')
        pb = parse_structured(_make_xlsx(rows_b), '.xlsx')
        qa, _ = quote_rows({'id': 'fa', 'case_id': 'c1', 'name': 'A.xlsx', 'kind': '.xlsx', 'role': 'quote', 'bidder_id': '甲', 'lot_id': 'L1', 'cells': [{**c, 'source': f'a{i}'} for i, c in enumerate(pa['cells'], 1)]})
        qb, _ = quote_rows({'id': 'fb', 'case_id': 'c1', 'name': 'B.xlsx', 'kind': '.xlsx', 'role': 'quote', 'bidder_id': '乙', 'lot_id': 'L1', 'cells': [{**c, 'source': f'b{i}'} for i, c in enumerate(pb['cells'], 1)]})
        cmp_res = compare_quotes(qa, qb, 1)
        self.assertEqual(cmp_res.status, 'ok')
        self.assertEqual(len(cmp_res.metrics['items']), 5)

        # 3) Sibling column 不含税合价（元） must NOT bleed 不含税 onto untaxed 单价（元）.
        rows_mixed_hdr = [
            ['序号', '设备名称', '单位', '数量', '单价（元）', '不含税合价（元）'],
            ['1', '设备A', '台', '1', '1000', '885'],
        ]
        pm = parse_structured(_make_xlsx(rows_mixed_hdr), '.xlsx')
        qm, _ = quote_rows({'id': 'fm', 'case_id': 'c1', 'name': 'M.xlsx', 'kind': '.xlsx', 'role': 'quote', 'bidder_id': '丙', 'lot_id': 'L1', 'cells': [{**c, 'source': f'm{i}'} for i, c in enumerate(pm['cells'], 1)]})
        self.assertEqual(qm[0].get('tax_basis', ''), '')

        # 4) 8-byte Ole10Native gap variant also extracts embedded Excel cleanly.
        native_body_8 = (
            b'\x02\x00'
            + b'quote8.xlsx\x00'
            + b'C:\\quote8.xlsx\x00'
            + b'\x00\x00\x03\x00\x00\x00\x00\x00'
            + b'C:\\tmp\\quote8.xlsx\x00'
            + len(emb_xlsx).to_bytes(4, 'little')
            + emb_xlsx
        )
        native_stream_8 = len(native_body_8).to_bytes(4, 'little') + native_body_8
        class _FakeOleNative8:
            def __init__(self, _bio): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def exists(self, name): return name == '\x01Ole10Native'
            def openstream(self, name): return io.BytesIO(native_stream_8)
        with patch('olefile.OleFileIO', _FakeOleNative8):
            parsed8 = parse_structured(raw, '.docx')
        self.assertTrue(any(c['raw'] == 'Ole10Native设备' for c in parsed8['cells']))

        # 5) 2nd-level & 3rd-level sub-headers under 合价 must NOT bleed onto untaxed 单价（元）,
        # and sub-header rows themselves must not be emitted as bogus data rows.
        rows_three_level = [
            ['序号', '设备名称', '单位', '数量', '单价（元）', '合价（元）'],
            [None, None, None, None, '设备费', '小计'],
            [None, None, None, None, None, '不含税'],
            ['1', '设备A', '台', '1', '1000', '885'],
        ]
        pt = parse_structured(_make_xlsx(rows_three_level), '.xlsx')
        qt, _ = quote_rows({'id': 'ft', 'case_id': 'c1', 'name': 'T.xlsx', 'kind': '.xlsx', 'role': 'quote', 'bidder_id': '丁', 'lot_id': 'L1', 'cells': [{**c, 'source': f't{i}'} for i, c in enumerate(pt['cells'], 1)]})
        self.assertEqual(len(qt), 1)
        self.assertEqual(qt[0]['code'], '1')
        self.assertEqual(qt[0].get('tax_basis', ''), '')


if __name__ == '__main__':
    unittest.main()
