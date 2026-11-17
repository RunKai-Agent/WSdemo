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
