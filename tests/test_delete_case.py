from test_p3_api import P3ApiTests
import sqlite3
from contextlib import closing
from unittest.mock import patch
from backend.db import db
from backend.db.case_purge import purge_pending
from backend.agent.store import initialize_agent

class DeleteCaseTests(P3ApiTests):
 def setUp(self):
  super().setUp();initialize_agent()
 def test_delete_erases_project_and_local_material(self):
  fid=self.add('材料.txt','合成材料','bid','甲')
  other=self.client.post('/api/cases',json={'name':'保留项目'}).json()['id']
  r=self.client.delete(f'/api/cases/{self.cid}');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['status'],'deleted')
  ids=[x['id'] for x in self.client.get('/api/cases').json()];self.assertNotIn(self.cid,ids);self.assertIn(other,ids)
  self.assertEqual(self.client.get(f'/api/cases/{self.cid}').status_code,404);self.assertEqual(self.client.get(f'/api/files/{fid}').status_code,404)
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/files',files={'files':('新材料.txt',b'hello','text/plain')}).status_code,404)
  with db() as c:self.assertIsNone(c.execute('SELECT 1 FROM files WHERE id=?',(fid,)).fetchone())
  self.assertFalse((self.root/'data'/fid).exists());self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,404)
 def test_delete_refuses_active_investigation_and_upload(self):
  with db() as c:c.execute("INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status) VALUES('run',?,0,'thread','running')",(self.cid,))
  self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,409)
  with db() as c:
   c.execute("UPDATE agent_runs SET status='complete' WHERE id='run'")
   c.execute("INSERT INTO parse_jobs(id,case_id,name,status) VALUES('job',?,'file','running')",(self.cid,))
  self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,409)
  with db() as c:c.execute("UPDATE parse_jobs SET status='completed' WHERE id='job'")
  self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,200)

 def test_legacy_purge_removes_saved_copies_and_retains_other_projects(self):
  from backend.material_analysis.store import install as install_materials
  install_materials()
  fid=self.add('旧材料.txt','专属旧材料','bid','甲')
  other=self.client.post('/api/cases',json={'name':'保留项目'}).json()['id']
  root=self.root/'data'
  backup=root/'backups';backup.mkdir()
  shared='a'*64;exclusive='b'*64
  (root/'material-regions').mkdir()
  for image in (shared,exclusive):(root/'material-regions'/image).write_bytes(b'image')
  with db() as c:
   c.execute("INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status) VALUES('old-run',?,0,'old-thread','completed')",(self.cid,))
   c.execute("INSERT INTO deleted_cases(case_id) VALUES(?)",(self.cid,))
   for ident,cid,image in (('a',self.cid,shared),('b',other,shared),('c',self.cid,exclusive)):
    c.execute("INSERT INTO material_sources VALUES(?,?,?,0,'region','',json_object('image_hash',?))",(ident,cid,fid,image))
  with db() as c, closing(sqlite3.connect(backup/'old.sqlite')) as snapshot:c.backup(snapshot)
  checkpoints=root/'agent-checkpoints.sqlite'
  with closing(sqlite3.connect(checkpoints)) as c, c:
   for table in ('checkpoints','writes'):
    c.execute(f'CREATE TABLE {table}(thread_id TEXT, payload TEXT)')
    c.executemany(f'INSERT INTO {table} VALUES(?,?)',[('old-thread','old data'),('active-thread','keep')])
  with patch('backend.db.case_purge._unlink',side_effect=OSError('temporary issue')):
   with self.assertRaises(OSError):purge_pending()
  self.assertEqual(self.client.get(f'/api/cases/{self.cid}').status_code,404)
  self.assertEqual(purge_pending(),1)
  self.assertEqual(purge_pending(),0)
  assert not (root/fid).exists()
  assert not (root/'material-regions'/exclusive).exists()
  assert (root/'material-regions'/shared).exists()
  for path in (self.root/'db.sqlite',backup/'old.sqlite'):
   with closing(sqlite3.connect(path)) as c:
    self.assertEqual(c.execute('SELECT id FROM cases').fetchall(),[(other,)])
    self.assertIsNone(c.execute('SELECT 1 FROM agent_runs WHERE id=?',('old-run',)).fetchone())
    self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
  with closing(sqlite3.connect(checkpoints)) as c, c:
   for table in ('checkpoints','writes'):
    self.assertEqual(c.execute(f'SELECT thread_id FROM {table}').fetchall(),[('active-thread',)])
