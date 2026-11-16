import os,unittest,tempfile,json,time,sqlite3
from pathlib import Path
from unittest.mock import patch
os.environ['BIAOZHENG_TESTING']='1'
from fastapi.testclient import TestClient
from backend.main import app
from backend.db import database
from backend.agent import store
from backend.demo import service as demo
from backend.s9 import jobs
from backend.overview import service as overview

class UserOverviewTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'data').mkdir()
  self.patches=[patch.dict(os.environ,{'BIAOZHENG_TESTING':'1','BIAOZHENG_FORCE_AUTH':'0'}),patch.object(database,'DB_PATH',self.root/'data/cases.db'),patch.object(database,'DATA_DIR',self.root/'data'),patch('backend.api.routes.ROOT',self.root),patch('backend.tools.service.ROOT',self.root),patch('backend.ingestion.lot_scope.ROOT',self.root),patch('backend.agent.graph.DATA_DIR',self.root/'data'),patch('backend.agent.graph.call_json',side_effect=AssertionError('no model calls allowed'))]
  for p in self.patches:p.start()
  database.initialize();store.initialize_agent();demo.install();self.client=TestClient(app)
 def tearDown(self):
  self.client.close()
  for p in reversed(self.patches):p.stop()
  self.tmp.cleanup()
 def project(self,name='用户验收项目'):
  r=self.client.post('/api/cases',json={'name':name});self.assertEqual(r.status_code,200,r.text);return r.json()['id']
 def add(self,cid,name,text,role='bid',bidder='甲'):
  r=self.client.post(f'/api/cases/{cid}/files',files={'files':(name,text.encode(),'text/plain')});self.assertEqual(r.status_code,200,r.text)
  files=self.client.get(f'/api/cases/{cid}').json()['files'];fid=next(f['id'] for f in files if f['name']==name)
  r=self.client.put(f'/api/cases/{cid}/files/{fid}/role',json={'role':role,'bidder_id':bidder,'quote_basis':'unit_price' if role=='quote' else None});self.assertEqual(r.status_code,200,r.text);return fid
 def complete(self,ident):
  for _ in range(250):
   demo.process_once();state=demo.status(ident)
   with database.db() as c:row=c.execute('SELECT screen_id FROM user_demo_jobs WHERE id=?',(ident,)).fetchone()
   if row[0]:jobs.work(row[0])
   if state['status'] in ('completed','failed','cancelled'):return state
  self.fail('demo did not settle')
 def test_empty_no_write_and_unknown_case(self):
  cid=self.project();before=self.client.get(f'/api/cases/{cid}').json()
  r=self.client.get(f'/api/cases/{cid}/overview');self.assertEqual(r.status_code,200,r.text);d=r.json()
  self.assertEqual(d['state'],'none');self.assertIsNone(d['counts']['clue']);self.assertEqual(d['counts']['materials'],0)
  self.assertEqual(self.client.get(f'/api/cases/{cid}').json(),before)
  self.assertEqual(self.client.get('/api/cases/missing/overview').status_code,404)
  self.assertEqual(self.client.get(f'/api/cases/{cid}/overview?limit=999').status_code,422)
 def test_demo_import_idempotent_and_supplement(self):
  original=self.project();first=self.client.post('/api/demo/import');self.assertEqual(first.status_code,202,first.text);jid=first.json()['id'];cid=first.json()['case_id']
  self.assertEqual(self.client.post('/api/demo/import').json()['id'],jid)
  self.assertEqual(self.client.post(f'/api/cases/{cid}/screen/jobs').status_code,409)
  self.assertEqual(self.client.post(f'/api/cases/{cid}/runs').status_code,409)
  ready=self.complete(jid);self.assertEqual(ready['status'],'completed',ready)
  self.assertEqual(self.client.post('/api/demo/import').json()['id'],jid)
  data=self.client.get(f'/api/cases/{cid}/overview').json();main=self.client.get(f'/api/cases/{cid}/screen/latest').json()['result']['presentation']
  self.assertEqual(data['counts']['materials'],8);self.assertEqual(data['counts']['bidders'],3)
  for k in ['issue','clue','gap','general']:self.assertEqual(data['counts'][k],main[k+'_count'])
  self.assertTrue(data['is_demo']);self.assertFalse(data['stale']);self.assertEqual(len(data['quotes']['items']),3)
  pair=next(p for p in data['quotes']['items'] if p['rows']['total']);rows=self.client.get(f"/api/cases/{cid}/overview/quotes/{pair['ref']}?snapshot_ref={data['snapshot_ref']}&limit=2").json();self.assertEqual(len(rows['items']),2);self.assertTrue(rows['has_more'])
  self.assertEqual(self.client.get(f'/api/cases/{original}').status_code,200)
  self.assertEqual(self.client.post(f'/api/cases/{original}/demo/supplement').status_code,404)
  supplement=self.client.post(f'/api/cases/{cid}/demo/supplement');self.assertEqual(supplement.status_code,202,supplement.text)
  s=supplement.json()['id'];self.assertEqual(self.complete(s)['status'],'completed')
  latest=self.client.get(f'/api/cases/{cid}/screen/latest').json()['result']['material_revision']
  self.assertEqual(self.client.post(f'/api/cases/{cid}/demo/supplement').json()['id'],s)
  self.assertEqual(self.client.get(f'/api/cases/{cid}/screen/latest').json()['result']['material_revision'],latest)
  self.assertEqual(self.client.get(f'/api/cases/{cid}/overview').json()['counts']['materials'],9)
  self.assertEqual(self.client.get(f"/api/cases/{cid}/overview/quotes/{pair['ref']}?snapshot_ref={data['snapshot_ref']}").status_code,409)
  self.assertEqual(len(list((self.root/'data/backups').glob('*.sqlite'))),1)
 def test_cancel_retry_reuses_uploaded_files(self):
  ident=self.client.post('/api/demo/import').json()['id'];demo.process_once();state=demo.status(ident);cid=state['case_id'];self.assertEqual(state['completed_files'],1)
  self.client.post(f'/api/demo/jobs/{ident}/cancel');self.assertFalse(demo.process_once())
  retry=self.client.post(f'/api/demo/jobs/{ident}/retry');self.assertEqual(retry.status_code,202,retry.text);self.assertEqual(retry.json()['id'],ident)
  self.assertEqual(self.complete(ident)['status'],'completed')
  files=self.client.get(f'/api/cases/{cid}').json()['files'];self.assertEqual(len(files),8);self.assertEqual(len({f['sha'] for f in files}),8)
 def test_expired_lease_and_deleted_case(self):
  jid=self.client.post('/api/demo/import').json()['id'];cid=demo.status(jid)['case_id']
  with database.db() as c:c.execute('UPDATE user_demo_jobs SET lease_token=?,lease_until=? WHERE id=?',('lost-process',time.time()-10,jid))
  self.assertTrue(demo.process_once());self.assertEqual(demo.status(jid)['completed_files'],1)
  self.client.post(f'/api/demo/jobs/{jid}/cancel');self.assertEqual(self.client.delete(f'/api/cases/{cid}').status_code,200)
  self.assertEqual(self.client.get(f'/api/demo/jobs/{jid}').status_code,404)
  replacement=self.client.post('/api/demo/import');self.assertEqual(replacement.status_code,202,replacement.text);self.assertNotEqual(replacement.json()['case_id'],cid)
 def test_resources_integrity_and_download_whitelist(self):
  for kind in ['docx','text','explanation']:self.assertEqual(self.client.get('/api/demo/download/'+kind).status_code,200)
  for kind in ['audit','catalog.json','map']:self.assertEqual(self.client.get('/api/demo/download/'+kind).status_code,404)
  with tempfile.TemporaryDirectory() as empty,patch.object(demo,'ASSETS',Path(empty)):
   self.assertEqual(self.client.post('/api/demo/import').status_code,409)
  with patch('backend.demo.service.resources',side_effect=demo.DemoError('space')):
   r=self.client.post('/api/demo/import');self.assertEqual(r.status_code,409);self.assertIn('空间',r.json()['detail'])
 def test_no_raw_errors_and_finite_numbers(self):
  self.assertEqual(overview.safe_summary('request_key sk-private /Users/name'), '请到调查工作台查看待处理事项。')
  rows=overview.quote_rows({'metrics':{'items':[{'key':['合法项目编号QL-01','','米'],'a_amount':0,'b_amount':'NaN','difference':'Infinity','ratio':None}]}},0,10)['items']
  self.assertEqual(rows[0]['a'],'0');self.assertIsNone(rows[0]['b']);self.assertIsNone(rows[0]['difference'])
  with patch('backend.overview.service.overview',side_effect=RuntimeError('request_key=PRIVATESECRET')):
   r=self.client.get(f'/api/cases/{self.project()}/overview');self.assertEqual(r.status_code,503);self.assertNotIn('PRIVATESECRET',r.text)
 def test_generation_change_retries_once(self):
  cid=self.project()
  with patch('backend.overview.service.stamp',side_effect=[(0,'',0,0),(1,'',0,0),(1,'',0,0),(1,'',0,0)]):
   self.assertEqual(overview.read(cid)['stamp'][0],1)
  with patch('backend.overview.service.stamp',side_effect=[(0,'',0,0),(1,'',0,0),(1,'',0,0),(2,'',0,0)]):
   self.assertEqual(self.client.get(f'/api/cases/{cid}/overview').status_code,409)
 def test_missing_and_tampered_originals_are_flagged(self):
  cid=self.project();fid=self.add(cid,'原文.txt','项目名称：安全核验\n项目经理：张三')
  self.assertFalse(self.client.get(f'/api/cases/{cid}/overview').json()['source_issue'])
  (self.root/'data'/fid).write_text('文件已变化')
  self.assertTrue(self.client.get(f'/api/cases/{cid}/overview').json()['source_issue'])
  (self.root/'data'/fid).unlink()
  self.assertTrue(self.client.get(f'/api/cases/{cid}/overview').json()['source_issue'])
 def test_legacy_summary_and_unknown_status_not_zero(self):
  cid=self.project()
  from unittest.mock import patch
  with patch('backend.overview.service.latest_screen',return_value={'result':{'material_revision':1,'results':[]},'stale':False}):
   data=self.client.get(f'/api/cases/{cid}/overview').json();self.assertFalse(data['summary_available']);self.assertIsNone(data['counts']['clue'])
  self.assertEqual(overview.public_time('2026-11-16 12:00:00'),'2026-11-16T12:00:00+00:00')
  self.assertIsNone(overview.public_time('bad-internal-value'))
 def test_new_catalog_version_keeps_existing_project(self):
  ident=self.client.post('/api/demo/import').json()['id'];cid=demo.status(ident)['case_id']
  self.client.post(f'/api/demo/jobs/{ident}/cancel')
  m,f=demo.catalog_data();m=dict(m,key=m['key']+'-next')
  with patch.object(demo,'catalog_data',return_value=(m,'next-catalog-fingerprint')):
   new=self.client.post('/api/demo/import');self.assertEqual(new.status_code,202,new.text);self.assertNotEqual(new.json()['case_id'],cid)
   self.assertEqual(self.client.post(f'/api/demo/jobs/{ident}/retry').status_code,409)
  self.assertEqual(self.client.get(f'/api/cases/{cid}').status_code,200)
 def test_cancel_during_screen_creation_does_not_leave_running_screen(self):
  ident=self.client.post('/api/demo/import').json()['id'];cid=demo.status(ident)['case_id']
  for _ in range(8):demo.process_once()
  real=jobs.create
  def concurrent_cancel(case_id):
   sid=real(case_id);demo.cancel(ident);return sid
  with patch.object(jobs,'create',side_effect=concurrent_cancel):demo.process_once()
  self.assertEqual(demo.status(ident)['status'],'cancelled')
  with database.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM s9_jobs WHERE case_id=? AND status IN ('queued','running')",(cid,)).fetchone()[0],0)
 def test_one_parse_slot_across_event_loops(self):
  import asyncio,threading
  from concurrent.futures import ThreadPoolExecutor
  from backend.ingestion.gate import ParseGate
  gate=ParseGate();lock=threading.Lock();active=0;peak=0
  async def use():
   nonlocal active,peak
   async with gate:
    with lock:active+=1;peak=max(peak,active)
    await asyncio.sleep(.02)
    with lock:active-=1
  with ThreadPoolExecutor(max_workers=2) as pool:
   values=[pool.submit(asyncio.run,use()) for _ in range(4)]
   for future in values:future.result(timeout=5)
  self.assertEqual(peak,1)
 def test_deployment_guard_includes_demo_import(self):
  import importlib.util
  path=Path(__file__).resolve().parents[1]/'deploy/check-idle.py';spec=importlib.util.spec_from_file_location('demo_idle_check',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  jid=self.client.post('/api/demo/import').json()['id']
  with self.assertRaises(RuntimeError):module.check_idle(self.root/'data')
  self.client.post(f'/api/demo/jobs/{jid}/cancel');module.check_idle(self.root/'data')
