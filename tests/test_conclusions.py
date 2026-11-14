import unittest
from unittest.mock import patch
from backend.agent.hypotheses import build
from backend.agent.conclusions import close
class ConclusionTests(unittest.TestCase):
 def setUp(self):
  self.tasks=build({'case_id':'C','material_revision':1,'results':[{'tool':'compare_documents','findings_candidates':[{'text':'具体方案错误参数'}]}]})
 def outcome(self,status='supported',**kw):
  return {'hypothesis_id':self.tasks[0]['id'],'status':status,'reason':'明确原文与正常解释核查','facts':[{'evidence_id':'a','quote':'具体方案错误参数'}],'normal_checks':[{'evidence_id':'b','quote':'项目要求正确参数'}],'remaining':[],**kw}
 @patch('backend.agent.conclusions.source_text',side_effect=lambda c,e:{'a':'具体方案错误参数','b':'项目要求正确参数'}[e])
 def test_supported_requires_independent_semantic_review(self,_):
  self.assertEqual(close('C',self.tasks,[self.outcome()],{'a','b'},lambda t,o:True)[0]['status'],'supported')
  self.assertEqual(close('C',self.tasks,[self.outcome()],{'a','b'},lambda t,o:False)[0]['status'],'incomplete')
 @patch('backend.agent.conclusions.source_text',return_value='不相关的真实来源')
 def test_real_source_id_with_irrelevant_quote_is_rejected(self,_):
  with self.assertRaisesRegex(ValueError,'unsupported_claim_content'):close('C',self.tasks,[self.outcome()],{'a','b'},lambda t,o:True)
 @patch('backend.agent.conclusions.source_text',return_value='具体方案错误参数')
 def test_explained_without_counter_source_stays_incomplete(self,_):
  self.assertEqual(close('C',self.tasks,[self.outcome('explained',normal_checks=[])],{'a'},lambda t,o:True)[0]['status'],'incomplete')
 def test_unhandled_tasks_are_partial_not_discarded(self):
  result=close('C',self.tasks,[],set());self.assertEqual(len(result),len(self.tasks));self.assertEqual(result[0]['status'],'incomplete')
 def test_unknown_hypothesis_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'unknown_hypothesis'):close('C',self.tasks,[self.outcome(hypothesis_id='other')],set())
