from agent_component_fixture import component_model
from tests.test_s1_events import BusinessEventTests
from backend.agent.store import initialize_agent,create,run_row

class S5VersionTests(BusinessEventTests):
 def test_event_invalidates_active_run_and_replay_does_not(self):
  initialize_agent();run=create(self.case)
  created=self.client.post(self.url,json=self.event);self.assertEqual(created.status_code,200,created.text)
  self.assertEqual(run_row(run)['status'],'partial');self.assertEqual(run_row(run)['error_code'],'materials_changed')
  replay=self.client.post(self.url,json=self.event);self.assertTrue(replay.json()['replayed'])
  new_run=create(self.case);replay=self.client.post(self.url,json=self.event);self.assertTrue(replay.json()['replayed']);self.assertEqual(run_row(new_run)['status'],'queued')

 def test_event_source_is_case_scoped(self):
  event=self.client.post(self.url,json=self.event).json()['event_id']
  found=self.client.get(f'/api/cases/{self.case}/business-events/{event}')
  self.assertEqual(found.status_code,200);self.assertEqual(found.json()['source_type'],'business_event');self.assertEqual(found.json()['event']['source_ref'],'demo:X1')
  other=self.client.post('/api/cases',json={'name':'其他项目'}).json()['id']
  self.assertEqual(self.client.get(f'/api/cases/{other}/business-events/{event}').status_code,404)

 def test_scope_screen_business_source_and_agent(self):
  from backend.agent.graph import load_screen,verify_id,counter_tasks
  from backend.agent.tools import execute,Action
  from backend.db import db
  initialize_agent()
  ctrl=self.client.post(f'/api/cases/{self.case}/business-controls',json={'lot_id':'L1','amount':'100','currency':'CNY','tax_basis':'含税','price_basis':'total','source_ref':'demo:control'});self.assertEqual(ctrl.status_code,200,ctrl.text)
  quote={**self.event,'event_type':'quote_submitted','payload':{'amount':'110','currency':'CNY','tax_basis':'含税','price_basis':'total'}}
  inserted=self.client.post(self.url,json=quote);self.assertEqual(inserted.status_code,200,inserted.text)
  scope={'lot_id':'L1','bidder_id':'A','start':'2025-01-01T00:00:00Z','end':'2027-01-01T00:00:00Z'}
  r=self.client.put(f'/api/cases/{self.case}/business-scope',json=scope);self.assertEqual(r.status_code,200,r.text)
  version=r.json()['material_revision'];repeat=self.client.put(f'/api/cases/{self.case}/business-scope',json=scope);self.assertEqual(repeat.json()['material_revision'],version)
  screen=self.client.post(f'/api/cases/{self.case}/screen');self.assertEqual(screen.status_code,200,screen.text)
  group=next(x for x in screen.json()['results'] if x['tool']=='screen_participation');self.assertEqual(group['status'],'ok');self.assertEqual(group['findings_candidates'][0]['kind'],'high_quote')
  event_id=next(x for x in group['evidence_ids'] if x.startswith('business:event:'+inserted.json()['event_id']+':'));self.assertTrue(verify_id(self.case,event_id));self.assertEqual(self.client.get(f'/api/cases/{self.case}/evidence/{event_id}').json()['source_type'],'business_event')
  other=self.client.post('/api/cases',json={'name':'other'}).json()['id'];self.assertFalse(verify_id(other,event_id));self.assertEqual(self.client.get(f'/api/cases/{other}/evidence/{event_id}').status_code,404)
  run=create(self.case);state=load_screen({'run_id':run});self.assertIn('participation-review',state['active_skills']);self.assertIn('screen_participation',counter_tasks(state))
  result=execute(run,Action(tool='screen_participation'));self.assertEqual(result['status'],'ok');self.assertEqual(result['findings_candidates'][0]['kind'],'high_quote')
  from backend.agent.graph import counter_execute
  counter=counter_execute({**state,'run_id':run,'action':Action(tool='screen_participation').model_dump()});self.assertTrue(counter['counter_done']);self.assertIn(event_id,counter['counter_evidence'])
  self.assertEqual(execute(run,Action(tool='inspect_evidence',evidence_id=event_id))['evidence']['source_type'],'business_event')
  report=self.client.post(f'/api/cases/{self.case}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
  report_id=report.json()['id'];snap=self.client.get(f'/api/reports/{report_id}/snapshot').json();self.assertIn(event_id,snap['evidence'])
  html=self.client.get(f'/api/reports/{report_id}/html').text;self.assertIn('陪标业务事实',html);self.assertIn('demo:control',html)
  old_pdf=self.client.get(f'/api/reports/{report_id}/pdf').content
  from pypdf import PdfReader
  import io
  self.assertIn('陪标业务事实',''.join(page.extract_text() for page in PdfReader(io.BytesIO(old_pdf)).pages))
  # One isolated simulated-model run: tool execution, interrupt/resume, and countercheck.
  from unittest.mock import patch
  import backend.agent.graph as graph
  store_status=__import__('backend.agent.store',fromlist=['update']);store_status.update(run,status='partial')
  mocked=create(self.case)
  with patch.object(graph,'DATA_DIR',__import__('pathlib').Path(self.tmp.name)/'data'),patch.dict('os.environ',{'OPENAI_API_KEY':'test-placeholder'}):
   first_script=[{'tool':'inspect_evidence','evidence_id':event_id},{'tool':'request_materials','missing':'确认报价基准'}]
   with patch.object(graph,'call_json',side_effect=first_script):first=graph.run_graph(mocked)
   self.assertTrue(first.get('__interrupt__'))
   second_script=[{'tool':'finish'},{'tool':'screen_participation'},{'claims':[{'text':'高价候选需核验','evidence_ids':[event_id]}],'missing':['未接入历史记录']}]
   with patch.object(graph,'call_json',side_effect=component_model):second=graph.run_graph(mocked,resume={'note':'基准已复核'})
   self.assertTrue(second['final']['counter_tools_completed']);self.assertEqual(run_row(mocked)['status'],'completed')
  run=mocked
  added=self.client.post(self.url,json={**self.event,'external_event_id':'x2'});self.assertEqual(added.status_code,200,added.text);self.assertTrue(self.client.get('/api/runs/'+run).json()['stale']);self.assertEqual(self.client.get(f'/api/reports/{report_id}/pdf').content,old_pdf)
  with db() as conn:conn.execute("UPDATE business_events SET event_json='{}' WHERE id=?",(inserted.json()['event_id'],))
  self.assertFalse(verify_id(self.case,event_id))

 def test_document_and_withdrawal_counterevidence(self):
  endpoint=f'/api/cases/{self.case}/business-coverage'
  for kind in ('documents','presentations'):
   r=self.client.post(endpoint,json={'lot_id':'L1','bidder_id':'A','source_system':'demo','kind':kind,'start':'2025-01-01T00:00:00Z','end':'2027-01-01T00:00:00Z','source_ref':'demo:'+kind});self.assertEqual(r.status_code,200,r.text)
  def event(typ,ident,when,payload):
   r=self.client.post(self.url,json={**self.event,'event_type':typ,'external_event_id':ident,'occurred_at':when,'payload':payload});self.assertEqual(r.status_code,200,r.text)
  event('document_required','req','2026-01-01T00:00:00Z',{'requirement_id':'R1','document_type':'资质','deadline':'2026-01-03T00:00:00Z'})
  event('document_reminded','rem','2026-01-02T00:00:00Z',{'requirement_id':'R1'})
  event('presentation_withdrawn','withdraw','2026-01-04T00:00:00Z',{'session_id':'S1'})
  scope={'lot_id':'L1','bidder_id':'A','start':'2025-01-01T00:00:00Z','end':'2026-01-10T00:00:00Z'}
  self.assertEqual(self.client.put(f'/api/cases/{self.case}/business-scope',json=scope).status_code,200)
  group=next(x for x in self.client.post(f'/api/cases/{self.case}/screen').json()['results'] if x['tool']=='screen_participation')
  self.assertEqual({x['kind'] for x in group['findings_candidates']},{'overdue_document','withdrawals'})
  event('document_deadline_changed','extension','2026-01-05T00:00:00Z',{'requirement_id':'R1','deadline':'2026-01-11T00:00:00Z'})
  event('presentation_cancelled','cancel','2026-01-06T00:00:00Z',{'session_id':'S1'})
  group=next(x for x in self.client.post(f'/api/cases/{self.case}/screen').json()['results'] if x['tool']=='screen_participation')
  self.assertEqual(group['findings_candidates'],[]);self.assertEqual(group['metrics']['withdrawals']['count'],0)
