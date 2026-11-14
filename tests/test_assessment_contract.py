import unittest
from backend.tools.assessment_contract import RULES,observations,references
class ContractTests(unittest.TestCase):
 def test_seven_rule_families_have_requirements(self):
  self.assertEqual(set(RULES),{f'R{i:02}' for i in range(1,8)})
  self.assertTrue(all(v[1] for v in RULES.values()))
 def test_raw_observations_are_not_issues(self):
  value=observations({'case_id':'c','material_revision':2,'results':[{'tool':'compare_documents','findings_candidates':[{'left':'a','right':'b','text':'共同标题'}]}]})[0]
  self.assertEqual(value['status'],'needs_investigation');self.assertEqual(value['evidence_ids'],['a','b'])
 def test_quote_field_sources_not_lost(self):
  self.assertEqual(references({'items':[{'a_field_sources':{'quantity':'q','amount':'a'},'b_source':'b'}]}),['a','b','q'])
 def test_case_changes_identity(self):
  s={'case_id':'a','material_revision':1,'results':[{'tool':'compare_file_metadata','findings_candidates':[{'sources':['e']}]}]}
  self.assertNotEqual(observations(s)[0]['id'],observations({**s,'case_id':'b'})[0]['id'])
