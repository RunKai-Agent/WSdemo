"""Whole investigation user contract, including half-upgraded legacy runs."""
import json
from unittest.mock import patch
from test_risk_adjudication import RiskTests
from backend.agent import graph,store as runs,budget
from backend.agent.presentation import snapshot
from backend.db import db
class ClosureTests(RiskTests):
 def completed(self,old=False):
  self.add('材料.txt','合成记录：付款方名称：甲公司。','supplement');rid=runs.create(self.cid,'核对付款方名称');state=graph.load_screen({'run_id':rid});h=state['hypotheses'][0];refs=state['evidence_ids'];h.update(status='explained',stop_reason='补充记录已列明付款方名称，字段已有合理解释。',support=refs[:1],counterevidence=[],unresolved=[]);runs.save_tasks(rid,[h]);s=json.loads(runs.run_row(rid)['screen_json']);s['agent_engine_version']='agent-queue-v3' if old else graph.ENGINE_VERSION;runs.update(rid,status='completed',screen_json=json.dumps(s),final_json=json.dumps({'hypotheses':[h],'result_published':True,'investigation_status':'completed'}));return rid
 def test_completed_old_result_is_readable_on_both_sides(self):
  rid=self.completed(True);left=self.view()['investigation'];right=self.client.get('/api/runs/'+rid).json()['investigation'];self.assertEqual(left['label'],right['label']);self.assertEqual(left['label'],'上次深度调查已完成');self.assertIn('付款方名称',left['conclusions'][0]['reason']);self.assertTrue(left['historical']);self.assertNotEqual(self.view()['deep_status'],'not_started')
 def test_current_completion_has_conclusion_not_just_item_count(self):
  rid=self.completed();self.analyze();left=self.view()['investigation'];right=self.client.get('/api/runs/'+rid).json()['investigation'];self.assertEqual(left['summary'],right['summary']);self.assertIn('未形成有充分依据',left['summary']);self.assertEqual(left['progress']['percent'],100);self.assertTrue(left['published'])
 def test_one_of_one_done_during_publication_is_not_finished(self):
  rid=self.completed();runs.update(rid,status='running');runs.emit(rid,'status',{'status':'running','stage':'publishing'});v=snapshot(runs.run_row(rid));self.assertEqual(v['phase'],'publishing');self.assertEqual(v['progress']['completed'],1);self.assertIsNone(v['progress']['percent']);self.assertTrue(v['active']);self.assertFalse(v['published'])
 def test_unpublished_terminal_result_can_recover(self):
  rid=self.completed();r=runs.run_row(rid);f=json.loads(r['final_json']);f['result_published']=False;runs.update(rid,final_json=json.dumps(f));v=snapshot(runs.run_row(rid));self.assertTrue(v['needs_recovery']);self.assertNotEqual(v['label'],'深度调查已完成');self.assertIsNone(v['progress']['percent'])
  with patch('backend.api.agent.submit') as submit:self.assertEqual(self.client.post('/api/runs/'+rid+'/resume',json={}).status_code,202);self.assertTrue(submit.call_args.kwargs['recover'])
 def test_half_upgraded_checkpoint_refreshes_stored_snapshot(self):
  from langgraph.checkpoint.sqlite import SqliteSaver
  rid=self.completed(True);state=graph.load_screen({'run_id':rid});state.update(run_id=rid,agent_engine_version=graph.ENGINE_VERSION);screen=json.loads(runs.run_row(rid)['screen_json']);screen['agent_engine_version']='agent-queue-v3';runs.update(rid,status='recoverable',screen_json=json.dumps(screen))
  with SqliteSaver.from_conn_string(str(graph.DATA_DIR/'agent-checkpoints.sqlite')) as saver:graph.build_graph(saver).update_state({'configurable':{'thread_id':runs.run_row(rid)['thread_id']}},state,as_node='screen')
  with patch.object(graph,'call_json',side_effect=self.model),patch('backend.agent.model.call_json',side_effect=self.model):graph.run_graph(rid,recover=True)
  self.assertEqual(json.loads(runs.run_row(rid)['screen_json'])['agent_engine_version'],graph.ENGINE_VERSION);self.assertFalse(snapshot(runs.run_row(rid))['stale'])
 def test_priority_request_does_not_disable_autonomous_discovery(self):
  self.add('甲.txt','投标人：甲公司；人员姓名：王明。','supplement');self.add('乙.txt','投标人：乙公司；人员姓名：王明。','supplement');rid=runs.create(self.cid,'仅核对姓名字段')
  with patch.object(graph,'call_json',side_effect=self.model),patch('backend.agent.model.call_json',side_effect=self.model) as model:result=graph.run_graph(rid)
  self.assertTrue(result['material_discovery']['checked']);self.assertTrue(any('提出至多2个' in c.args[1] for c in model.call_args_list));self.assertTrue(any(h['task_kind']=='request' for h in result['hypotheses']))
 def test_stop_exploration_still_publishes_existing_answer(self):
  self.add('说明.txt','付款方名称：甲公司。仅核对上传字段。','supplement');rid=runs.create(self.cid,'核对上传字段')
  def model(rid,instruction,ctx):
   if '下一步要检索' in instruction:raise budget.BudgetStop('planning_limit')
   return self.model(rid,instruction,ctx)
  with patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model):graph.run_graph(rid)
  row=runs.run_row(rid);self.assertEqual(row['status'],'partial');self.assertEqual(row['error_code'],'investigation_limit');v=snapshot(row);self.assertTrue(v['published']);self.assertTrue(v['conclusions']);self.assertTrue(v['can_continue'])
 def test_service_failure_reason_is_user_facing(self):
  rid=self.completed();runs.update(rid,status='failed',error_code='model_connection_failed');v=snapshot(runs.run_row(rid));self.assertIn('无法连接',v['notice']);self.assertNotEqual(v['phase'],'completed')
 def test_old_context_stop_resumes_same_run_without_new_budget(self):
  rid=self.completed();budget.settle(budget.reserve(rid,30),{'input_tokens':30,'output_tokens':1})
  runs.update(rid,status='recoverable',error_code='context_limit')
  with patch('backend.api.agent.submit') as submit:
   self.assertEqual(self.client.post('/api/runs/'+rid+'/resume',json={}).status_code,202)
   submit.assert_called_once_with(rid,resume=None,recover=True)
  self.assertEqual(runs.run_row(rid)['model_calls'],1)

 def test_context_limit_does_not_blindly_repeat_same_request(self):
  rid=self.completed();runs.update(rid,status='recoverable',error_code='context_budget');v=snapshot(runs.run_row(rid));self.assertEqual(v['action'],'adjust');self.assertFalse(v['can_continue']);self.assertEqual(self.client.post('/api/runs/'+rid+'/resume',json={}).status_code,409)
  with patch('backend.api.agent.submit'):
   self.assertEqual(self.client.post(f'/api/cases/{self.cid}/runs',json={'focus':'核对付款方名称'}).status_code,409)
   response=self.client.post(f'/api/cases/{self.cid}/runs',json={'focus':'仅核对补充说明第一行的付款方名称'});self.assertEqual(response.status_code,202,response.text)
  self.assertEqual(runs.run_row(rid)['status'],'cancelled')

 def test_incomplete_queue_cannot_be_presented_as_completed(self):
  rid=self.completed();row=runs.run_row(rid);h=json.loads(row['final_json'])['hypotheses'][0];h['status']='pending';runs.save_tasks(rid,[h]);v=snapshot(row);self.assertTrue(v['needs_recovery']);self.assertNotEqual(v['label'],'深度调查已完成');self.assertNotEqual(v['progress']['percent'],100)
 def test_reading_previous_run_does_not_mix_newer_conclusion(self):
  rid=self.completed();old=snapshot(runs.run_row(rid))['conclusions'][0]['reason'];new=runs.create(self.cid,'新的调查事项');runs.update(new,status='completed',final_json=json.dumps({'hypotheses':[],'claims':[{'text':'另一轮调查结果','evidence_ids':[]}],'result_published':True}));v=self.client.get('/api/runs/'+rid).json();self.assertTrue(v['investigation']['historical']);self.assertIn(old,str(v['business']['items']));self.assertNotIn('另一轮调查结果',str(v['business']['items']))

 def test_report_snapshot_stamp_tracks_conclusion_publication(self):
  from backend.reports.service import report_stamp
  rid=self.completed();before=report_stamp(self.cid);runs.emit(rid,'completed',{'status':'completed'});self.assertNotEqual(report_stamp(self.cid),before)
