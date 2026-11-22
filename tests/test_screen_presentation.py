import unittest,copy
from backend.tools.screen_presentation import summarize
class PresentationTests(unittest.TestCase):
 def snapshot(self,groups=(),**assessment):
  return {'case_id':'C','material_revision':1,'assessment':{'issues':[],'observations':[],'checks':[],'gaps':[],'status':'partial',**assessment},'results':list(groups)}
 def test_completed_with_gaps_is_completed(self):
  a=summarize(self.snapshot([{'tool':'screen_bid_handlers','status':'needs_input','warnings':['单条事实仅供人工复核；无数据不代表无风险']}]))
  self.assertEqual(a['execution_label'],'规则初筛已完成');self.assertEqual(a['gap_count'],1);self.assertEqual(a['tasks'][0]['summary'],'缺少可核对的办理人资料')
 def test_basis_pairs_deduplicate_by_file(self):
  groups=[]
  for a,b in [('a','b'),('a','c'),('b','c')]:
   groups.append({'tool':'analyze_quote_pattern','status':'needs_input','inputs':{'a':a,'b':b},'warnings':['报价口径未明确 8条'],'exclusions':[{'files':{'a':{'id':a},'b':{'id':b}},'reason_details':[{'code':'price_basis_missing','sides':['a','b']}]}]})
  v=summarize(self.snapshot(groups));self.assertEqual(v['gap_count'],1);self.assertEqual(v['tasks'][0]['file_ids'],['a','b','c']);self.assertIn('3份报价表',v['tasks'][0]['summary']);self.assertNotIn('5条',str(v))
 def test_generic_scope_and_coverage_are_not_operator_tasks(self):
  a=summarize(self.snapshot([{'tool':'compare_documents','status':'ok','warnings':['文本一致仅为线索，需人工复核','全部重复位置以压缩目录保留']},{'tool':'inspect_mixed_documents','status':'partial','warnings':['仅核查明确字段，印章可能未覆盖']}],procurement_context={'regime':'unknown','method':'unknown'}))
  self.assertEqual(a['gap_count'],0);self.assertEqual(a['execution_state'],'completed')
 def test_real_issue_is_specific_even_with_unknown_regime(self):
  issue={'id':'i','rule_id':'R02','title':'拟派管理人员身份一致','subjects':['甲','乙'],'evidence_ids':['a','b'],'reason':'已核对身份','lot_id':'L'}
  a=summarize(self.snapshot(issues=[issue]));self.assertEqual(a['issue_count'],1);self.assertEqual(a['issues'][0]['summary'],'甲、乙：本次拟派管理人员身份一致')
 def test_clues_are_concrete_not_raw_overlap_count(self):
  obs=[{'id':'x','tool':'compare_documents','status':'needs_investigation','candidate':{'text':'标题相同'},'evidence_ids':['a','b']},{'id':'y','tool':'screen_management_members','status':'needs_investigation','subjects':['甲','乙'],'candidate':{'relation':'name_match_needs_review','subject_names':['张三','张三']},'evidence_ids':['c','d']}]
  a=summarize(self.snapshot(observations=obs));self.assertEqual(a['clue_count'],1);self.assertIn('张三',a['clues'][0]['summary'])
 def test_projection_does_not_modify_old_snapshot(self):
  s=self.snapshot([{'tool':'compare_documents','status':'partial','warnings':['旧覆盖语义']}]);before=copy.deepcopy(s);summarize(s);self.assertEqual(s,before)
 def test_failed_check_is_task_not_unfinished_execution(self):
  v=summarize(self.snapshot([{'tool':'compare_documents','status':'error','warnings':['工具失败']}]))
  self.assertEqual(v['execution_state'],'completed');self.assertEqual(v['tasks'][0]['action'],'retry')
 def test_explained_issue_is_not_counted(self):
  v=summarize(self.snapshot(issues=[{'id':'i','investigation_status':'explained'}]));self.assertEqual(v['issue_count'],0)
 def test_specific_imported_subject_is_a_clue_not_hidden_warning(self):
  obs={'id':'s','tool':'screen_bid_handlers','status':'needs_investigation','subjects':['甲','乙'],'candidate':{'relation':'shared_account_needs_review'},'evidence_ids':['s1','s2']}
  value=summarize(self.snapshot(observations=[obs]));self.assertEqual(value['issue_count'],0);self.assertEqual(value['clue_count'],1);self.assertIn('相同账号',value['clues'][0]['summary'])

 def test_formula_only_qualifies_text_match_when_inside_the_match(self):
  ordinary='临时排水采用现场通用组织措施。'
  formula='68.5×37.2=2548.70'
  excerpt=ordinary+formula
  sources={ref:{'excerpt':excerpt,'bidder_id':bidder,'file_id':ref} for ref,bidder in [('a','甲'),('b','乙')]}
  group={'tool':'compare_documents','status':'ok','contract':{'parties':[
   {'file_id':ref,'bidder':row['bidder_id'],'lot_id':'L'} for ref,row in sources.items()]}}
  def presentation(text):
   item={'left':'a','right':'b','left_span':[0,len(text)],'right_span':[0,len(text)],'text':text}
   return summarize(self.snapshot([{**group,'findings_candidates':[item]}]),sources.get)
  self.assertEqual(presentation(ordinary)['clue_count'],0)
  grounded=presentation(excerpt)
  self.assertEqual(grounded['clue_count'],1)
  self.assertTrue(grounded['clues'][0]['fact_key'])
