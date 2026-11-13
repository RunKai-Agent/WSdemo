import unittest
from backend.tools.business_assessment import assess
class AssessmentTests(unittest.TestCase):
 def test_overlap_and_metadata_are_observations(self):
  result=assess({'results':[{'tool':t,'status':'ok','findings_candidates':[{'text':'标题及通用文本','sources':['a','b']}]} for t in ('compare_documents','compare_file_metadata','analyze_quote_pattern')]})
  self.assertEqual(result['issue_count'],0);self.assertEqual(len(result['observations']),3)
 def test_verified_identity_aggregates_sources(self):
  c={'relation':'identifier_match','subjects':['甲','乙'],'roles':['项目经理','项目经理'],'subject_names':['张三','张三'],'sources':['a','b']}
  result=assess({'results':[{'tool':'screen_management_members','status':'ok','findings_candidates':[c,{**c,'sources':['c','d']}]}]})
  self.assertEqual(result['issue_count'],1);self.assertEqual(result['issues'][0]['evidence_ids'],['a','b','c','d'])
 def test_name_and_partial_are_not_supported(self):
  for status,relation in [('ok','name_match_needs_review'),('partial','identifier_match')]:
   self.assertEqual(assess({'results':[{'tool':'screen_management_members','status':status,'findings_candidates':[{'relation':relation,'sources':['a','b']}]}]})['issue_count'],0)
