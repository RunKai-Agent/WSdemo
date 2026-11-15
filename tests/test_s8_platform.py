from agent_component_fixture import component_model
import unittest
from pathlib import Path
from tests.test_s8_api import S8ApiTests
from backend.db import db

class PlatformTests(S8ApiTests):
 def setUp(self):
  super().setUp()
  self.base={'case_id':self.case,'lot_id':'L','bidder_id':'A','source_system':'synthetic','external_record_id':'a','kind':'handler','source_ref':'合成事件 a','occurred_at':'2026-01-01T00:00:00Z','synthetic':True,'subject_id':'person-1','subject_type':'person','action_type':'提交','account_id':'shared','name':'张某','principal':'A','authorization_scope':'投标'}
  self.purl=f'/api/cases/{self.case}/s8-platform-records'
 def register(self):
  for bidder in ('A','B'):
   self.client.post(f'/api/cases/{self.case}/business-bidders',json={'lot_id':'L','bidder_id':bidder,'source_system':'synthetic'})
 def test_batch_replay_sources_and_screen(self):
  self.register()
  body={'records':[self.base,{**self.base,'bidder_id':'B','principal':'B','external_record_id':'b'}]}
  r=self.client.post(self.purl,json=body);self.assertEqual(r.status_code,200,r.text)
  sources=[x['evidence_id'] for x in r.json()['records']];self.assertTrue(all(x['replayed'] for x in self.client.post(self.purl,json=body).json()['records']))
  self.assertNotIn('person-1',self.client.get(self.purl).text)
  screen=self.client.post(f'/api/cases/{self.case}/screen');self.assertEqual(screen.status_code,200,screen.text)
  group=next(x for x in screen.json()['results'] if x['tool']=='screen_bid_handlers');self.assertEqual({x['relation'] for x in group['findings_candidates']},{'platform_subject_match','shared_account_needs_review'})
  self.assertTrue(all(self.client.get(f'/api/cases/{self.case}/evidence/{s}').status_code==200 for s in sources))
  other=self.client.post('/api/cases',json={'name':'其他'}).json()['id'];self.assertEqual(self.client.get(f'/api/cases/{other}/evidence/{sources[0]}').status_code,404)
  with db() as c:c.execute("UPDATE s8_platform_records SET payload='{}' WHERE id=?",(r.json()['records'][0]['id'],))
  self.assertEqual(self.client.get(f'/api/cases/{self.case}/evidence/{sources[0]}').status_code,404)
 def test_atomic_and_correction(self):
  self.register()
  bad={**self.base,'external_record_id':'bad','bidder_id':'not-registered'}
  self.assertEqual(self.client.post(self.purl,json={'records':[self.base,bad]}).status_code,400)
  self.assertEqual(self.client.get(self.purl).json()['records'],[])
  first=self.client.post(self.purl,json={'records':[self.base]}).json()['records'][0]
  correction={**self.base,'external_record_id':'corrected','supersedes_id':first['id']}
  self.assertEqual(self.client.post(self.purl,json={'records':[correction]}).status_code,200)
  self.assertEqual(self.client.post(self.purl,json={'records':[{**correction,'external_record_id':'other'}]}).status_code,409)
 def test_synthetic_isolation(self):
  self.register()
  body={'records':[self.base,{**self.base,'bidder_id':'B','external_record_id':'b','synthetic':False}]}
  from unittest.mock import patch
  with patch.dict('os.environ',{'BIAOZHENG_S8_PLATFORM_TOKENS':'{}'}):self.assertEqual(self.client.post(self.purl,json=body).status_code,503)
  with patch.dict('os.environ',{'BIAOZHENG_S8_PLATFORM_TOKENS':'{"synthetic":"test-token"}'}):
   self.assertEqual(self.client.post(self.purl,json=body,headers={'x-s8-token':'wrong'}).status_code,403)
   self.assertEqual(self.client.post(self.purl,json=body,headers={'x-s8-token':'test-token'}).status_code,409)
   real={**self.base,'synthetic':False}
   self.assertEqual(self.client.post(self.purl,json={'records':[real]},headers={'x-s8-token':'test-token'}).status_code,200)
   self.assertEqual(self.client.post(self.purl,json={'records':[self.base]}).status_code,409)
  result=self.client.post(f'/api/cases/{self.case}/screen').json()
  group=next(x for x in result['results'] if x['tool']=='screen_bid_handlers');self.assertEqual(group['findings_candidates'],[])
 def test_agent_model_decisions_followed_by_s8_countercheck(self):
  from unittest.mock import patch
  from backend.agent import store
  import backend.agent.graph as graph
  self.register();store.initialize_agent()
  records=[]
  for bidder in ('A','B'):
   records.append({'case_id':self.case,'lot_id':'L','bidder_id':bidder,'source_system':'synthetic','external_record_id':bidder,'kind':'member','source_ref':'合成','occurred_at':'2026-01-01T00:00:00Z','synthetic':True,'subject_id':'subject','subject_type':'person','name':'测试人','role':'project_manager'})
  r=self.client.post(self.purl,json={'records':records});self.assertEqual(r.status_code,200,r.text);eid=r.json()['records'][0]['evidence_id']
  rid=store.create(self.case)
  script=[{'tool':'request_materials','missing':'更多材料'}, {'tool':'finish'}, {'tool':'finish'}, {'claims':[{'text':'同一来源主体标识一致，待核验','evidence_ids':[eid]}],'missing':[]}]
  with patch.object(graph,'DATA_DIR',Path(self.tmp.name)/'data'),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}),patch.object(graph,'call_json',side_effect=component_model):
   result=graph.run_graph(rid)
  self.assertEqual(store.run_row(rid)['status'],'completed');self.assertTrue(result['final']['counter_tools_completed'])
  with db() as c:tools=[x['tool_name'] for x in c.execute('SELECT tool_name FROM agent_tool_receipts WHERE run_id=?',(rid,))]
  self.assertIn('screen_management_members',tools)
 def test_agent_s8_interrupt_resume_reuses_receipt(self):
  from unittest.mock import patch
  from backend.agent import store
  import backend.agent.graph as graph
  self.register();store.initialize_agent()
  records=[{'case_id':self.case,'lot_id':'L','bidder_id':bidder,'source_system':'synthetic','external_record_id':bidder,'kind':'member','source_ref':'合成','occurred_at':'2026-01-01T00:00:00Z','synthetic':True,'subject_id':'same','subject_type':'person','name':'测试人','role':'project_manager'} for bidder in ('A','B')]
  eid=self.client.post(self.purl,json={'records':records}).json()['records'][0]['evidence_id'];rid=store.create(self.case)
  with patch.object(graph,'DATA_DIR',Path(self.tmp.name)/'data'),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}):
   with patch.object(graph,'call_json',side_effect=[{'tool':'request_materials','missing':'需补充'}, {'tool':'request_materials','missing':'需人工复核'}]):first=graph.run_graph(rid)
   self.assertTrue(first.get('__interrupt__'))
   with patch.object(graph,'call_json',side_effect=component_model):second=graph.run_graph(rid,resume={'note':'合成复核说明'})
  self.assertTrue(second['final']['counter_tools_completed']);self.assertEqual(store.run_row(rid)['status'],'completed')
  with db() as c:receipts=c.execute("SELECT count(*) FROM agent_tool_receipts WHERE run_id=? AND tool_name='screen_management_members'",(rid,)).fetchone()[0]
  self.assertEqual(receipts,1)
 def test_correction_changes_revision_and_preserves_old_report(self):
  from backend.agent.store import initialize_agent
  self.register();initialize_agent();body={'records':[self.base,{**self.base,'bidder_id':'B','principal':'B','external_record_id':'b'}]}
  inserted=self.client.post(self.purl,json=body).json()['records'];self.assertEqual(self.client.post(f'/api/cases/{self.case}/screen').status_code,200)
  findings=self.client.get(f'/api/cases/{self.case}/findings').json()['findings'];finding=next(x for x in findings if x['kind']=='screen_bid_handlers')
  self.assertEqual(self.client.post('/api/finding-versions/'+finding['id']+'/reviews',json={'decision':'needs_more','note':'合成复核'}).status_code,201)
  report=self.client.post(f'/api/cases/{self.case}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text);rid=report.json()['id'];old=self.client.get('/api/reports/'+rid+'/pdf').content
  import io
  from pypdf import PdfReader
  pdf_text=''.join(page.extract_text() for page in PdfReader(io.BytesIO(old)).pages);self.assertIn('办理账号一致',pdf_text);self.assertIn('合成事件 a',pdf_text);self.assertNotIn('SHA-256',pdf_text);self.assertIn('需要补充',pdf_text)
  change={**self.base,'external_record_id':'replacement','supersedes_id':inserted[0]['id'],'account_id':'new-account','subject_id':'new-person'}
  self.assertEqual(self.client.post(self.purl,json={'records':[change]}).status_code,200);self.assertTrue(self.client.get(f'/api/cases/{self.case}/screen/latest').json()['stale'])
  self.assertEqual(self.client.get('/api/reports/'+rid+'/pdf').content,old);self.assertEqual(self.client.post(f'/api/cases/{self.case}/screen').status_code,200)
  history=self.client.get('/api/findings/'+finding['finding_id']+'/versions').json();self.assertTrue(any(x['reviews'] for x in history['versions']))
