"""Frozen decisions and actual API/source/report integration, not similarity-as-risk tests."""
import json,os
from pathlib import Path
from unittest.mock import patch
from test_p3_api import P3ApiTests
from backend.db import db
from backend.material_analysis import adjudication as policy,store,jobs,index
from backend.agent import store as runs,graph

class RiskTests(P3ApiTests):
 def setUp(self):
  super().setUp();runs.initialize_agent();store.install();p=patch.dict(os.environ,{'BIAOZHENG_MATERIAL_ANALYSIS':'1','BIAOZHENG_ANALYSIS_MODEL_DIR':'/Users/mike_cheng/Desktop/bid-investigation-agent/data/analysis-models','OPENAI_API_KEY':'synthetic-test'});p.start();self.addCleanup(p.stop)
 def analyze(self):
  ident=jobs.create(self.cid);jobs.work(ident);self.assertEqual(jobs.get(self.cid)['status'],'completed',jobs.get(self.cid));return jobs.get(self.cid)
 def view(self):
  r=self.client.get(f'/api/cases/{self.cid}/material-analysis');self.assertEqual(r.status_code,200,r.text);return r.json()
 def test_frozen_sixty_scenarios(self):
  data=json.loads(Path('fixtures/risk_adjudication/cases.json').read_text());self.assertEqual(len(data['cases']),60)
  for case in data['cases']:
   with self.subTest(case=case['id']):
    docs=case['docs']
    if case.get('different_lots'):docs[1]['lot']='L02'
    if case.get('ocr'):docs[0]['quality']=['verify_ocr']
    r=policy.judge(docs,case['kind'],case,'unknown' if case.get('unknown_scope') else 'single',case.get('quote'));self.assertEqual(r['decision'],case['expected'],r)
 def test_title_is_not_error_and_no_risk_or_human_task(self):
  self.add('招标.txt','清岚道路工程招标文件','tender_template');self.add('甲.txt','清岚道路工程投标文件','bid','甲');self.add('乙.txt','清岚道路工程投标文件','bid','乙');self.client.post(f'/api/cases/{self.cid}/screen');self.analyze();v=self.view();self.assertEqual(v['active_count'],0);self.assertFalse(v['items']);self.assertFalse(v['material_requests']);self.assertFalse(any(r['kind']=='special' for r in store.current(self.cid)));self.assertIn('深度研判尚未执行',v['summary'])
 def test_calculation_risk_is_specific_and_one_fact_not_fragment_count(self):
  self.add('模板.txt','本次费用按数量和单价逐项计算。','tender_template');self.add('甲.txt','施工费用：17×23=398。','bid','甲');self.add('乙.txt','施工费用：17×23=398。','bid','乙');self.client.post(f'/api/cases/{self.cid}/screen');self.analyze();v=self.view();self.assertEqual(v['active_count'],1,v);self.assertEqual(v['items'][0]['label'],'发现风险线索');self.assertIn('391',v['items'][0]['reason']);self.assertEqual(len(v['items'][0]['evidence_ids']),3)
  row=v['items'][0];self.assertEqual(self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'excluded','note':'人工确认合法模板来源'}).status_code,201);self.assertEqual(self.view()['active_count'],0)
 def test_common_wrong_project_name_has_reference_but_role_change_does_not(self):
  self.add('模板.txt','项目名称：清岚道路工程','tender_template');self.add('甲.txt','项目名称：临海道路工程','bid','甲');self.add('乙.txt','项目名称：临海道路工程','bid','乙');self.analyze();v=self.view();self.assertEqual(v['active_count'],1,v);self.assertIn('临海',v['items'][0]['reason'])
 def test_fact_supported_is_not_risk_even_if_old_status_says_supported(self):
  self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙');self.analyze();row=store.current(self.cid)[0];store.publish(self.cid,row['revision'],row['input_key'],row['kind'],{**row['payload'],'reason':'两份文字确实存在语义对应。'},row['evidence_ids'],state='supported',origin='agent',stable_key=row['stable_key']);self.assertEqual(self.view()['active_count'],0);self.assertFalse(self.view()['items']);self.assertIn(store.current(self.cid)[0]['state'],('fact_supported','explained'))
 def test_source_tamper_cannot_publish_risk(self):
  file=self.add('甲.txt','本次项目经理：张明；证件编号：110101199001011237','bid','甲');self.add('乙.txt','本次项目经理：张明；证件编号：110101199001011237','bid','乙');self.analyze();self.assertGreater(self.view()['active_count'],0);(self.root/'data'/file).write_text('changed');self.assertEqual(self.view()['active_count'],0)
 def test_current_compiler_and_history_are_distinguished(self):
  for bidder in ('甲','乙'):self.add(bidder+'.txt','本次编制人：张明；证件编号：110101199001011237；本次职责：编制本标段投标文件。','bid',bidder)
  self.analyze();self.assertTrue(any(r['rule_id']=='R01' for r in self.view()['items']))
 def test_report_overview_and_manual_review_read_same_risk_projection(self):
  self.add('甲.txt','费用：17×23=398。','bid','甲');self.add('乙.txt','费用：17×23=398。','bid','乙');self.client.post(f'/api/cases/{self.cid}/screen');self.analyze();v=self.view();overview=self.client.get(f'/api/cases/{self.cid}/overview').json();self.assertEqual(overview['unified_active_count'],v['active_count']);r=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(r.status_code,201,r.text);html=self.client.get('/api/reports/'+r.json()['id']+'/html').text;self.assertIn(v['summary'],html);self.assertIn('391',html);self.assertNotIn('共同偏离招标文本的短片段',html)
 def test_plain_image_reuse_not_risk(self):
  docs=[{'ref':'a','file_id':'A','text':'图像区域，像素匹配','role':'bid','bidder':'甲','lot':'L'},{'ref':'b','file_id':'B','text':'图像区域，几何匹配','role':'bid','bidder':'乙','lot':'L'}];r=policy.judge(docs,'visual');self.assertEqual(r['decision'],'insufficient')
 def model(self,rid,instruction,ctx):
  if '下一步要检索' in instruction:return {'query':'人员本次职责','question':'核对本次人员职责'}
  if '提出至多2个' in instruction:
   refs=[s['source'] for s in ctx['sources'] if s['source'].startswith('material:')]
   return {'hypotheses':[{'statement':'核对附件中的人员记载是否形成具体异常','evidence_ids':refs[:2],'normal_explanations':['同名异人或历史职责']}]} if len(refs)>=2 else {'hypotheses':[]}
  if ctx.get('phase')=='planning':return {'tool':'finish','reason':'已有当前来源可供核对'}
  if ctx.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'risk_valid':True,'remaining':[]} for h in ctx['tasks']]}
  quotes=[{'evidence_id':e,'quote':t} for e,t in ctx['source_excerpts'].items()]
  return {'outcomes':[{'hypothesis_id':h['id'],'status':'supported','reason':'两份上传记录的对应内容属实，不代表具有异常意义。','facts':quotes,'normal_checks':quotes,'remaining':[],'risk':{'decision':'risk','rule_id':'R02','reason':'仅同名也声明风险','criteria':[]}} for h in ctx['hypotheses']]}
 def test_model_fact_support_and_asserted_risk_cannot_bypass_rule_gate(self):
  self.add('附件甲.txt','投标人：甲有限公司；人员：王明。','supplement');self.add('附件乙.txt','投标人：乙有限公司；人员：王明。','supplement');rid=runs.create(self.cid)
  with patch.object(graph,'call_json',side_effect=self.model),patch('backend.agent.model.call_json',side_effect=self.model):value=graph.run_graph(rid)
  self.assertEqual(runs.run_row(rid)['status'],'completed',value);self.assertTrue(any(h['status']=='closed' for h in value['hypotheses']));self.assertFalse(self.view()['items']);self.assertEqual(self.view()['active_count'],0)
 def test_agent_can_confirm_real_current_scope_risk_and_report(self):
  for bidder in ('甲有限公司','乙有限公司'):self.add(bidder+'.txt',f'投标人：{bidder}；本次编制人：张明；证件编号：110101199001011237；本次职责：编制本标段投标文件。','supplement')
  rid=runs.create(self.cid)
  with patch.object(graph,'call_json',side_effect=self.model),patch('backend.agent.model.call_json',side_effect=self.model):value=graph.run_graph(rid)
  self.assertEqual(runs.run_row(rid)['status'],'completed',value);v=self.view();self.assertGreater(v['active_count'],0,v);self.assertTrue(any(r['rule_id']=='R01' for r in v['items']));public=self.client.get('/api/runs/'+rid).json();self.assertIn('风险线索',public['business']['summary']);report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
 def test_unknown_public_source_does_not_become_human_task(self):
  self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙');rid=runs.create(self.cid)
  def model(rid,instruction,ctx):
   if ctx.get('phase')=='conclusion':return {'outcomes':[{'hypothesis_id':h['id'],'status':'needs_materials','reason':'无法排除所有公共来源','facts':[],'normal_checks':[],'remaining':['请证明所有内容都不是公共模板']} for h in ctx['hypotheses']]}
   return self.model(rid,instruction,ctx)
  with patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model):graph.run_graph(rid)
  self.assertEqual(runs.run_row(rid)['status'],'completed');self.assertEqual(self.view()['material_count'],0);self.assertFalse(self.client.get('/api/runs/'+rid).json()['business']['missing'])

 def test_reviewed_risk_disappears_from_agent_conclusion_too(self):
  for bidder in ('甲有限公司','乙有限公司'):self.add(bidder+'.txt',f'投标人：{bidder}；本次编制人：张明；证件编号：110101199001011237；本次职责：编制本标段投标文件。','supplement')
  rid=runs.create(self.cid)
  with patch.object(graph,'call_json',side_effect=self.model),patch('backend.agent.model.call_json',side_effect=self.model):graph.run_graph(rid)
  item=self.view()['items'][0];response=self.client.post(f"/api/finding-versions/{item['id']}/reviews",json={'decision':'excluded','note':'人工确认合法来源'});self.assertEqual(response.status_code,201,response.text)
  self.assertEqual(self.view()['active_count'],0);self.assertFalse(self.client.get('/api/runs/'+rid).json()['business']['items'])

 def test_autonomous_quotes_are_risk_but_provided_uniform_rates_explain(self):
  self.add('计价要求.txt','本次自主报价，各投标人自行填报单价。','tender_template')
  header='清单编码,规格,单位,报价,币种,税口径,类别\n'
  for bidder,multiple in [('甲',100),('乙',102)]:self.add(bidder+'.csv',header+''.join(f'{i},规格,项,{i*multiple},CNY,含税,普通\n' for i in range(1,7)),'quote',bidder)
  self.client.post(f'/api/cases/{self.cid}/screen');self.analyze();self.assertTrue(any(i['rule_id']=='R05' for i in self.view()['items']),self.view())
  self.add('统一计价补充.txt','本次按统一费率计价，各单位按指定单价填报。','tender_template');self.client.post(f'/api/cases/{self.cid}/screen');self.analyze();self.assertFalse(any(i['rule_id']=='R05' for i in self.view()['items']))

 def test_missing_template_not_falsely_marked_as_checked(self):
  docs=[{'ref':b,'file_id':b,'bidder':b,'role':'bid','lot':'L','text':'费用：17×23=398。'} for b in ('甲','乙')];r=policy.judge(docs);self.assertEqual(r['decision'],'risk');self.assertEqual(r['normal_checks'],[]);self.assertIn('未提供共同模板',r['reason'])
 def test_bank_placeholder_and_direction_mentions_are_not_outgoing_proof(self):
  for account,direction in [('未知账户12345678','资金方向：支出'),('123456789012','说明：本记录不是支付保证金，也不是转出记录')]:
   docs=[{'ref':b,'file_id':b,'bidder':b,'role':'bid','lot':'L','text':f'本次保证金；付款账户：{account}；付款户名：同一户名；{direction}'} for b in ('甲','乙')];self.assertNotEqual(policy.judge(docs)['decision'],'risk')
 def test_common_supplier_mention_does_not_hide_current_manager_identity(self):
  docs=[{'ref':b,'file_id':b,'bidder':b,'role':'bid','lot':'L','text':'制造商：某厂家；本次拟派项目经理：张明；证件编号：110101199001011237'} for b in ('甲','乙')];self.assertEqual(policy.judge(docs)['decision'],'risk')

 def test_existing_initial_screen_owns_checks_retry_and_cancel(self):
  self.add('甲.txt','费用：17×23=398。','bid','甲');self.add('乙.txt','费用：17×23=398。','bid','乙')
  from backend.s9 import jobs as initial
  response=self.client.post(f'/api/cases/{self.cid}/screen/jobs');self.assertEqual(response.status_code,202,response.text);jid=response.json()['id'];initial.work(jid)
  status=self.client.get(f'/api/cases/{self.cid}/screen/jobs/{jid}').json();self.assertTrue(status['material_check']['pending'])
  job=jobs.get(self.cid);jobs.work(job['id']);status=self.client.get(f'/api/cases/{self.cid}/screen/jobs/{jid}').json();self.assertFalse(status['material_check']['incomplete']);self.assertEqual(self.view()['active_count'],1)
  with db() as c:c.execute("UPDATE material_analysis_jobs SET status='failed' WHERE id=?",(job['id'],))
  jid=self.client.post(f'/api/cases/{self.cid}/screen/jobs').json()['id'];initial.work(jid);self.assertEqual(jobs.get(self.cid)['status'],'queued')
  response=self.client.post(f'/api/cases/{self.cid}/screen/jobs/{jid}/cancel');self.assertEqual(response.status_code,200,response.text);self.assertEqual(jobs.get(self.cid)['status'],'cancelled')
  jid=self.client.post(f'/api/cases/{self.cid}/screen/jobs').json()['id'];initial.work(jid);self.assertEqual(jobs.get(self.cid)['status'],'queued')
 def test_empty_project_screen_status_still_loads(self):
  response=self.client.get(f'/api/cases/{self.cid}/screen/jobs/latest');self.assertEqual(response.status_code,200,response.text);self.assertIsNone(response.json())

 def test_prerequisite_index_retains_frozen_strong_risks_and_skips_plain_cells(self):
  data=json.loads(Path('fixtures/risk_adjudication/cases.json').read_text())
  for case in data['cases']:
   if case['expected']!='risk' or case.get('quote'):continue
   docs=[{**d,'file_id':d.get('file_id',d['ref'])} for d in case['docs']];bids=[d for d in docs if d['role']!='tender_template'];templates=[d for d in docs if d['role']=='tender_template']
   with self.subTest(case=case['id']):self.assertTrue(any(policy.judge([a,b,*templates])['decision']=='risk' for a,b in policy.candidate_pairs(bids)))
  plain=[{'ref':str(i),'file_id':str(i%2),'bidder':str(i%2),'role':'quote','lot':'L','text':str(i)} for i in range(400)];self.assertEqual(list(policy.candidate_pairs(plain)),[])

 def test_partial_arithmetic_digits_are_not_the_same_error(self):
  docs=[{'ref':b,'file_id':b,'bidder':b,'role':'bid','lot':'L','text':t} for b,t in [('甲','费用：17×23=398。'),('乙','费用：117×23=398。')]]
  self.assertNotEqual(policy.judge(docs)['decision'],'risk');self.assertEqual(list(policy.candidate_pairs(docs)),[])
  docs[1]['text']='费用：17 × 23 = 398。';self.assertEqual(policy.judge(docs)['decision'],'risk');self.assertEqual(len(list(policy.candidate_pairs(docs))),1)

 def test_common_check_does_not_poll_each_irrelevant_cell_pair(self):
  from backend.material_analysis import checks
  items=[{'id':str(i),'file_id':str(i%2),'bidder_id':str(i%2),'role':'quote','payload':{'text':str(i),'lot':'L'}} for i in range(400)]
  from unittest.mock import Mock
  checkpoint=Mock()
  with patch.object(index,'items',return_value=items):self.assertEqual(checks.common_checks({'case_id':self.cid,'revision':1},checkpoint)['special_pairs'],0)
  self.assertEqual(checkpoint.call_count,0)

 def test_legacy_budget_pause_has_reason_and_confirmed_continuation(self):
  from backend.jobs.agent import _worker
  from backend.agent import budget
  rid=runs.create(self.cid)
  with db() as c:c.execute('UPDATE agent_runs SET input_tokens=85478,output_tokens=1064,model_calls=6 WHERE id=?',(rid,))
  from backend.agent.model import call_json
  from types import SimpleNamespace
  with patch('backend.agent.model.ChatOpenAI') as provider,patch('backend.jobs.agent.run_graph',side_effect=lambda *a,**k:call_json(rid,'test',{'phase':'planning'})):
   _worker(rid,None,True);provider.return_value.invoke.assert_not_called()
  self.assertEqual(runs.run_row(rid)['error_code'],'investigation_limit')
  # Earlier workers stored the same pause under a generic error. Don't rewrite history.
  runs.update(rid,status='recoverable',error_code='execution_failed');runs.emit(rid,'recoverable',{'reason':'execution_failed','error_type':'BudgetStop'})
  value=self.client.get('/api/runs/'+rid).json()['business'];self.assertTrue(value['can_continue']);self.assertIn('额度',value['notice']);self.assertEqual(value['label'],'深度调查已暂停')
  with patch('backend.api.agent.submit'):
   self.assertEqual(self.client.post('/api/runs/'+rid+'/resume',json={}).status_code,409)
   response=self.client.post('/api/runs/'+rid+'/resume',json={'continue_budget':True,'continuation_key':value['continuation_key']});self.assertEqual(response.status_code,202,response.text)
  with db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM agent_budget_batches WHERE run_id=?',(rid,)).fetchone()[0],2)
   self.assertEqual(c.execute('SELECT SUM(charged) FROM agent_budget_reservations WHERE run_id=?',(rid,)).fetchone()[0],86542)
  self.assertEqual(runs.run_row(rid)['input_tokens'],85478)
  with patch('backend.agent.model.ChatOpenAI') as provider:
   provider.return_value.invoke.return_value=SimpleNamespace(content='{}',usage_metadata={'input_tokens':50,'output_tokens':10},response_metadata={'finish_reason':'stop'})
   self.assertEqual(call_json(rid,'test',{'phase':'planning'}),{});provider.return_value.invoke.assert_called_once()
  self.assertEqual(runs.run_row(rid)['model_calls'],7)
 def test_old_engine_resume_rebuilds_current_tasks_and_preserves_history(self):
  from backend.agent.hypotheses import Hypothesis
  from langgraph.checkpoint.sqlite import SqliteSaver
  self.add('甲.txt','项目名称：道路工程投标文件','bid','甲');self.add('乙.txt','项目名称：道路工程投标文件','bid','乙');rid=runs.create(self.cid)
  state=graph.load_screen({'run_id':rid});old=Hypothesis(id='old-review',observation_id='old-review',case_id=self.cid,statement='旧的一般重复核对',task_kind='screen_review',normal_explanations=['普通共同内容'],unresolved=['旧任务未完成'],material_revision=runs.run_row(rid)['material_revision'],rule_version='legacy').model_dump();state.update(run_id=rid,agent_engine_version='agent-queue-v3',hypotheses=[old]);screen=json.loads(runs.run_row(rid)['screen_json']);screen['agent_engine_version']='agent-queue-v3';runs.update(rid,screen_json=json.dumps(screen));runs.save_tasks(rid,[old])
  with SqliteSaver.from_conn_string(str(graph.DATA_DIR/'agent-checkpoints.sqlite')) as saver:
   compiled=graph.build_graph(saver);compiled.update_state({'configurable':{'thread_id':runs.run_row(rid)['thread_id']}},state,as_node='screen')
  def model(rid,instruction,ctx):
   return {'query':'','question':'普通项目信息'} if '下一步要检索' in instruction else {'hypotheses':[]}
  with patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model):graph.run_graph(rid,recover=True)
  self.assertEqual(json.loads(runs.run_row(rid)['screen_json'])['agent_engine_version'],graph.ENGINE_VERSION)
  public=self.client.get('/api/runs/'+rid).json();self.assertFalse(public['stale']);self.assertEqual(public['progress']['total'],0);self.assertNotIn('旧判断规则',public['business']['summary'])
  with db() as c:
   self.assertEqual(c.execute('SELECT status FROM agent_task_queue WHERE run_id=? AND task_id=?',(rid,'old-review')).fetchone()[0],'superseded')
   event=json.loads(c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='engine_updated'",(rid,)).fetchone()[0]);self.assertEqual(event['previous_screen']['agent_engine_version'],'agent-queue-v3')

 def test_cancelled_legacy_budget_stop_still_requires_confirmed_extension(self):
  rid=runs.create(self.cid);runs.update(rid,status='recoverable',error_code='execution_failed');runs.emit(rid,'recoverable',{'reason':'execution_failed','error_type':'BudgetStop'})
  with db() as c:c.execute('UPDATE agent_runs SET input_tokens=85478,output_tokens=1064,model_calls=6 WHERE id=?',(rid,))
  self.assertEqual(self.client.post('/api/runs/'+rid+'/cancel').status_code,200)
  value=self.client.get('/api/runs/'+rid).json()['business'];self.assertTrue(value['can_continue']);self.assertIn('额度',value['notice'])
  with patch('backend.api.agent.submit') as submit:
   self.assertEqual(self.client.post('/api/runs/'+rid+'/resume',json={}).status_code,409)
   response=self.client.post('/api/runs/'+rid+'/resume',json={'continue_budget':True,'continuation_key':value['continuation_key']});self.assertEqual(response.status_code,202,response.text);submit.assert_called_once()
  self.assertEqual(runs.run_row(rid)['cancel_requested'],0)
  with db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM agent_budget_batches WHERE run_id=?',(rid,)).fetchone()[0],2)
   self.assertEqual(c.execute('SELECT SUM(charged) FROM agent_budget_reservations WHERE run_id=?',(rid,)).fetchone()[0],86542)

 def test_quote_coordination_completes_through_screen_and_agent_without_focus(self):
  parties=('柏川智能有限公司','朔宁机电有限公司')
  project='江桥智慧设备采购项目'
  for n,(owner,amount) in enumerate(zip(parties,(673100,716400))):
   file_id=self.add(f'响应卷{n}.txt',f'{project}\n投标人：{owner}\n项目编号 JQ-2027-19 投标截止2027-03-12\n投标总价：{amount}元','bid',owner)
   response=self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':file_id,'lot_id':'D7'})
   self.assertEqual(response.status_code,200,response.text)
  self.add('往来记录.txt',f'{project}\n2027-03-05 内部邮件：{parties[0]}与{parties[1]}双方约定报价，后者维持较高报价并配合投标。','supplement')
  self.client.post(f'/api/cases/{self.cid}/screen')
  self.analyze()
  initial=self.view()
  self.assertEqual(initial['pending_clue_count'],1,initial)
  [pending]=initial['pending_items']
  self.assertTrue(all(owner in pending['title'] for owner in parties))
  self.assertTrue(pending['next_check'])
  self.assertTrue(pending['evidence_ids'])
  self.assertFalse(any(item['rule_id']=='R08' for item in initial['items']))
  rid=runs.create(self.cid)

  def model(run_id,instruction,context):
   if context.get('phase')=='conclusion' and context.get('coordination_tasks'):
    refs=[{'evidence_id':e} for e in context['source_excerpts']]
    return {'outcomes':[{'hypothesis_id':h['id'],'status':'supported','reason':'已核对两家的本次安排与投标文件。','facts':refs,'normal_checks':refs[:1],'remaining':[]} for h in context['hypotheses']]}
   return self.model(run_id,instruction,context)

  with patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model):
   graph.run_graph(rid)
  result=self.view()
  hits=[i for i in result['items'] if i['rule_id']=='R08']
  self.assertEqual(len(hits),1,result)
  self.assertTrue(hits[0]['investigation_result'])
  self.assertEqual(result['pending_clue_count'],0)
  self.assertFalse(result['pending_items'])
  self.assertEqual(result['investigation']['status'],'completed')
  self.assertIn('现有材料支持',result['investigation']['summary'])

 def test_agent_confirmation_keeps_initial_origin_and_shows_investigation_conclusion(self):
  self.add('甲.txt','本次施工费用：17×23=398。','bid','甲')
  self.add('乙.txt','本次施工费用：17×23=398。','bid','乙')
  self.analyze()
  original=next(row for row in store.current(self.cid) if row['payload']['judgment']['decision']=='risk')
  rid=runs.create(self.cid)
  judgment=original['payload']['judgment']
  store.publish(self.cid,original['revision'],original['input_key'],original['kind'],
                {**original['payload'],'agent_judgment':judgment},original['evidence_ids'],
                origin='agent',run_id=rid,stable_key=original['stable_key'],state='supported')
  task={'id':'risk-confirmation','status':'supported','task_kind':'material_analysis',
        'statement':'核对自主测算错误','stop_reason':'复算为391，已经核对双方的投标原文。',
        'support':original['evidence_ids'],'counterevidence':[],'unresolved':[],'risk':judgment}
  runs.save_tasks(rid,[task])
  runs.update(rid,status='completed',screen_json=json.dumps({'agent_engine_version':graph.ENGINE_VERSION}),
              final_json=json.dumps({'result_published':True,'hypotheses':[task]}))
  result=self.view()
  [item]=result['items']
  self.assertEqual(item['origin'],'规则初筛发现')
  self.assertFalse(item['investigation_result'])
  [confirmation]=result['investigation']['conclusions']
  self.assertEqual(confirmation['label'],'已复核初筛线索')
  self.assertIn('复算为391',confirmation['reason'])
