import unittest
from unittest.mock import patch

from backend.material_analysis import adjudication, coordination, investigation


class QuoteCoordinationTests(unittest.TestCase):
    def documents(self, meeting=None, right_lot='D7', scope_text='江桥智慧设备采购项目'):
        if meeting is None:
            meeting = '2027-03-05 内部邮件：柏川智能有限公司与朔宁机电有限公司双方约定报价，后者维持较高报价并配合投标。'
        sources = []

        def add(file, role, bidder, lot, lines):
            for line in lines:
                sources.append({'file_id': file, 'role': role, 'bidder': bidder, 'lot': lot,
                                'ref': f'material:{len(sources)}', 'text': line, 'page': 1})

        add('x', 'bid', '柏川智能有限公司', 'D7', [
            '江桥智慧设备采购项目', '项目编号 JQ-2027-19 标段 D7 投标截止2027-03-12', '投标总价 673100元'])
        add('y', 'bid', '朔宁机电有限公司', right_lot, [
            '江桥智慧设备采购项目', f'项目编号 JQ-2027-19 标段 {right_lot} 投标截止2027-03-12',
            '投标总价 716400元'])
        add('z', 'supplement', None, '', [scope_text, meeting])
        return sources

    def test_explicit_agreement_with_renamed_parties_no_fee_or_exact_price(self):
        proposal, = coordination.find_candidates(self.documents())
        self.assertTrue(proposal['established'])
        self.assertEqual(proposal['lot_id'], 'D7')
        self.assertEqual(proposal['subjects'], ['朔宁机电有限公司', '柏川智能有限公司'])
        self.assertNotIn('费用', proposal['reason'])

    def test_disjoint_lots_and_conflicting_project(self):
        self.assertFalse(coordination.find_candidates(self.documents(right_lot='D9')))
        self.assertFalse(coordination.find_candidates(self.documents(scope_text='项目编号 OTHER-102')))

    def test_generic_amounts_public_requirement_and_late_meeting(self):
        for text in (
            '2027-03-05 柏川智能有限公司报价673100元；朔宁机电有限公司报价716400元。',
            '2027-03-05 统一发布：柏川智能有限公司、朔宁机电有限公司，禁止陪标或协调报价。',
            '2027-03-05 如柏川智能有限公司成交，朔宁机电有限公司配合投标费用按29000元结算。',
            '2027-03-15 邮件：柏川智能有限公司与朔宁机电有限公司双方约定报价。',
        ):
            with self.subTest(text=text):
                self.assertFalse(coordination.find_candidates(self.documents(text)))

    def test_missing_scope_or_chronology_does_not_form_risk(self):
        proposal, = coordination.find_candidates(self.documents(scope_text='待核验附件'))
        self.assertFalse(proposal['established'])
        self.assertIn('标段', proposal['missing'][0])
        proposal, = coordination.find_candidates(self.documents(
            '邮件：柏川智能有限公司与朔宁机电有限公司双方约定报价。'))
        self.assertFalse(proposal['established'])
        self.assertIn('日期', proposal['missing'][0])

    def test_publication_requires_independent_review_and_citations_from_both_bidders(self):
        docs = self.documents()
        proposal, = coordination.find_candidates(docs)
        task = {'inputs': {'publication': 'fact', 'coordination': True}, 'material_revision': 4}
        row = {'stable_key': 'fact', 'revision': 4, 'payload': {'coordination': proposal}}
        quotes = [{'evidence_id': d['ref'], 'quote': d['text']} for d in docs if d['ref'] in proposal['evidence_ids']]
        by_ref = {d['ref']: d for d in docs}
        answer = {'status': 'supported', 'facts': quotes}
        accepted = {'valid': True, 'risk_valid': True}
        with (patch('backend.material_analysis.jobs.get', return_value={'input_key': 'active'}),
              patch('backend.material_analysis.store.current', return_value=[row]),
              patch('backend.material_analysis.store.verify', return_value=True),
              patch('backend.agent.claim_validation.source_text', side_effect=lambda cid, ref: by_ref[ref]['text']),
              patch.object(adjudication, 'documents', side_effect=lambda cid, refs: [by_ref[ref] for ref in refs])):
            self.assertEqual(adjudication.model_gate('case', task, answer, accepted)['decision'], 'risk')
            self.assertEqual(adjudication.model_gate('case', task, answer, {'valid': True})['decision'], 'incomplete')
            omitted = [q for q in quotes if by_ref[q['evidence_id']]['file_id'] != 'y']
            self.assertEqual(adjudication.model_gate('case', task, {**answer, 'facts': omitted}, accepted)['decision'], 'incomplete')

    def test_same_two_bidders_quote_approval_question_belongs_to_primary_task(self):
        proposal, = coordination.find_candidates(self.documents())
        task = {'inputs': {'coordination': True}, **proposal}
        refs = proposal['evidence_ids'][:2]
        self.assertTrue(investigation.grouped_coordination(refs,
            '朔宁机电有限公司与柏川智能有限公司的报价审批流程及形成时间能否相互核对', [task]))
        self.assertFalse(investigation.grouped_coordination(refs,
            '朔宁机电有限公司与柏川智能有限公司是否使用同一付款账户', [task]))
