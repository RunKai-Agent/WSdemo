import unittest
from backend.tools.business_assessment import assess
class BusinessBoundaryTests(unittest.TestCase):
 def candidate(self,**kw):
  return {'lot_id':'L','identity_key':'person1','current_assignment_verified':True,'relation':'identifier_match','subjects':['A','B'],'roles':['项目经理','技术负责人'],'sources':['a','b'],**kw}
 def assess(self,candidates,tool='screen_management_members',**kw):
  return assess({'case_id':'C','material_revision':1,'results':[{'tool':tool,'status':'ok','findings_candidates':candidates,**kw}]},lambda eid:True)
 def test_same_identity_different_lots_not_merged(self):
  self.assertEqual(self.assess([self.candidate(),self.candidate(lot_id='L2')])['issue_count'],2)
 def test_different_identity_not_merged_by_name(self):
  self.assertEqual(self.assess([self.candidate(subject_names=['同名','同名']),self.candidate(identity_key='person2',subject_names=['同名','同名'])])['issue_count'],2)
 def test_role_bindings_not_swapped(self):
  self.assertEqual(self.assess([self.candidate(),self.candidate(roles=['技术负责人','项目经理'])])['issue_count'],2)
 def test_historical_person_not_current_assignment(self):
  self.assertEqual(self.assess([self.candidate(current_assignment_verified=False)])['issue_count'],0)
 def test_same_person_many_attachments_aggregate_sources(self):
  a=self.assess([self.candidate(),self.candidate(sources=['c','d'])]);self.assertEqual(a['issue_count'],1);self.assertEqual(a['issues'][0]['evidence_ids'],['a','b','c','d'])
 def test_pair_relations_do_not_become_clique(self):
  a=self.assess([self.candidate(),self.candidate(subjects=['B','C'])]);self.assertEqual(a['issue_count'],2);self.assertFalse(any(set(i['subjects'])=={'A','C'} for i in a['issues']))
 def test_weak_text_price_history_and_metadata_are_retained(self):
  for tool in ('compare_documents','analyze_quote_pattern','screen_history','compare_file_metadata'):
   a=self.assess([{'text':'共同标题','sources':['a','b']}],tool);self.assertEqual(a['issue_count'],0);self.assertEqual(a['observations'][0]['status'],'needs_investigation')
 def test_template_exclusion_keeps_both_sources(self):
  a=self.assess([],tool='compare_documents',exclusions=[{'document':'a','template':'t','text':'共同要求'}]);self.assertEqual(a['issue_count'],0);self.assertEqual(a['observations'][0]['status'],'explained');self.assertEqual(a['observations'][0]['evidence_ids'],['a','t'])
 def test_no_identity_scope_is_not_promoted(self):
  for change in ({'lot_id':''},{'identity_key':''},{'current_assignment_verified':False},{'relation':'name_match_needs_review'}):self.assertEqual(self.assess([self.candidate(**change)])['issue_count'],0)
