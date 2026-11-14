import unittest
from backend.agent.hypotheses import build,settle
class HypothesisTests(unittest.TestCase):
 def task(self):
  return build({'case_id':'c','material_revision':1,'input_rules_key':'r','results':[{'tool':'compare_documents','findings_candidates':[{'text':'相同文本'}]}]})[0]
 def test_stable_versioned_task(self):
  self.assertEqual(self.task(),self.task());self.assertEqual(self.task()['status'],'pending')
 def test_tool_success_without_content_cannot_settle(self):
  t=settle(self.task(),'supported','工具成功',support=['a'])
  self.assertEqual(t['status'],'incomplete')
 def test_explanation_needs_actual_source(self):
  self.assertEqual(settle(self.task(),'explained','模板匹配')['status'],'incomplete')
  self.assertEqual(settle(self.task(),'explained','原文模板已覆盖',counterevidence=['template'])['status'],'explained')
 def test_waiting_requires_specific_gap(self):
  with self.assertRaisesRegex(ValueError,'specific_material_gap_required'):settle(self.task(),'needs_materials','材料不足')
 def test_pending_questions_prevent_supported(self):
  self.assertEqual(settle(self.task(),'supported','核实',support=['a'],counterevidence=['b'],unresolved=['身份未核实'])['status'],'incomplete')
