import unittest
from backend.tools.procurement_scope import detect
class ScopeTests(unittest.TestCase):
 def doc(self,text,role='tender_template'):
  return {'role':role,'blocks':[{'source':'e','text':text}]}
 def test_only_explicit_tender_context_selects_scope(self):
  c=detect([self.doc('适用制度：政府采购货物和服务；采购方式：公开招标')]);self.assertEqual(c['regime'],'government_goods_services');self.assertEqual(c['method'],'公开招标');self.assertEqual(c['evidence_ids'],['e'])
 def test_bid_document_does_not_select_regime(self):self.assertEqual(detect([self.doc('适用制度：工程招投标','bid')])['regime'],'unknown')
 def test_conflict_and_missing_do_not_guess(self):
  self.assertEqual(detect([self.doc('项目类型：工程招投标'),self.doc('项目类型：政府采购货物服务')])['regime'],'conflict');self.assertEqual(detect([])['regime'],'unknown')
 def test_optional_history_missing_does_not_fail_complete_declared_scope(self):
  from backend.tools.business_assessment import assess
  value=assess({'case_id':'c','material_revision':1,'procurement_context':{'regime':'engineering','method':'公开招标','evidence_ids':['t']},'results':[{'tool':'screen_history','status':'needs_input','warnings':['未提供可选历史记录'],'findings_candidates':[]}]},lambda e:True)
  self.assertEqual(value['status'],'completed');self.assertEqual(value['issue_count'],0);self.assertTrue(value['gaps'][0]['optional'])
 def test_invalid_scope_source_does_not_select_law_or_show_complete(self):
  from backend.tools.business_assessment import assess
  value=assess({'case_id':'c','material_revision':1,'procurement_context':{'regime':'engineering','method':'公开招标','evidence_ids':['bad']},'results':[]},lambda e:False)
  self.assertEqual(value['procurement_context']['regime'],'unknown');self.assertEqual(value['status'],'partial')
