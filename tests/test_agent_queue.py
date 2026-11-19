"""Deterministic component tests; real-model acceptance is a separate suite."""
import copy,json
from unittest.mock import patch
from test_p4_agent import AgentTests
from backend.agent import graph,store
from backend.agent.hypotheses import build
from backend.agent.context import request_context
from backend.db import db
class QueueTests(AgentTests):
 def test_common_headers_do_not_reenter_investigation_queue(self):
  _,_,_=self.seed();result=json.loads(store.run_row(store.create(self.cid)).get('screen_json') or '{}')
  from backend.tools.service import screen_case
  result=screen_case(self.cid)
  v=result['presentation'];v['candidate_records']=[{**r,'category':'general'} for r in v['candidate_records']]
  self.assertFalse([h for h in build(result) if h['tool']=='compare_documents'])
 def test_all_six_items_are_processed_without_model_or_step_quotas(self):
  self.seed();rid=store.create(self.cid);initial=graph.load_screen({'run_id':rid});base=initial['hypotheses'][0]
  tasks=[{**copy.deepcopy(base),'id':'item-'+str(i),'observation_id':'item-'+str(i)} for i in range(6)]
  state={'run_id':rid,**initial,'hypotheses':tasks}
  for i in range(6):
   state.update(graph.select_task(state));self.assertEqual(state['active_ids'],['item-'+str(i)])
   with patch.object(graph,'call_json',side_effect=self.unit_model):state.update(graph.final_node(state))
  state.update(graph.select_task(state));self.assertTrue(state['queue_complete']);state.update(graph.finish_queue(state));self.assertEqual(store.run_row(rid)['status'],'completed')
  with db() as c:self.assertEqual(c.execute('SELECT count(*) FROM agent_task_queue WHERE run_id=?',(rid,)).fetchone()[0],6)
 def test_finished_item_is_not_reselected_after_resume(self):
  self.seed();rid=store.create(self.cid);s={'run_id':rid,**graph.load_screen({'run_id':rid})};h=s['hypotheses'][0];s['hypotheses']=[{**h,'id':'done','status':'explained'},{**h,'id':'pending'}];s.update(graph.select_task(s));self.assertEqual(s['active_ids'],['pending'])
 def test_failed_before_any_request_is_never_partial_complete(self):
  self.seed();rid=store.create(self.cid)
  from backend.jobs.agent import _worker
  with patch('backend.jobs.agent.run_graph',side_effect=RuntimeError('context_budget')):_worker(rid,None,False)
  row=store.run_row(rid);self.assertEqual(row['status'],'failed');public=self.client.get('/api/runs/'+rid).json();self.assertEqual(public['display_status'],'调查未启动')
 def test_tool_error_keeps_other_items_and_marks_execution_failure(self):
  self.seed();rid=store.create(self.cid);s={'run_id':rid,**graph.load_screen({'run_id':rid})};s.update(graph.select_task(s));s.update(graph.partial_node(s));s.update(graph.finish_queue(s));self.assertEqual(store.run_row(rid)['status'],'failed');self.assertTrue(s['final']['hypotheses'])
 def test_paged_source_ranges_are_available_in_following_context(self):
  _,_,eid=self.seed();rid=store.create(self.cid);s={'run_id':rid,**graph.load_screen({'run_id':rid})};s.update(graph.select_task(s));s['read_ranges']={eid:[[1600,3200]]};ctx=request_context(s);self.assertIn(eid,ctx['source_excerpts'])
 def test_model_adapter_sends_long_input_and_records_usage(self):
  self.seed();rid=store.create(self.cid)
  from types import SimpleNamespace
  from backend.agent.model import call_json
  response=SimpleNamespace(content='{"ok":true}',usage_metadata={'input_tokens':12001,'output_tokens':4},response_metadata={'finish_reason':'stop'})
  with patch('backend.agent.model.ChatOpenAI') as client:
   client.return_value.invoke.return_value=response
   self.assertEqual(call_json(rid,'组件测试',{'text':'资料'*1000}),{'ok':True});self.assertTrue(client.return_value.invoke.called)
  self.assertEqual(store.run_row(rid)['input_tokens'],12001)
  with db() as c:self.assertGreater(len(c.execute('SELECT context_json FROM agent_model_receipts WHERE run_id=?',(rid,)).fetchone()[0]),1000)

 def test_overlapping_pages_merge_without_inventing_quote_markers(self):
  _,_,eid=self.seed();rid=store.create(self.cid);s={'run_id':rid,**graph.load_screen({'run_id':rid})};s.update(graph.select_task(s));s['read_ranges']={eid:[[0,10],[0,1600],[10,30]]};ctx=request_context(s)
  from backend.agent.claim_validation import source_text
  self.assertIn(ctx['source_excerpts'][eid],source_text(self.cid,eid));self.assertNotIn('[原文分页]',ctx['source_excerpts'][eid])
 def test_cancellation_resume_claim_clears_cancel_flag(self):
  self.seed();rid=store.create(self.cid);store.update(rid,status='cancelled',cancel_requested=1)
  with patch('backend.api.agent.submit') as submit:
   response=self.client.post('/api/runs/'+rid+'/resume',json={'note':'继续剩余调查'})
  self.assertEqual(response.status_code,202);self.assertEqual(store.run_row(rid)['cancel_requested'],0);self.assertEqual(store.run_row(rid)['status'],'queued');submit.assert_called_once()
 def test_manual_quote_confirmation_is_a_case_scoped_verified_source(self):
  fid=self.add('报价.csv','清单编码,规格,单位,报价,币种,税口径\n1,路面,项,10,CNY,含税','quote','甲')
  response=self.client.put(f'/api/cases/{self.cid}/files/{fid}/role',json={'role':'quote','bidder_id':'甲','quote_basis':'unit_price'});self.assertEqual(response.status_code,200)
  from backend.agent.shared_screen import valid_case_sources
  eid=next(e for e in valid_case_sources(self.cid) if e.startswith('annotation:'))
  self.assertTrue(graph.verify_id(self.cid,eid,{}));self.assertFalse(graph.verify_id('another-case',eid,{}));data=self.client.get(f'/api/cases/{self.cid}/evidence/{eid}').json();self.assertEqual(data['data']['price_basis'],'unit_price')

 def test_screen_calculation_source_has_literal_metrics_and_scope(self):
  self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state));ctx=request_context(state)
  from backend.agent.claim_validation import source_text
  eids=[eid for eid in ctx['source_excerpts'] if eid.startswith('screen:')]
  self.assertTrue(eids)
  for eid in eids:
   self.assertTrue(graph.verify_id(self.cid,eid,{}));self.assertFalse(graph.verify_id('other-case',eid,{}));self.assertEqual(ctx['source_excerpts'][eid],source_text(self.cid,eid));self.assertIn('待核查线索数量：',source_text(self.cid,eid));self.assertFalse(source_text(self.cid,eid).startswith('{'))

 def test_model_change_does_not_reuse_another_models_response(self):
  from types import SimpleNamespace
  from backend.agent.model import call_json
  self.seed();rid=store.create(self.cid)
  response=SimpleNamespace(content='{"ok":true}',usage_metadata={'input_tokens':3,'output_tokens':2},response_metadata={'finish_reason':'stop'})
  with patch('backend.agent.model.ChatOpenAI') as client:
   client.return_value.invoke.return_value=response
   with patch.dict('os.environ',{'OPENAI_MODEL':'model-a'}):call_json(rid,'same',{});call_json(rid,'same',{})
   with patch.dict('os.environ',{'OPENAI_MODEL':'model-b'}):call_json(rid,'same',{})
   self.assertEqual(client.return_value.invoke.call_count,2)
  with db() as c:self.assertEqual({r[0] for r in c.execute('SELECT model FROM agent_model_receipts WHERE run_id=?',(rid,))},{'model-a','model-b'})

 def test_short_cell_quote_is_valid_but_still_requires_semantic_review(self):
  from backend.agent.conclusions import Quote
  self.assertEqual(Quote(evidence_id='cell',quote='18').quote,'18')
 def test_confirming_a_missing_field_cannot_complete_a_material_gap(self):
  self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state));task=next(h for h in state['hypotheses'] if h['id'] in state['active_ids']);task['task_kind']='material_gap'
  first={'outcomes':[{'hypothesis_id':task['id'],'status':'supported','reason':'确认缺字段','facts':[],'normal_checks':[],'remaining':[]}]}
  second={'outcomes':[{'hypothesis_id':task['id'],'status':'needs_materials','reason':'报价表缺单价或合价口径','facts':[],'normal_checks':[],'remaining':['确认甲报价表为单价还是合价']}]}
  with patch.object(graph,'call_json',side_effect=[first,second]) as call:
   result=graph.final_node(state)
  self.assertEqual(call.call_count,2);self.assertEqual(next(h for h in result['hypotheses'] if h['id']==task['id'])['status'],'needs_materials')

 def test_nonadjacent_literal_lines_become_separate_reviewed_quotes(self):
  self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})};state.update(graph.select_task(state));ctx=request_context(state);eid=next(e for e in ctx['source_excerpts'] if e.startswith('screen:'));lines=ctx['source_excerpts'][eid].splitlines();task=next(h for h in state['hypotheses'] if h['id'] in state['active_ids']);task['task_kind']='screen_review'
  quotes=[{'evidence_id':eid,'quote':lines[0]+'\n'+lines[-1]}];output={'outcomes':[{'hypothesis_id':task['id'],'status':'explained','reason':'分类一致','facts':quotes,'normal_checks':quotes,'remaining':[]}]}
  with patch.object(graph,'call_json',side_effect=[output,{'reviews':[{'hypothesis_id':task['id'],'valid':True,'remaining':[]}]}]) as call:
   result=graph.final_node(state)
  self.assertEqual(call.call_count,2);review=call.call_args.args[2]['outcomes'][0];self.assertEqual([q['quote'] for q in review['facts']],[lines[0],lines[-1]]);self.assertEqual(next(h for h in result['hypotheses'] if h['id']==task['id'])['status'],'explained')

 def test_material_source_alias_can_read_an_existing_document_evidence(self):
  _,_,eid=self.seed();rid=store.create(self.cid);graph.load_screen({'run_id':rid})
  from backend.agent.tools import Action, execute
  from backend.material_analysis.store import install
  install()
  source=execute(rid,Action(tool='inspect_material_source',evidence_id=eid))
  self.assertEqual(source['status'],'ok',source)
  self.assertEqual(source['evidence']['id'],eid)
  self.assertTrue(source['evidence']['excerpt'])
  invalid=execute(rid,Action(tool='inspect_material_source',evidence_id='material:not-found'))
  self.assertEqual(invalid['status'],'error')
  self.assertFalse(invalid.get('evidence_ids'))

 def test_planner_rejects_repeat_read_even_if_alias_changes(self):
  _,_,eid=self.seed();rid=store.create(self.cid);state={'run_id':rid,**graph.load_screen({'run_id':rid})}
  state.update(graph.select_task(state))
  state['tool_history']=[{'tool':'inspect_evidence','status':'ok','offset':0,'evidence_ids':[eid],'inputs':{'evidence_id':eid}}]
  with patch.object(graph,'call_json',side_effect=[
   {'tool':'inspect_material_source','evidence_id':eid},
   {'tool':'finish','reason':'使用已核验的原文'},
  ]) as model:
   self.assertEqual(graph.plan(state)['action']['tool'],'finish')
   self.assertEqual(model.call_count,2)
