import copy,unittest
from backend.tools.screen_conclusion import conclusion
from backend.tools.operator_details import common_header
from backend.tools.screen_presentation import summarize
from backend.tools.assessment_contract import observations
from backend.agent.hypotheses import build

class ClearConclusionTests(unittest.TestCase):
 def healthy(self):return {'results':[{'tool':'compare_documents','status':'ok','coverage':{'complete':True}}],'presentation':{'clue_count':0,'tasks':[]}}
 def check(self,s=None,**kwargs):return conclusion(s or self.healthy(),kwargs.pop('job',{'status':'completed'}),kwargs.pop('base','completed'),kwargs.pop('risks',0),kwargs.pop('gaps',0),**kwargs)
 def test_complete_zero_risk_is_scoped_green(self):
  r=self.check();self.assertTrue(r['eligible']);self.assertIn('本次检查范围',r['title'])
 def test_running_stale_failed_gap_and_clue_cannot_be_green(self):
  for opts in ({'job':{'status':'running'}},{'base':'running'},{'job':{'status':'failed'}},{'stale':True},{'risks':1},{'gaps':1},{'incomplete':1}):self.assertFalse(self.check(**opts)['eligible'],opts)
  s=self.healthy();s['presentation']['clue_count']=1;self.assertEqual(self.check(s)['state'],'pending_review')
 def test_raw_failure_partial_and_retry_cannot_be_green(self):
  for g in ({'tool':'compare_documents','status':'error'},{'tool':'compare_documents','status':'partial'},{'tool':'compare_documents','status':'needs_input'},{'tool':'compare_documents','status':'ok','coverage':{'complete':False}}):
   s=self.healthy();s['results']=[g];self.assertFalse(self.check(s)['eligible'])
  s=self.healthy();s['presentation']['tasks']=[{'action':'retry'}];self.assertFalse(self.check(s)['eligible'])
 def test_absent_optional_family_is_declared_not_fabricated_gap(self):
  s=self.healthy();s['results'].append({'tool':'screen_history','status':'needs_input'})
  r=self.check(s);self.assertTrue(r['eligible']);self.assertIn('历史投标记录',r['unchecked'])
 def test_quote_scope_distinguishes_absent_materials_from_incomplete_comparison(self):
  s=self.healthy()
  quote={'tool':'analyze_quote_pattern','status':'needs_input','warnings':['至少需要两份绑定投标人的报价材料']}
  s['results'].append(quote)
  result=self.check(s,quote_materials_present=False)
  self.assertTrue(result['eligible'])
  self.assertIn('报价比较（未上传投标报价材料）',result['unchecked'])
  for present in (True,None):
   result=self.check(s,quote_materials_present=present)
   self.assertFalse(result['eligible'])
   self.assertIn('报价比较尚未完成',result['title'])
  quote['coverage']={'source_validation_failed':True}
  self.assertFalse(self.check(s,quote_materials_present=False)['eligible'])
 def test_supplied_incomplete_personnel_still_blocks_green(self):
  s=self.healthy();s['results'].append({'tool':'screen_bid_handlers','status':'needs_input','coverage':{'input_records':2}});self.assertFalse(self.check(s)['eligible'])
 def test_declared_field_scope_is_not_a_failed_check_but_truncation_is(self):
  s=self.healthy();s['results'].append({'tool':'inspect_mixed_documents','status':'partial','coverage':{'blocks':12},'warnings':['仅核查可识别的明确字段']});self.assertTrue(self.check(s)['eligible'])
  s['results'][-1]['coverage']['candidate_limit']=200;self.assertFalse(self.check(s)['eligible'])

 def test_management_record_count_does_not_invent_authorization_gap(self):
  s=self.healthy();s['results'].append({'tool':'screen_bid_handlers','status':'needs_input','coverage':{'input_records':6,'eligible':0}})
  r=self.check(s);self.assertTrue(r['eligible']);self.assertIn('办理人授权资料',r['unchecked'])

class CoverClassificationTests(unittest.TestCase):
 context='桐溪市南站片区道路与排水整治工程\n项目编号 TX-NZ-2026-023 标段 L01 投标截止2026年9月18日'
 def test_actual_cover_fields_and_titles_are_general(self):
  for text in ['模拟工程资料 仅供测试','桐溪市南站片区道路与排水整治工程','投标文件 商务技术卷','项目编号 TX-NZ-2026-023 标段 L01 投标截止2026年9月18日']:
   self.assertTrue(common_header(text,self.context),text)
 def test_wrong_project_code_and_substantive_appendix_remain_candidates(self):
  for text in ['项目编号：WRONG-123','项目名称：另一地区道路工程','投标文件采用特殊配比17×23=398','项目编号 TX-NZ-2026-023\n运输费17×23=398','模拟工程资料仅供测试但共同报价由甲方统一确定']:
   self.assertFalse(common_header(text,self.context),text)
 def snapshot(self):
  item={'text':'封面共同字段','length':72,'left':'a','right':'b','sources':['a','b'],'content_group_id':'x'}
  s={'case_id':'C','material_revision':1,'results':[{'tool':'compare_documents','status':'ok','inputs':{'a':'f1','b':'f2'},'findings_candidates':[item]}]}
  s['assessment']={'issues':[],'observations':observations(s)};return s
 def test_general_classification_is_shared_by_counts_cards_and_agent(self):
  s=self.snapshot();before=copy.deepcopy(s);p=summarize(s,lambda eid:{'excerpt':'投标文件 商务技术卷'})
  self.assertEqual((p['clue_count'],p['general_count']),(0,1));self.assertEqual(p['candidate_records'][0]['category'],'general')
  s['presentation']=p;self.assertFalse(build(s));s.pop('presentation');self.assertEqual(s,before)
 def test_manual_confirmed_and_real_anomaly_still_reach_agent(self):
  s=self.snapshot();s['presentation']=summarize(s,lambda eid:{'excerpt':'项目名称：道路工程'},{'x':{'decision':'confirmed'}})
  self.assertEqual(s['presentation']['clue_count'],1);self.assertTrue(build(s))
  s=self.snapshot();s['results'][0]['contract']={'parties':[{'side':'a','bidder':'甲','file_id':'f1','lot_id':'L01'},{'side':'b','bidder':'乙','file_id':'f2','lot_id':'L01'}]}
  s['results'][0]['findings_candidates'][0].update(text='运输费17×23=398，双方共同计算错误',length=20)
  def lookup(eid):return {'excerpt':'运输费17×23=398，双方共同计算错误','bidder_id':'甲' if eid=='a' else '乙','file_id':'f1' if eid=='a' else 'f2'}
  s['presentation']=summarize(s,lookup);self.assertEqual(s['presentation']['clue_count'],1);self.assertTrue(any(h['tool']=='compare_documents' for h in build(s)))
 def test_plain_repetition_stays_searchable_without_creating_agent_task(self):
  s=self.snapshot();s['presentation']=summarize(s,lambda eid:{'excerpt':'我单位接受招标文件及统一答疑的共同条件，承诺按时组织进场。'})
  self.assertEqual(s['presentation']['clue_count'],0);self.assertEqual(s['presentation']['candidate_records'][0]['category'],'observation');self.assertFalse(build(s))

class SourceQualityTests(unittest.TestCase):
 def test_invalid_or_ocr_source_never_produces_green(self):
  for record in ({'source_valid':False},{'quality_unverified':True}):
   s={'results':[{'tool':'compare_documents','status':'ok'}],'presentation':{'clue_count':0,'tasks':[],'candidate_records':[record]}}
   self.assertFalse(conclusion(s,{'status':'completed'},'completed',0,0)['eligible'])
 def test_independent_discovery_remains_enabled_without_raw_tasks(self):
  from unittest.mock import patch
  from backend.agent.graph import route_screen
  with patch('backend.material_analysis.jobs.enabled',return_value=True):self.assertEqual(route_screen({'hypotheses':[]}),'explore')
