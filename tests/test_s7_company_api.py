from agent_component_fixture import component_model
from unittest.mock import patch
from tests.test_p2_api import P2ApiTests

class CompanyApiTests(P2ApiTests):
 def setUp(self):
  super().setUp();self.extra=[patch('backend.tools.service.ROOT',self.root),patch('backend.agent.graph.DATA_DIR',self.root/'data')]
  for p in self.extra:p.start()
 def tearDown(self):
  for p in self.extra:p.stop()
  super().tearDown()
 def test_confirmed_name_source_and_cross_case(self):
  from backend.db import db
  from backend.agent.store import initialize_agent
  initialize_agent();cid=self.client.post('/api/cases',json={'name':'合成'}).json()['id']
  for name,bidder,text in [('A.txt','A','报价由北京乙方建设有限公司编制'),('B.txt','B','投标人名称：北京乙方建设有限公司')]:
   r=self.client.post(f'/api/cases/{cid}/files',files={'files':(name,text.encode(),'text/plain')});self.assertNotIn('error',r.json()[0]);files=self.client.get(f'/api/cases/{cid}').json()['files'];fid=next(x['id'] for x in files if x['name']==name);self.client.put(f'/api/cases/{cid}/files/{fid}/role',json={'role':'bid','bidder_id':bidder})
  self.client.post(f'/api/cases/{cid}/screen')
  with db() as c:row=c.execute("SELECT e.id FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE f.case_id=? AND f.name='B.txt'",(cid,)).fetchone()
  report=self.client.post(f'/api/cases/{cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text);report_id=report.json()['id'];old_pdf=self.client.get(f'/api/reports/{report_id}/pdf').content
  ref=row['id'];url=f'/api/cases/{cid}/confirmed-bidder-names';body={'bidder_id':'B','name':'北京乙方建设有限公司','evidence_id':ref}
  self.assertEqual(self.client.post(url,json={**body,'bidder_id':'A'}).status_code,422)
  self.assertEqual(self.client.post(url,json=body).status_code,200);self.assertTrue(self.client.post(url,json=body).json()['replayed'])
  self.assertTrue(self.client.get(f'/api/cases/{cid}/screen/latest').json()['stale']);self.assertEqual(self.client.get(f'/api/reports/{report_id}/pdf').content,old_pdf)
  result=self.client.post(f'/api/cases/{cid}/screen').json();group=next(x for x in result['results'] if x['tool']=='inspect_company_mentions');self.assertEqual(len(group['findings_candidates']),1);self.assertIn(ref,group['evidence_ids'])
  other=self.client.post('/api/cases',json={'name':'其他'}).json()['id'];self.assertEqual(self.client.post(f'/api/cases/{other}/confirmed-bidder-names',json=body).status_code,422)
  from backend.agent import store
  import backend.agent.graph as graph
  run=store.create(cid);eid=group['findings_candidates'][0]['evidence_ids'][0]
  script=[{'tool':'inspect_evidence','evidence_id':eid},{'tool':'finish'},{'tool':'inspect_company_mentions'},{'claims':[{'text':'名称引用需要人工复核','evidence_ids':[eid]}],'missing':[]}]
  with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic-test'}),patch.object(graph,'call_json',side_effect=component_model):result=graph.run_graph(run)
  self.assertTrue(result['final']['counter_tools_completed']);self.assertEqual(store.run_row(run)['status'],'completed')

