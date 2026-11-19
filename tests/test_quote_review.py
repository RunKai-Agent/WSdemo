"""A verified quotation comparison must survive an inconclusive cause review."""
import json
import unittest
from unittest.mock import Mock, patch

from backend.agent.quote_review import complete

class QuoteReviewTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {'a': 'left', 'b': 'right'}
        self.task = {'id': 'task', 'inputs': self.inputs, 'subjects': ['甲', '乙'], 'lot_id': 'B2'}
        snapshot = {'snapshot_key': 'a'*64, 'results': [{'tool': 'analyze_quote_pattern', 'inputs': self.inputs}]}
        self.run = {'id': 'run', 'case_id': 'case', 'material_revision': 8, 'screen_json': json.dumps(snapshot)}
        rows = [{'a_source': f'a{i}', 'b_source': f'b{i}', 'code': str(i), 'unit': '项',
                 'currency': 'CNY', 'price_basis': 'unit_price', 'a_amount': str(i+10),
                 'b_amount': str(i+18), 'difference_match': True}
                for i in range(60)]
        self.result = {'status': 'ok', 'reused_snapshot': snapshot['snapshot_key'],
                       'metrics': {'valid_count': 60, 'items': rows, 'difference_median': '8'},
                       'evidence_ids': [row[key] for row in rows for key in ('a_source','b_source')],
                       'findings_candidates': [{'patterns': ['固定差额']}]}

    def test_checked_quote_table_is_retained_when_cause_is_unknown(self):
        # Even if the model proposes a missing file, the verified comparison is the factual result.
        model = Mock(return_value={'source_ids': ['material:x'], 'explanation': '', 'missing': ['双方报价表']})
        with (patch('backend.agent.quote_review.execute', return_value=self.result),
              patch('backend.agent.quote_review.explanation_sources', return_value={'material:x': {'text': '统一工程量'}}),
              patch('backend.agent.store.check_run')):
            value = complete(self.run, self.task, model)
        self.assertEqual(value['status'], 'supported')
        self.assertFalse(value['unresolved'])
        self.assertIn('60 项呈固定差额', value['stop_reason'])
        self.assertIn('尚无法解释', value['stop_reason'])
        self.assertEqual(value['support'][1:3], ['a0','b0'])
        ctx = model.call_args.args[2]
        self.assertEqual(ctx['valid_count'], 60)
        self.assertEqual(len(ctx['rows']), 3)
        self.assertEqual(ctx['rows'][0]['b_source'], 'b0')

    def test_invalid_source_or_snapshot_is_a_read_failure_without_material_request(self):
        for result in ({'status':'error'}, {**self.result,'reused_snapshot':'stale'},
                       {**self.result,'evidence_ids':self.result['evidence_ids'][:-1]}):
            with self.subTest(result=result.get('reused_snapshot')):
                with patch('backend.agent.quote_review.execute', return_value=result):
                    value = complete(self.run, self.task, Mock())
                self.assertEqual(value['status'], 'incomplete')
                self.assertIn('暂无法核验', value['stop_reason'])
                self.assertFalse(value['unresolved'])
