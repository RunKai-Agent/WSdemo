import json,sqlite3,threading,time,unittest
from unittest.mock import patch
import test_p3_api as base
from backend.db import db
from backend.s9 import jobs,checkpoints as cp
from backend.s9.control import check
from backend.tools import service

class ScreeningJobTests(unittest.TestCase):
 setUp=base.P3ApiTests.setUp
 tearDown=base.P3ApiTests.tearDown
 add=base.P3ApiTests.add
 def seed(self,n=3):
  self.add('template.txt','明确的招标模板内容仅作为模板','tender_template')
  return [self.add(f'bid{i}.txt','相同施工方法需要关注但并不能据此认定违法串标围标行为需要人工逐项核查。','bid',f'企业{i}') for i in range(n)]
 def job(self):return jobs.create(self.cid)
 def test_async_creation_more_than_six_bids_and_idempotent_start(self):
  self.seed(7);start=time.monotonic();r=self.client.post(f'/api/cases/{self.cid}/screen/jobs');self.assertEqual(r.status_code,202);self.assertLess(time.monotonic()-start,1)
  job=r.json()['id'];self.assertEqual(self.job(),job);self.assertEqual(jobs.get(self.cid,job)['status'],'queued')
  jobs.work(job);state=jobs.get(self.cid,job,True);self.assertEqual(state['status'],'completed');self.assertEqual(state['total_batches'],23)
  text=[x for x in state['result']['results'] if x['tool']=='compare_documents'];self.assertEqual(len(text),21);self.assertTrue(all(x['status']=='ok' for x in text))
  self.assertEqual(self.client.get(f'/api/cases/other/screen/jobs/{job}').status_code,404)
  with db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM s9_publications WHERE job_id=?',(job,)).fetchone()[0],1)
 def test_checkpoint_resume_equals_uninterrupted_and_cache_cleanup(self):
  self.seed();job=self.job();jobs.work(job,max_batches=2);self.assertEqual(jobs.get(self.cid,job)['completed_batches'],2)
  with db() as c:c.execute('DELETE FROM deterministic_cache');c.execute('DELETE FROM s9_pair_results')
  import backend.db.database as database
  (database.DATA_DIR/'s9-text-index.sqlite').unlink(missing_ok=True)
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:
   jobs.work(job);self.assertEqual(compare.call_count,2)
  resumed=jobs.get(self.cid,job,True)['result']
  fresh=jobs.run_sync(self.cid);self.assertEqual(resumed,fresh)
  with db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM s9_batches WHERE job_id=? AND status='done'",(job,)).fetchone()[0],5)
 def test_incremental_new_file_and_parser_template_rule_invalidation(self):
  ids=self.seed();jobs.run_sync(self.cid)
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:
   self.add('new.txt','新增文件用于增量对照保持明确独立原文来源并重新核对完整分析结果。','bid','新增企业');jobs.run_sync(self.cid);self.assertEqual(compare.call_count,3)
  with db() as c:
   c.execute("UPDATE document_parses SET parser_version='test-new-parser' WHERE file_id=?",(ids[0],));c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(self.cid,))
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:jobs.run_sync(self.cid);self.assertEqual(compare.call_count,3)
  self.add('new-template.txt','额外模板内容','tender_template')
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:jobs.run_sync(self.cid);self.assertEqual(compare.call_count,6)
  with patch('backend.s9.jobs.rules_key',return_value='changed-rule-version'),patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:
   self.assertTrue(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale']);jobs.run_sync(self.cid);self.assertEqual(compare.call_count,6)
 def test_cancel_inflight_and_resume_only_uncommitted_batch(self):
  self.seed();job=self.job();entered=threading.Event();original=service.compare_documents
  def slow(*args):
   entered.set()
   while True:check();time.sleep(.01)
  with patch.object(service,'compare_documents',side_effect=slow):
   thread=threading.Thread(target=jobs.work,args=(job,));thread.start();self.assertTrue(entered.wait(3));start=time.monotonic();response=self.client.post(f'/api/cases/{self.cid}/screen/jobs/{job}/cancel');self.assertEqual(response.status_code,200);thread.join(2);self.assertFalse(thread.is_alive());self.assertLess(time.monotonic()-start,2)
  self.assertEqual(jobs.get(self.cid,job)['status'],'cancelled');self.assertEqual(jobs.get(self.cid,job)['completed_batches'],1)
  self.assertEqual(self.client.get(f'/api/cases/{self.cid}/screen/jobs/{job}/result').status_code,409)
  jobs.resume(self.cid,job);jobs.work(job);self.assertEqual(jobs.get(self.cid,job)['status'],'completed')
 def test_material_change_fences_old_results_and_resume(self):
  self.seed();job=self.job();entered=threading.Event()
  def slow(*args):
   entered.set()
   while True:check();time.sleep(.01)
  with patch.object(service,'compare_documents',side_effect=slow):
   thread=threading.Thread(target=jobs.work,args=(job,));thread.start();self.assertTrue(entered.wait(3));self.add('supplement.txt','材料更新','supplement');thread.join(2);self.assertFalse(thread.is_alive())
  state=jobs.get(self.cid,job);self.assertEqual(state['status'],'failed');self.assertTrue(state['stale']);self.assertEqual(self.client.post(f'/api/cases/{self.cid}/screen/jobs/{job}/resume').status_code,409)
  with db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM screen_runs WHERE case_id=?',(self.cid,)).fetchone()[0],0)
 def test_publication_rollback_and_locked_batch_recovery(self):
  self.seed();job=self.job()
  original=cp.finish_batch
  with patch('backend.s9.checkpoints.finish_batch',side_effect=sqlite3.OperationalError('database is locked')):jobs.work(job)
  self.assertEqual(jobs.get(self.cid,job)['status'],'queued');self.assertEqual(jobs.get(self.cid,job)['completed_batches'],0)
  from backend.db.reviews import insert_snapshot
  def interrupted_publication(c,result,**kwargs):
   insert_snapshot(c,result,**kwargs);raise RuntimeError('simulate crash after partial writes')
  with patch('backend.db.reviews.insert_snapshot',side_effect=interrupted_publication):jobs.work(job)
  self.assertEqual(jobs.get(self.cid,job)['status'],'failed')
  with db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM screen_runs').fetchone()[0],0);self.assertEqual(c.execute('SELECT COUNT(*) FROM case_findings').fetchone()[0],0)
  jobs.resume(self.cid,job);jobs.work(job)
  with db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM screen_runs').fetchone()[0],1);self.assertEqual(c.execute('SELECT COUNT(*) FROM s9_publications').fetchone()[0],1)
 def test_lot_change_invalidates_only_affected_comparisons(self):
  ids=self.seed()
  for file in ids:
   response=self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':file,'lot_id':'L1'});self.assertEqual(response.status_code,200)
  jobs.run_sync(self.cid)
  self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':ids[0],'lot_id':'L2'})
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:
   result=jobs.run_sync(self.cid);self.assertEqual(compare.call_count,0)
  rows=[r for r in result['results'] if r['tool']=='compare_documents'];self.assertEqual(sum(r['status']=='ok' for r in rows),1);self.assertEqual(sum(r['status']=='needs_input' for r in rows),2)

 def test_real_database_lock_returns_retryable_response_then_recovers(self):
  self.seed()
  import backend.db.database as database
  lock=sqlite3.connect(database.DB_PATH);lock.execute('BEGIN IMMEDIATE')
  try:
   start=time.monotonic();response=self.client.post(f'/api/cases/{self.cid}/screen/jobs');self.assertEqual(response.status_code,503);self.assertLess(time.monotonic()-start,1)
  finally:lock.rollback();lock.close()
  job=self.job();jobs.work(job);self.assertEqual(jobs.get(self.cid,job)['status'],'completed')

 def test_late_worker_failure_cannot_overwrite_resumed_job(self):
  self.seed();job=self.job();entered=threading.Event();release=threading.Event()
  def delayed_failure(*args):
   entered.set();release.wait(3);raise RuntimeError('late worker failure')
  with patch.object(service,'compare_documents',side_effect=delayed_failure):
   thread=threading.Thread(target=jobs.work,args=(job,));thread.start();self.assertTrue(entered.wait(3));jobs.cancel(self.cid,job);jobs.resume(self.cid,job);release.set();thread.join(3);self.assertFalse(thread.is_alive())
  self.assertEqual(jobs.get(self.cid,job)['status'],'queued');jobs.work(job);self.assertEqual(jobs.get(self.cid,job)['status'],'completed')
