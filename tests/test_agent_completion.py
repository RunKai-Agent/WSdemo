"""Targeted behavioral checks for the approved Agent completion contract."""
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from types import SimpleNamespace
from test_p4_agent import AgentTests
from backend.agent import budget,store,graph
from backend.agent.user_result import build
from backend.agent.model import call_json
from backend.agent.context import request_context
from backend.db import db

class CompletionTests(AgentTests):
 def test_plain_general_screen_has_no_model_task(self):
  self.add('甲.txt','项目名称：道路工程\n投标人：甲','bid','甲');self.add('乙.txt','项目名称：道路工程\n投标人：乙','bid','乙')
  rid=store.create(self.cid)
  with patch.object(graph,'call_json',side_effect=AssertionError('must not call model')):result=graph.run_graph(rid)
  self.assertEqual(store.run_row(rid)['status'],'completed');self.assertEqual(result['final']['basis'],'rules_only');self.assertEqual(store.run_row(rid)['model_calls'],0)
 def test_explicit_focus_survives_empty_screen(self):
  self.add('材料.txt','关于道路施工的记录','supplement');rid=store.create(self.cid,'核对材料内容')
  state=graph.load_screen({'run_id':rid});self.assertEqual(state['hypotheses'][0]['task_kind'],'request')
 def test_atomic_budget_and_persistent_unknown_reservations(self):
  self.seed();rid=store.create(self.cid)
  def attempt(_):
   try:return budget.reserve(rid,15000)
   except budget.BudgetStop:return None
  with ThreadPoolExecutor(max_workers=2) as pool:ids=[x for x in pool.map(attempt,range(10)) if x]
  self.assertEqual(len(ids),7)
  with db() as c:self.assertEqual(c.execute('SELECT SUM(charged) FROM agent_budget_reservations WHERE run_id=?',(rid,)).fetchone()[0],119000)
  with self.assertRaises(budget.BudgetStop):budget.reserve(rid,15000)
  budget.settle(ids[0],None)
  with self.assertRaises(budget.BudgetStop):budget.reserve(rid,15000)
  budget.settle(ids[0],{'input_tokens':100,'output_tokens':20});self.assertTrue(budget.reserve(rid,15000))
 def test_resume_does_not_reset_budget_and_extension_is_explicit(self):
  self.seed();rid=store.create(self.cid)
  for _ in range(20):budget.settle(budget.reserve(rid,10),{'input_tokens':10,'output_tokens':1})
  store.update(rid,status='recoverable',error_code='investigation_limit')
  key=build(store.run_row(rid))['continuation_key']
  with patch('backend.api.agent.submit') as submit:
   self.assertEqual(self.client.post(f'/api/runs/{rid}/resume',json={'note':''}).status_code,409)
   self.assertEqual(self.client.post(f'/api/runs/{rid}/resume',json={'continue_budget':True,'continuation_key':key}).status_code,202)
   self.assertEqual(self.client.post(f'/api/runs/{rid}/resume',json={'continue_budget':True,'continuation_key':key}).status_code,409)
   self.assertEqual(submit.call_count,1)
  self.assertTrue(budget.reserve(rid,10))
 def test_large_prompt_blocked_before_request_and_max_output_set(self):
  self.seed();rid=store.create(self.cid)
  with patch('backend.agent.model.ChatOpenAI') as model:
   with self.assertRaisesRegex(budget.BudgetStop,'context_budget'):call_json(rid,'test',{'large':'x'*17000})
   model.return_value.invoke.assert_not_called()
   model.return_value.invoke.return_value=SimpleNamespace(content='{"ok":true}',usage_metadata={'input_tokens':20,'output_tokens':3},response_metadata={})
   self.assertTrue(call_json(rid,'test',{})['ok']);self.assertEqual(model.call_args.kwargs['max_tokens'],2000)
 def test_compacts_catalog_without_losing_current_sources_or_recharging(self):
  self.seed();rid=store.create(self.cid)
  context={'phase':'planning','sources':[{'source':'a','text':'原文'}],'already_explained':[{'sources':['material:'+str(i).zfill(32) for i in range(5000)]}]}
  with patch('backend.agent.model.ChatOpenAI') as model:
   model.return_value.invoke.return_value=SimpleNamespace(content='{"ok":true}',usage_metadata={'input_tokens':30,'output_tokens':5},response_metadata={})
   self.assertTrue(call_json(rid,'test',context)['ok'])
   sent=json.loads(model.return_value.invoke.call_args.args[0][1].content)
   self.assertEqual(sent['sources'],context['sources']);self.assertNotIn('already_explained',sent)
   self.assertTrue(call_json(rid,'test',context)['ok'])
   self.assertEqual(model.return_value.invoke.call_count,1)
  self.assertEqual(store.run_row(rid)['input_tokens'],30)
 def test_reviewed_catalog_checks_exact_pairs_not_entire_group(self):
  from backend.material_analysis.investigation import explained_source_sets
  row={'state':'explained','payload':{'comparison_catalog':{'version':'semantic-pairs-v1','sources':['a','b','c','d'],'pairs':[[0,1,.9],[2,3,.8]]}},'evidence_ids':['a','b','c','d']}
  self.assertEqual(explained_source_sets([row],{'a','b','c'}),[{'a','b'}])
  self.assertEqual(explained_source_sets([row],{'a','c'}),[])
 def test_most_recent_evidence_page_is_sent_with_accurate_cursor(self):
  self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state))
  eid=state['hypotheses'][0]['evidence_ids'][0]
  state.update(tool_history=[{'evidence_ids':[eid]}],read_ranges={eid:[[0,1600],[1600,3200]]})
  text='甲'*1600+'乙'*1600+'丙'*100
  with patch('backend.agent.context.source_text',return_value=text):ctx=request_context(state,phase='planning')
  self.assertEqual(ctx['source_excerpts'][eid],'乙'*400)
  self.assertEqual(ctx['source_pages'][eid]['next_offset'],2000)

 def test_finite_repair_even_with_distinct_invalid_responses(self):
  self.seed();rid=store.create(self.cid);s={'run_id':rid,**graph.load_screen({'run_id':rid})};s.update(graph.select_task(s))
  with patch.object(graph,'call_json',side_effect=[{'outcomes':[]},{'outcomes':[{'bogus':1}]}]) as model:
   with self.assertRaisesRegex(ValueError,'invalid_model_output'):graph.final_node(s)
   self.assertEqual(model.call_count,2)
 def test_user_summary_includes_explained_missing_and_partial(self):
  run={'status':'cancelled','material_revision':2,'final_json':None}
  tasks=[{'id':'a','status':'explained','statement':'甲项','stop_reason':'原文已有合理解释','counterevidence':['e'],'unresolved':[]},{'id':'b','status':'needs_materials','statement':'乙项','stop_reason':'缺付款方字段','unresolved':['补充付款方字段']}]
  value=build(run,tasks);self.assertIn('不能据此判断整个项目无异常',value['summary']);self.assertEqual(value['missing'],['补充付款方字段']);self.assertEqual(value['completed'],1);self.assertEqual(len(value['items']),2)
 def test_planning_context_compact_without_losing_source_addressability(self):
  fid=self.add('长原文.txt','这是应分页读取的材料原文。'*300,'supplement');self.seed();rid=store.create(self.cid);s={'run_id':rid,**graph.load_screen({'run_id':rid})};s.update(graph.select_task(s))
  with db() as c:eid=c.execute('SELECT id FROM evidence_records WHERE file_id=?',(fid,)).fetchone()[0]
  s['tool_history']=[{'evidence_ids':[eid]}];full=request_context(s);small=request_context(s,phase='planning')
  self.assertLess(len(json.dumps(small,ensure_ascii=False).encode()),len(json.dumps(full,ensure_ascii=False).encode()));self.assertIn('query_tool',small['source_index'])
 def test_pair_computation_reuses_initial_snapshot(self):
  a,b,_=self.seed();rid=store.create(self.cid)
  from backend.agent.tools import execute,Action
  with patch('backend.agent.tools.compare_documents',side_effect=AssertionError('duplicate compare')):
   result=execute(rid,Action(tool='check_template_overlap',file_a=a,file_b=b))
  self.assertTrue(result['reused_snapshot']);self.assertEqual(store.run_row(rid)['tool_calls'],0)

 def test_new_supplement_sources_are_prefilled_for_existing_request(self):
  original=self.add('初始说明.txt','本页没有付款方名称','supplement');self.seed()
  supplement=self.add('付款方补充.txt','付款方名称：合成甲公司','supplement')
  from backend.tools.service import screen_case
  screen_case(self.cid)
  with db() as c:
   old=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE file_id=?',(original,))]
   new=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE file_id=?',(supplement,))]
  rid=store.create(self.cid,'核对付款方名称',old);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state));context=request_context(state,phase='planning')
  self.assertTrue(any(eid in context['source_excerpts'] for eid in new));self.assertIn('合成甲公司',''.join(context['source_excerpts'].values()))
 def test_technical_review_failure_is_not_a_material_request(self):
  self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state));ctx=request_context(state,phase='conclusion');task=next(t for t in state['hypotheses'] if t['id'] in state['active_ids']);eid=next(iter(ctx['source_excerpts']))
  outcome={'outcomes':[{'hypothesis_id':task['id'],'status':'explained','reason':'合成验证','facts':[],'normal_checks':[{'evidence_id':eid,'quote':ctx['source_excerpts'][eid][:20]}],'remaining':[]}]}
  with patch.object(graph,'call_json',side_effect=[outcome,{'reviews':[]} ]):result=graph.final_node(state)
  item=next(h for h in result['hypotheses'] if h['id']==task['id']);self.assertEqual(item['status'],'incomplete');self.assertNotEqual(item['status'],'needs_materials')

 def test_planning_preserves_three_conclusion_requests(self):
  self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state))
  for _ in range(17):budget.settle(budget.reserve(rid,10),{'input_tokens':10,'output_tokens':1})
  with patch('backend.agent.model.ChatOpenAI') as model:
   result=graph.plan(state);model.return_value.invoke.assert_not_called()
  self.assertEqual(result['action']['tool'],'finish');self.assertEqual(store.run_row(rid)['model_calls'],17)
  self.assertTrue(budget.reserve(rid,10,phase='conclusion'))
 def test_supplement_fact_can_close_after_literal_and_independent_review(self):
  fid=self.add('补充说明.txt','付款方名称：合成甲公司。','supplement');self.seed();rid=store.create(self.cid,'核对补充说明列出的付款方名称')
  state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state));ctx=request_context(state,phase='conclusion');task=next(h for h in state['hypotheses'] if h['id'] in state['active_ids'])
  with db() as c:eid=c.execute('SELECT id FROM evidence_records WHERE file_id=?',(fid,)).fetchone()[0]
  self.assertIn(eid,ctx['source_excerpts']);quote={'evidence_id':eid,'quote':'付款方名称：合成甲公司。'}
  outcome={'outcomes':[{'hypothesis_id':task['id'],'status':'supported','reason':'新增补充说明已列明付款方名称，仅核对上传记录明示事实。','facts':[quote],'normal_checks':[quote],'remaining':[]}]}
  with patch.object(graph,'call_json',side_effect=[outcome,{'reviews':[{'hypothesis_id':task['id'],'valid':True,'remaining':[]}]}]) as model:result=graph.final_node(state)
  self.assertEqual(model.call_count,2);self.assertEqual(next(h for h in result['hypotheses'] if h['id']==task['id'])['status'],'supported')
