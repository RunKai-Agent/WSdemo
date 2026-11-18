import unittest,copy
from backend.tools.screen_presentation import summarize
from backend.tools.operator_details import common_header
from backend.tools.s8_identity import extract_people,screen_people
class OperatorDetailsTests(unittest.TestCase):
 def snapshot(self,text='施工方案采用专门参数和特殊工序'):
  x={'text':text,'length':len(text),'left':'a','right':'b','sources':['a','b'],'content_group_id':'content'}
  return {'case_id':'C','material_revision':1,'assessment':{'issues':[],'observations':[]},'results':[{'tool':'compare_documents','status':'ok','inputs':{'a':'f1','b':'f2'},'contract':{'parties':[{'bidder':'甲'},{'bidder':'乙'}]},'findings_candidates':[x]}]}
 def test_only_verified_header_sources_are_general(self):
  s=self.snapshot();before=copy.deepcopy(s)
  p=summarize(s,lambda e:{'excerpt':'项目名称：清岚道路工程'})
  self.assertEqual((p['clue_count'],p['general_count']),(0,1));self.assertEqual(s,before)
  p=summarize(s,lambda e:{'excerpt':'施工工法：特殊配比1比3'})
  self.assertEqual((p['clue_count'],p['general_count']),(0,0));self.assertEqual(p['candidate_records'][0]['category'],'observation')
  self.assertFalse(summarize(s,lambda e:None)['candidate_records'][0]['source_valid'])
 def test_substantive_text_not_filtered_by_header_keyword(self):
  self.assertFalse(common_header('项目名称：道路工程\n本方案采用特殊工序'))
  self.assertFalse(common_header('投标文件采用完全相同的特殊配比'))
  self.assertTrue(common_header('施工组织关键方案说明(合成演示)'))
 def test_manual_decision_changes_shared_category(self):
  s=self.snapshot();p=summarize(s,None,{'content':{'decision':'excluded','note':'共同指定内容'}})
  self.assertEqual(p['clue_count'],0);self.assertEqual(p['text_records'][0]['category'],'excluded');self.assertIn('共同指定',p['text_records'][0]['reason'])
  p=summarize(s,lambda e:{'excerpt':'项目名称：道路工程'},{'content':{'decision':'confirmed'}})
  self.assertEqual(p['clue_count'],1)
 def test_named_person_gap_has_exact_fields_and_source(self):
  record={'case_id':'C','bidder_id':'甲','lot_id':'L','role':'authorization_agent','name':'张三','original_role':'委托代理人','source_id':'a','subject_type':'person','principal':'甲','id':'r'}
  g=screen_people([record],'handler').model_dump();s={'case_id':'C','material_revision':1,'assessment':{},'results':[g]}
  p=summarize(s,lambda e:{'excerpt':'委托代理人：张三','bidder_id':'甲','file_id':'f'})
  t=p['person_tasks'][0];self.assertEqual(t['missing_fields'],['authorization_scope']);self.assertIn('张三',t['summary']);self.assertEqual(t['record_id'],'r');self.assertEqual(t['source_id'],'a');self.assertNotIn('personnel_records',[x['id'] for x in p['tasks']])
 def test_legacy_person_is_located_without_claiming_file_absence(self):
  s={'case_id':'C','material_revision':1,'assessment':{},'results':[{'tool':'screen_bid_handlers','status':'needs_input','exclusions':[{'reason':'授权关系不完整或委托主体不明确','sources':['a']}]}]}
  p=summarize(s,lambda e:{'excerpt':'委托代理人：高闻泽','bidder_id':'新禾','file_id':'f'})
  self.assertEqual(p['person_tasks'][0]['person']['name'],'高闻泽');self.assertIn('核对并关联',p['tasks'][0]['summary'])
 def test_explicit_authorization_sources_link_without_ownership_inference(self):
  d={'case_id':'C','lot_id':'L','bidder_id':'甲','blocks':[{'source':'a','text':'委托代理人：张三'},{'source':'b','text':'委托单位：甲'},{'source':'c','text':'授权事项：本次投标办理'}]}
  r=extract_people([d])[0];self.assertEqual(r['principal'],'甲');self.assertEqual(r['authorization_scope'],'本次投标办理');self.assertEqual(r['field_sources']['principal'],'b')
  d['blocks'].append({'source':'d','text':'委托代理人：李四'});self.assertTrue(all('principal' not in r for r in extract_people([d])))

 def test_identity_rules_invalidate_all_screen_cache_keys(self):
  from backend.s9.jobs import rules_key
  from unittest.mock import patch
  first=rules_key()
  with patch('backend.tools.s8_identity.VERSION','changed-identity-input-contract'):
   self.assertNotEqual(first,rules_key())
