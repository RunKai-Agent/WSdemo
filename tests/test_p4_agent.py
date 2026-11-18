import json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import backend.db.database as database
from backend.agent import store
import backend.agent.graph as graph
from backend.agent.tools import Action,execute
from backend.tools.service import screen_case
from test_p3_api import P3ApiTests
from test_p3_tools import BASE,UNIQUE

class AgentTests(P3ApiTests):
 def setUp(self):
  super().setUp();store.initialize_agent()
  self.extra=[patch.object(graph,'DATA_DIR',self.root/'data')]
  for p in self.extra:p.start()
 def tearDown(self):
  for p in self.extra:p.stop()
  super().tearDown()
 def seed(self):
  # Graph/failure/evidence tests need a concrete anomaly, not ordinary overlap.
  anomaly=UNIQUE+'运输费17×23=398。'
  self.add('模板.txt',BASE,'tender_template');a=self.add('甲.txt',BASE+'\n'+anomaly,'bid','甲');b=self.add('乙.txt',BASE+'\n'+anomaly,'bid','乙')
  screened=screen_case(self.cid);text=next(x for x in screened['results'] if x['tool']=='compare_documents');return a,b,text['findings_candidates'][0]['left']
 def unit_model(self,run_id,instruction,context):
  tasks=context.get('hypotheses') or context.get('tasks') or []
  if context.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in tasks]}
  if context.get('phase')=='conclusion':
   refs=context['source_excerpts'];eid=next(iter(refs))
   return {'outcomes':[{'hypothesis_id':h['id'],'status':'explained','reason':'受控单元测试：检查逐项状态与来源保存','facts':[],'normal_checks':[{'evidence_id':eid,'quote':refs[eid][:30]}],'remaining':[]} for h in tasks]}
  if not context.get('actions'):
   return {'tool':'inspect_evidence','evidence_id':next(iter(context['source_excerpts']))}
  return {'tool':'finish'}
 def test_graph_executes_tools_countercheck_and_validates_evidence(self):
  a,b,eid=self.seed();rid=store.create(self.cid)
  with patch.object(graph,'call_json',side_effect=self.unit_model):result=graph.run_graph(rid)
  self.assertEqual(store.run_row(rid)['status'],'completed');self.assertTrue(result['final']['counter_tools_completed'])
  with database.db() as c:
   events=[r['type'] for r in c.execute('SELECT type FROM agent_events WHERE run_id=?',(rid,))]
  self.assertIn('tool_result',events);self.assertIn('counterchecked',events)
 def test_interrupt_and_resume_using_new_sqlite_saver(self):
  a,b,eid=self.seed();rid=store.create(self.cid)
  with patch.object(graph,'call_json',return_value={'tool':'request_materials','missing':'请确认模板','reason':'核验'}):first=graph.run_graph(rid)
  self.assertTrue(first.get('__interrupt__'))
  with patch.object(graph,'call_json',side_effect=self.unit_model):second=graph.run_graph(rid,resume={'note':'模板已确认'})
  self.assertTrue(second['final']['counter_tools_completed'])
 def test_tool_receipts_are_idempotent(self):
  _,_,eid=self.seed();rid=store.create(self.cid);action=Action(tool='inspect_evidence',evidence_id=eid)
  first=execute(rid,action);second=execute(rid,Action(tool='inspect_evidence',evidence_id=eid,reason='不同文字但参数相同'))
  self.assertEqual(first,second);self.assertEqual(store.run_row(rid)['tool_calls'],1)
 def test_each_candidate_group_gets_counterchecked(self):
  rid=store.create(self.cid)
  state={'run_id':rid,'summary':[{'tool':'compare_documents','count':1,'inputs':{'a':'a','b':'b'}},{'tool':'analyze_quote_pattern','count':1,'inputs':{'a':'c','b':'d'}},{'tool':'extract_and_link_entities','count':1},{'tool':'screen_history','count':1}], 'evidence_ids':['one','two'], 'counter_evidence':[], 'counter_done_keys':[]}
  with patch.object(graph,'execute',return_value={'status':'ok','findings_candidates':[{'left':'one','right':'two'}]}):
   for expected in ('check_template_overlap','analyze_quote_pattern','extract_and_link_entities','screen_history'):
    update=graph.counter_next(state);state.update(update);self.assertEqual(state['action']['tool'],expected)
    state.update(graph.counter_execute(state))
    self.assertEqual(graph.route_after_counter(state),'final' if expected=='screen_history' else 'counter_next')
  self.assertEqual(len(state['counter_done_keys']),4);self.assertEqual(state['counter_evidence'],['one','two'])
 def test_receipt_endpoint_returns_arguments_and_result(self):
  _,_,eid=self.seed();rid=store.create(self.cid);execute(rid,Action(tool='inspect_evidence',evidence_id=eid))
  with database.db() as c:key=c.execute('SELECT request_key FROM agent_tool_receipts WHERE run_id=?',(rid,)).fetchone()['request_key']
  response=self.client.get(f'/api/runs/{rid}/tools/{key}')
  self.assertEqual(response.status_code,200);self.assertEqual(response.json()['arguments']['evidence_id'],eid);self.assertEqual(response.json()['result']['status'],'ok')
  self.assertEqual(self.client.get(f'/api/runs/other/tools/{key}').status_code,404)
 def test_fake_or_cross_case_evidence_rejected(self):
  self.seed();rid=store.create(self.cid)
  with patch.object(graph,'call_json',return_value={'tool':'inspect_evidence','evidence_id':'fake'}):
   with self.assertRaisesRegex(ValueError,'invalid_action'):graph.run_graph(rid)
  self.assertFalse(graph.verify_id(self.cid,'fake'))
 def test_sse_uses_real_newlines_and_cursor(self):
  rid=store.create(self.cid);store.emit(rid,'decision',{'tool':'example'});store.update(rid,status='completed')
  response=self.client.get('/api/runs/'+rid+'/events',headers={'Last-Event-ID':'1'})
  self.assertEqual(response.status_code,200);self.assertIn('id: 2\nevent: decision\ndata: ',response.text);self.assertNotIn('id: 1\n',response.text)

 def test_material_change_invalidates_waiting_run_and_unlocks_case(self):
  self.seed();rid=store.create(self.cid);store.update(rid,status='waiting_input')
  self.add('补充.txt','补充内容','supplement')
  self.assertEqual(store.run_row(rid)['status'],'partial')
  self.assertEqual(store.run_row(rid)['error_code'],'materials_changed')
  with database.db() as c:events=[r['type'] for r in c.execute('SELECT type FROM agent_events WHERE run_id=?',(rid,))]
  self.assertIn('partial',events);self.assertNotEqual(store.create(self.cid),rid)
 def test_template_evidence_alone_cannot_support_claim(self):
  self.add('模板.txt',BASE,'tender_template');self.add('甲.txt',BASE,'bid','甲');self.add('乙.txt',BASE,'bid','乙')
  rid=store.create(self.cid);state=graph.load_screen({'run_id':rid});self.assertFalse(state['support_ids']);self.assertTrue(state['evidence_ids'])
  with patch.object(graph,'call_json',side_effect=AssertionError('no model task')):
   result=graph.run_graph(rid)
  self.assertEqual(result['final']['claims'],[]);self.assertEqual(result['final']['basis'],'rules_only')

 def test_missing_api_key_is_rule_only(self):
  self.seed();rid=store.create(self.cid)
  with patch.dict('os.environ',{'OPENAI_API_KEY':''}):result=graph.run_graph(rid)
  self.assertEqual(store.run_row(rid)['status'],'failed');self.assertEqual(store.run_row(rid)['error_code'],'model_not_configured')

 def test_countercheck_evidence_is_required_for_claim(self):
  _,_,eid=self.seed();rid=store.create(self.cid);state=graph.load_screen({'run_id':rid});state['counter_evidence']=[]
  with patch.object(graph,'call_json',return_value={'claims':[{'text':'线索','evidence_ids':[eid]}],'missing':[]}):
   with self.assertRaisesRegex(ValueError,'invalid_model_output'):graph.final_node({'run_id':rid,**state})
 def test_run_counters_enforce_persistent_call_ceiling(self):
  from backend.agent.budget import BudgetStop
  self.seed();rid=store.create(self.cid)
  for _ in range(20):store.reserve_model(rid)
  with self.assertRaises(BudgetStop):store.reserve_model(rid)
  self.assertEqual(store.run_row(rid)['model_calls'],20)
  for _ in range(40):store.reserve_tool(rid)
  with self.assertRaises(BudgetStop):store.reserve_tool(rid)
  self.assertEqual(store.run_row(rid)['tool_calls'],40)

 def test_two_tool_failures_stop_as_partial(self):
  a,b,_=self.seed();rid=store.create(self.cid)
  action={'tool':'check_template_overlap','file_a':a,'file_b':b}
  with patch.object(graph,'call_json',side_effect=[action,{'tool':'inspect_evidence','evidence_id':_}]),patch.object(graph,'execute',return_value={'status':'error','reason':'synthetic failure'}):
   graph.run_graph(rid)
  self.assertEqual(store.run_row(rid)['status'],'failed')
  self.assertEqual(store.run_row(rid)['error_code'],'unresolved_task')
 def test_recover_without_prior_checkpoint(self):
  a,b,eid=self.seed();rid=store.create(self.cid)
  with patch.object(graph,'call_json',side_effect=self.unit_model):result=graph.run_graph(rid,recover=True)
  self.assertEqual(store.run_row(rid)['status'],'completed');self.assertTrue(result['final']['counter_tools_completed'])

 def test_api_single_active_run_and_cancel(self):
  with patch('backend.api.agent.submit') as submit:
   first=self.client.post(f'/api/cases/{self.cid}/runs');self.assertEqual(first.status_code,202)
   rid=first.json()['run_id'];self.assertEqual(self.client.post(f'/api/cases/{self.cid}/runs').status_code,409)
   self.assertEqual(self.client.post(f'/api/runs/{rid}/cancel').status_code,200)
   self.assertEqual(self.client.get(f'/api/runs/{rid}').json()['status'],'cancelled')
   self.assertEqual(self.client.post(f'/api/cases/{self.cid}/runs').status_code,409)
   self.assertEqual(self.client.post(f'/api/runs/{rid}/resume',json={'note':'继续'}).status_code,202)
   self.assertEqual(submit.call_count,2)
 def test_source_tampering_rejected(self):
  _,_,eid=self.seed()
  with database.db() as c:record=c.execute('SELECT file_id FROM evidence_records WHERE id=?',(eid,)).fetchone()
  (self.root/'data'/record['file_id']).write_text('changed')
  self.assertFalse(graph.verify_id(self.cid,eid))
