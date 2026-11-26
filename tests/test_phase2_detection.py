"""Phase 2 advanced detection algorithms & gang correlation acceptance tests."""
import io
import unittest
import zipfile
from decimal import Decimal

from backend.ingestion.file_metadata import extract_file_metadata
from backend.tools.entity_graph import build_entity_graph
from backend.tools.pricing import analyze_multi_party_quotes, compare_quotes
from backend.tools.text_advanced import detect_paraphrase_and_rare_terms, hamming64, simhash64
from tests.test_p3_api import P3ApiTests


W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _docx_with_forensics(body_text: str, *, author: str = '制作人', modified: str = '2026-09-01T10:00:00Z',
                         rsids: list[str] = (), media: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('word/document.xml', f'<w:document {W_NS}><w:body><w:p><w:r><w:t>{body_text}</w:t></w:r></w:p></w:body></w:document>')
        z.writestr('docProps/core.xml',
                   '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                   'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">'
                   f'<dc:creator>{author}</dc:creator><dcterms:modified>{modified}</dcterms:modified></cp:coreProperties>')
        if rsids:
            items = ''.join(f'<w:rsid w:val="{r}"/>' for r in rsids)
            z.writestr('word/settings.xml', f'<w:settings {W_NS}><w:rsids>{items}</w:rsids></w:settings>')
        for mname, mbytes in (media or {}).items():
            z.writestr(f'word/media/{mname}', mbytes)
    return buf.getvalue()


class Phase2AlgorithmUnitTests(unittest.TestCase):
    def test_p2_1_docx_rsid_and_image_hash_extraction(self):
        rsids = ['00A1B2C3', '00D4E5F6', '11223344', '55667788', '99AABBCC', 'DDEEFF00']
        img_blob = b'\x89PNG\r\n\x1a\n' + b'X' * 3000
        raw = _docx_with_forensics('测试正文', rsids=rsids, media={'pic1.png': img_blob, 'tiny.png': b'123'})
        meta = extract_file_metadata(raw, '.docx')
        self.assertEqual(len(meta['forensics']['rsids']), 6)
        self.assertEqual(len(meta['forensics']['image_hashes']), 1)  # tiny < 2048B skipped

    def test_p2_2_simhash_paraphrase_and_rare_term_cooccurrence(self):
        # Paraphrased passages (word swaps / slight edits, NOT exact match) + shared rare non-template codes.
        t1 = '本工程声学实验室屏蔽墙体采用双层冷轧镀锌钢板内部填充高密度离心玻璃棉并配置特制磁力密封门确保隔声指标达标。'
        t2 = '本项目声学实验室屏蔽墙体选用双层冷轧镀锌钢板内部填充高密度离心玻璃棉并配备特制磁力密封门保障隔声指标达标。'
        self.assertLessEqual(hamming64(simhash64(t1), simhash64(t2)), 16)

        tpl_blocks = [{'text': '招标文件通用条款：型号 GB-16296-2018 必须满足国家标准。'}]
        bids = [
            {
                'id': 'f1', 'bidder_id': '甲公司', 'lot_id': 'L01',
                'blocks': [
                    {'source': 'e1', 'text': t1, 'location': {}},
                    {'source': 'e2', 'text': '特殊参数引用 FM乙1122a、XJ-2026-99 以及非标件 T3-8842 与 GB-16296-2018。', 'location': {}},
                ],
            },
            {
                'id': 'f2', 'bidder_id': '乙公司', 'lot_id': 'L01',
                'blocks': [
                    {'source': 'e3', 'text': t2, 'location': {}},
                    {'source': 'e4', 'text': '配置清单含 FM乙1122a、XJ-2026-99 及非标件 T3-8842 与 GB-16296-2018。', 'location': {}},
                ],
            },
        ]
        res = detect_paraphrase_and_rare_terms(bids, tpl_blocks, revision=1)
        kinds = {c['kind'] for c in res.findings_candidates}
        self.assertIn('paraphrase_match', kinds)
        self.assertIn('rare_term_cooccurrence', kinds)
        rare_cand = next(c for c in res.findings_candidates if c['kind'] == 'rare_term_cooccurrence')
        self.assertNotIn('GB-16296-2018', rare_cand['shared_rare_terms'])
        self.assertIn('FM乙1122a', rare_cand['shared_rare_terms'])

    def test_p2_3_pearson_jitter_excel_formula_and_multi_party_ladder_and_control_price(self):
        # 1) Pearson r >= 0.995 catches proportional rigging with +/-1.5% random jitter where fixed-ratio fails.
        base = [1000, 2500, 4200, 7800, 12500, 19000]
        jitter = [1.041, 1.062, 1.038, 1.059, 1.044, 1.061]
        rows_a = [{'code': str(i), 'spec': f'S{i}', 'unit': '套', 'currency': 'CNY', 'tax_basis': '含税', 'price_basis': 'unit_price', 'amount': str(v), 'raw': f'=B{i+1}*C{i+1}*1.08', 'source': f'a{i}'} for i, v in enumerate(base, 1)]
        rows_b = [{'code': str(i), 'spec': f'S{i}', 'unit': '套', 'currency': 'CNY', 'tax_basis': '含税', 'price_basis': 'unit_price', 'amount': f'{v * j:.2f}', 'raw': f'=B{i+1}*C{i+1}*1.08', 'source': f'b{i}'} for i, (v, j) in enumerate(zip(base, jitter), 1)]
        cmp_res = compare_quotes(rows_a, rows_b, revision=1)
        self.assertEqual(cmp_res.status, 'ok')
        self.assertGreaterEqual(cmp_res.metrics['pearson_r'], 0.995)
        patterns = cmp_res.findings_candidates[0]['patterns']
        self.assertIn('分项报价高度线性相关', patterns)
        self.assertIn('Excel公式结构同源', patterns)

        # 2) Multi-party arithmetic ladder + control-price edge clustering (>=3 bidders).
        def _mk(bidder, unit_price, *, qty='10', curr='CNY', tax='含税', basis='unit_price'):
            return {'bidder_id': bidder, 'lot_id': 'L01', 'rows': [{'code': '1', 'spec': '主设备', 'unit': '套', 'currency': curr, 'tax_basis': tax, 'price_basis': basis, 'quantity': qty, 'amount': str(unit_price), 'source': f'{bidder}_1'}]}
        # Unit price 98000 x qty 10 = 980000 (98% of 1000000 control price).
        mp = analyze_multi_party_quotes(
            [_mk('甲', 98000), _mk('乙', 98800), _mk('丙', 99600)],
            revision=1,
            control_price=Decimal('1000000'),
        )
        mp_kinds = {c['kind'] for c in mp.findings_candidates}
        self.assertIn('arithmetic_ladder', mp_kinds)
        self.assertIn('control_price_clustering', mp_kinds)
        # Unit price 98000 x qty 10 = 980000 must NOT match a 100000 control price (proves qty is multiplied!).
        mp_wrong_cp = analyze_multi_party_quotes(
            [_mk('甲', 98000, qty='10'), _mk('乙', 98800, qty='10'), _mk('丙', 99600, qty='10')],
            revision=1,
            control_price=Decimal('100000'),
        )
        self.assertNotIn('control_price_clustering', {c['kind'] for c in mp_wrong_cp.findings_candidates})
        # Mixed currencies (CNY vs USD) or mixed tax_basis (含税 vs 不含税) must produce 0 multi-party hits.
        mp_mixed_curr = analyze_multi_party_quotes(
            [_mk('甲', 98000, curr='CNY'), _mk('乙', 98800, curr='USD'), _mk('丙', 99600, curr='CNY')],
            revision=1,
            control_price=Decimal('1000000'),
        )
        self.assertEqual(mp_mixed_curr.findings_candidates, [])
        mp_mixed_tax = analyze_multi_party_quotes(
            [_mk('甲', 98000, tax='含税'), _mk('乙', 98800, tax='不含税'), _mk('丙', 99600, tax='含税')],
            revision=1,
            control_price=Decimal('1000000'),
        )
        self.assertEqual(mp_mixed_tax.findings_candidates, [])
        # Missing quantity on unit_price must NOT report ladder or control-price clustering.
        mp_no_qty = analyze_multi_party_quotes(
            [_mk('甲', 980000, qty=''), _mk('乙', 988000, qty=''), _mk('丙', 996000, qty='')],
            revision=1,
            control_price=Decimal('1000000'),
        )
        self.assertEqual(mp_no_qty.findings_candidates, [])
        # Partial common-item subtotal (98/98.8/99.6万) + 20万 extra non-common item -> full bid > 100万 control price -> NO control_price_clustering.
        def _mk_partial(bidder, common_total, extra_code):
            return {'bidder_id': bidder, 'lot_id': 'L01', 'rows': [
                {'code': '1', 'spec': '主设备', 'unit': '套', 'currency': 'CNY', 'tax_basis': '含税', 'price_basis': 'line_total', 'amount': str(common_total), 'source': f'{bidder}_1'},
                {'code': extra_code, 'spec': '配套项', 'unit': '套', 'currency': 'CNY', 'tax_basis': '含税', 'price_basis': 'line_total', 'amount': '200000', 'source': f'{bidder}_2'},
            ]}
        mp_partial = analyze_multi_party_quotes(
            [_mk_partial('甲', 980000, 'EX1'), _mk_partial('乙', 988000, 'EX2'), _mk_partial('丙', 996000, 'EX3')],
            revision=1,
            control_price=Decimal('1000000'),
        )
        self.assertNotIn('control_price_clustering', {c['kind'] for c in mp_partial.findings_candidates})

    def test_p2_review_regressions_template_prefix_and_excluded_formula_rows(self):
        # A3: Bidder-specific prefix wrapped around identical tender template must NOT flag paraphrase_match.
        tpl = '供应商所供声学屏蔽实验室墙体应采用双层冷轧镀锌钢板内部填充高密度吸音材料并满足国家环保与声学隔声标准。'
        bids = [
            {'id': 'f1', 'bidder_id': '甲公司', 'lot_id': 'L01', 'blocks': [{'source': 'e1', 'text': '我司承诺：' + tpl, 'location': {}}]},
            {'id': 'f2', 'bidder_id': '乙公司', 'lot_id': 'L01', 'blocks': [{'source': 'e2', 'text': '本公司响应：' + tpl, 'location': {}}]},
        ]
        res = detect_paraphrase_and_rare_terms(bids, [{'text': tpl}], revision=1)
        self.assertEqual([c for c in res.findings_candidates if c['kind'] == 'paraphrase_match'], [])

        # A4: Formula rows excluded for currency mismatch must NOT trigger Excel公式结构同源.
        rows_a = [{'code': str(i), 'spec': f'S{i}', 'unit': '套', 'currency': 'CNY', 'tax_basis': '含税', 'price_basis': 'unit_price', 'amount': str(1000 * i), 'raw': f'=B{i+1}*C{i+1}*1.08', 'source': f'a{i}'} for i in range(1, 6)]
        rows_b = [{'code': str(i), 'spec': f'S{i}', 'unit': '套', 'currency': 'USD', 'tax_basis': '含税', 'price_basis': 'unit_price', 'amount': str(1000 * i), 'raw': f'=B{i+1}*C{i+1}*1.08', 'source': f'b{i}'} for i in range(1, 6)]
        cmp_res = compare_quotes(rows_a, rows_b, revision=1)
        self.assertEqual(cmp_res.status, 'needs_input')
        self.assertEqual(cmp_res.findings_candidates, [])

    def test_p2_4_entity_graph_gang_clusters_and_hidden_bridge_with_template_exclusion(self):
        docs = [
            {'id': 'tpl', 'role': 'tender_template', 'bidder_id': '', 'lot_id': '', 'blocks': [{'source': 't1', 'text': '代理机构电话：13100194965，邮箱 agency@test.cn'}]},
            {'id': 'f1', 'role': 'bid', 'bidder_id': '甲公司', 'lot_id': 'L01', 'blocks': [{'source': 'e1', 'text': '代理电话 13100194965；联系人手机 13800138001'}]},
            {'id': 'f2', 'role': 'bid', 'bidder_id': '乙公司', 'lot_id': 'L01', 'blocks': [{'source': 'e2', 'text': '代理电话 13100194965；技术对接手机 13800138001'}]},
            {'id': 'f3', 'role': 'supplement', 'bidder_id': '丙公司', 'lot_id': 'L01', 'blocks': [{'source': 'e3', 'text': '往来核验记录：对接邮箱 shared_ops@bidder.cn'}]},
            {'id': 'f4', 'role': 'bid', 'bidder_id': '乙公司', 'lot_id': 'L01', 'blocks': [{'source': 'e4', 'text': '项目邮箱 shared_ops@bidder.cn'}]},
        ]
        screen_results = [
            {'tool': 'compare_file_metadata', 'findings_candidates': [{'subjects': ['甲公司', '乙公司'], 'lot_id': 'L01', 'title': 'rsid 重合', 'evidence_ids': ['m1', 'm2']}]},
            {'tool': 'analyze_quote_pattern', 'findings_candidates': [{'subjects': ['甲公司', '乙公司'], 'lot_id': 'L01', 'patterns': ['固定比例'], 'evidence_ids': ['q1', 'q2']}]},
        ]
        res = build_entity_graph(docs, screen_results, revision=1)
        # Agency phone from template must NOT generate a link.
        self.assertFalse(any(c.get('entity_value') == '13100194965' for c in res.findings_candidates))
        # Shared non-template mobile & hidden supplement email bridge detected.
        kinds = {c['kind'] for c in res.findings_candidates}
        self.assertIn('shared_entity_link', kinds)
        self.assertIn('hidden_bridge_link', kinds)
        # Gang cluster connects 甲公司, 乙公司, 丙公司 across >=3 dimensions!
        gang = next(c for c in res.findings_candidates if c['kind'] == 'gang_cluster')
        self.assertEqual(gang['subjects'], ['丙公司', '乙公司', '甲公司'])
        self.assertGreaterEqual(len(gang['dimensions']), 3)


class Phase2ApiForensicsTests(P3ApiTests):
    def test_p2_1_compare_file_metadata_surfaces_rsid_image_hash_and_timestamp(self):
        from backend.tools.file_metadata import compare_file_metadata, read_metadata_source
        shared_rsids = ['00A1B2C3', '00D4E5F6', '11223344', '55667788', '99AABBCC', 'DDEEFF00']
        shared_img = b'\x89PNG\r\n\x1a\n' + b'Z' * 3000
        raw_a = _docx_with_forensics('投标文件甲', author='作者甲', modified='2026-09-01T10:00:00Z', rsids=shared_rsids, media={'seal.png': shared_img})
        raw_b = _docx_with_forensics('投标文件乙', author='作者乙', modified='2026-09-01T10:03:00Z', rsids=shared_rsids, media={'seal2.png': shared_img})
        self.client.post(f'/api/cases/{self.cid}/files', files=[
            ('files', ('a.docx', raw_a, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
            ('files', ('b.docx', raw_b, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
        ])
        files = self.client.get(f'/api/cases/{self.cid}').json()['files']
        for f, bidder in zip(files, ('甲公司', '乙公司')):
            self.client.put(f"/api/cases/{self.cid}/files/{f['id']}/role", json={'role': 'bid', 'bidder_id': bidder})
        docs = [{'id': f['id'], 'name': f['name'], 'kind': '.docx', 'bidder_id': b, 'role': 'bid', 'lot_id': 'L01'} for f, b in zip(files, ('甲公司', '乙公司'))]
        res = compare_file_metadata(self.cid, docs, revision=1)
        fields = {c['field'] for c in res.findings_candidates}
        self.assertIn('word_rsid', fields)
        self.assertIn('embedded_image_hash', fields)
        self.assertIn('timestamp_proximity', fields)
        # Forensic evidence IDs resolve cleanly via read_metadata_source, and tampered IDs are rejected.
        rsid_cand = next(c for c in res.findings_candidates if c['field'] == 'word_rsid')
        valid_id = rsid_cand['evidence_ids'][0]
        resolved = read_metadata_source(self.cid, valid_id)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved['field'], 'word_rsid')
        tampered_id = valid_id[:-1] + ('0' if valid_id[-1] != '0' else '1')
        self.assertIsNone(read_metadata_source(self.cid, tampered_id))


if __name__ == '__main__':
    unittest.main()
