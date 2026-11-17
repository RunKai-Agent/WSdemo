from test_p3_api import P3ApiTests
from backend.tools.service import screen_case,load_case
class ScreenSummaryApiTests(P3ApiTests):
 def setUp(self):
  super().setUp()
  from backend.agent.store import initialize_agent
  initialize_agent()
 def test_three_ambiguous_quote_tables_produce_one_basis_task_and_completed_status(self):
  for bidder in ['甲','乙','丙']:
   text='清单编码,名称,规格,单位,报价,币种,税口径\n'+''.join(f'{i},项目{i},规格,项,{i*10},CNY,含税\n' for i in range(1,9))
   r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(bidder+'.csv',text.encode(),'text/csv')});self.assertEqual(r.status_code,200)
   doc=next(f for f in self.client.get(f'/api/cases/{self.cid}').json()['files'] if f['name']==bidder+'.csv')
   self.client.put(f"/api/cases/{self.cid}/files/{doc['id']}/role",json={'role':'quote','bidder_id':bidder})
  screened=self.client.post(f'/api/cases/{self.cid}/screen').json();v=screened['presentation'];self.assertEqual(v['execution_state'],'completed');basis=[t for t in v['tasks'] if t['id']=='quote_basis'];self.assertEqual(len(basis),1);self.assertEqual(len(basis[0]['file_ids']),3)
  latest=self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['result']['presentation'];self.assertEqual(latest,v)
  report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
  html=self.client.get(f"/api/reports/{report.json()['id']}/html").text
  primary=html.split('<details>')[0];self.assertEqual(latest['execution_state'],'completed');self.assertIn('3份报价表',primary);self.assertNotIn('未完整完成',primary);self.assertNotIn('unknown',primary);self.assertNotIn('5条',primary)
 def test_confirmed_national_identity_without_issuer_is_a_real_issue(self):
  for bidder in ['甲','乙']:self.add(bidder+'.txt','本次拟派项目经理：张三，证件类型：身份证，证件编号：110101199001011237','bid',bidder)
  screen_case(self.cid);_,docs=load_case(self.cid)
  for d in docs:
   record={'case_id':self.cid,'lot_id':'__whole_project__','bidder_id':d['bidder_id'],'source_system':'manual','external_id':d['id'],'kind':'member','role':'project_manager','original_role':'项目经理','name':'张三','subject_type':'person','identifier_type':'身份证','identifier_value':'110101199001011237','issuer':'','verification_status':'confirmed','source_type':'document','source_id':d['blocks'][0]['source']}
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json=record);self.assertEqual(r.status_code,200,r.text)
  result=screen_case(self.cid);self.assertEqual(result['assessment']['issue_count'],1);self.assertEqual(result['presentation']['issue_count'],1);self.assertIn('身份一致',result['presentation']['issues'][0]['summary']);self.assertNotIn('待复核',result['presentation']['issues'][0]['summary'])
 def test_explicit_current_role_confirmation_does_not_require_magic_words(self):
  for bidder in ['甲','乙']:self.add(bidder+'.txt','项目经理：张三，证件类型：身份证，证件编号：110101199001011237','bid',bidder)
  screen_case(self.cid);_,docs=load_case(self.cid)
  for d in docs:
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json={'case_id':self.cid,'lot_id':'__whole_project__','bidder_id':d['bidder_id'],'source_system':'manual','external_id':d['id'],'kind':'member','role':'project_manager','name':'张三','subject_type':'person','identifier_type':'身份证','identifier_value':'110101199001011237','issuer':'','verification_status':'confirmed','effective_range':'本次投标','confirmation_method':'人工对照原文确认本次岗位及身份','source_type':'document','source_id':d['blocks'][0]['source']});self.assertEqual(r.status_code,200,r.text)
  result=screen_case(self.cid);self.assertEqual(result['presentation']['issue_count'],1)
