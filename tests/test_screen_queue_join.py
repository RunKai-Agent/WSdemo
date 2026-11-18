import json,time,unittest
from unittest.mock import patch
from test_p3_api import P3ApiTests
from backend.db import db
from backend.s9 import jobs
from backend.material_analysis import store
class QueueJoinTests(unittest.TestCase):
 setUp=P3ApiTests.setUp
 tearDown=P3ApiTests.tearDown
 add=P3ApiTests.add
 def seed(self):
  self.add('模板.txt','本项目施工要求','tender_template')
  self.add('甲.txt','独立施工方案和项目组织要求','bid','甲')
  self.add('乙.txt','独立的施工安排和进度计划','bid','乙')
  result=jobs.run_sync(self.cid)
  with db() as c:done=c.execute("SELECT id FROM s9_jobs WHERE case_id=? AND status='completed'",(self.cid,)).fetchone()[0]
  store.install();m=store.manifest(self.cid);now=time.time()
  with db() as c:c.execute("INSERT INTO material_analysis_jobs(id,case_id,revision,input_key,manifest_json,status,phase,created,updated) VALUES(?,?,?,?,?,'running','semantic',?,?)",('m',self.cid,m['revision'],store.digest(m),json.dumps(m),now,now))
  return done
 def test_repeated_start_joins_material_stage_without_new_job(self):
  done=self.seed()
  with patch('backend.material_analysis.jobs.enabled',return_value=True):self.assertEqual(jobs.create(self.cid),done)
  with db() as c:self.assertEqual(c.execute('SELECT count(*) FROM s9_jobs').fetchone()[0],1)
 def test_queued_duplicate_is_preserved_and_redirected(self):
  done=self.seed();duplicate=jobs.create(self.cid)
  self.assertNotEqual(done,duplicate)
  with patch('backend.material_analysis.jobs.enabled',return_value=True):self.assertEqual(jobs.create(self.cid),done)
  with db() as c:self.assertEqual(tuple(c.execute('SELECT status,error FROM s9_jobs WHERE id=?',(duplicate,)).fetchone()),('cancelled','duplicate_inflight'))
  self.assertEqual(jobs.get(self.cid,duplicate)['id'],done)
  self.assertEqual(jobs.latest(self.cid)['id'],done)
 def test_changed_materials_do_not_join_old_analysis(self):
  done=self.seed();self.add('补充.txt','本项目补充记录','supplement')
  with patch('backend.material_analysis.jobs.enabled',return_value=True):self.assertNotEqual(jobs.create(self.cid),done)
 def test_real_queue_explains_material_lock(self):
  self.seed();queued=jobs.create(self.cid)
  self.assertIn('上一轮材料检查',jobs.get(self.cid,queued)['queue_reason'])
 def test_api_exposes_current_material_phase(self):
  from backend.api.s9_jobs import with_material_check
  done=self.seed()
  with patch('backend.material_analysis.jobs.enabled',return_value=True):row=with_material_check(self.cid,jobs.get(self.cid,done))
  self.assertTrue(row['material_check']['pending']);self.assertEqual(row['material_check']['phase'],'semantic')
