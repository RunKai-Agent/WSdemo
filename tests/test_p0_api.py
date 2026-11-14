import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import backend.db.database as database
import os
os.environ['BIAOZHENG_TESTING']='1'
from backend.main import app

class ApiTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); (self.root/'data').mkdir()
  self.patches=[patch.object(database,'DB_PATH',self.root/'db.sqlite'),patch.object(database,'DATA_DIR',self.root/'data'),patch('backend.api.routes.ROOT',self.root)]
  for p in self.patches:p.start()
  database.initialize();self.client=TestClient(app)
 def tearDown(self):
  self.client.close()
  for p in self.patches:p.stop()
  self.tmp.cleanup()
 def test_health_create_and_path_guard(self):
  self.assertEqual(self.client.get('/api/health').status_code,200)
  r=self.client.post('/api/cases',json={'name':'本地测试'});self.assertEqual(r.status_code,200)
  cid=r.json()['id'];self.assertEqual(self.client.get('/api/cases/'+cid).status_code,200)
  with database.db() as c:c.execute('INSERT INTO files VALUES(?,?,?,?,?,?)',('invalid',cid,'x','s','[]','.txt'))
  (self.root/'data'/'invalid').write_text('private')
  self.assertEqual(self.client.get('/api/files/invalid').status_code,404)
  with database.db() as c:c.execute('INSERT INTO files VALUES(?,?,?,?,?,?)',('abcdef123456',cid,'y','s','[]','.txt'))
  outside=self.root/'outside.txt';outside.write_text('secret')
  (self.root/'data'/'abcdef123456').symlink_to(outside)
  self.assertEqual(self.client.get('/api/files/abcdef123456').status_code,404)
 def test_parse_status_and_failure_are_persisted(self):
  cid=self.client.post('/api/cases',json={'name':'解析状态'}).json()['id']
  response=self.client.post('/api/cases/'+cid+'/files',files=[('files',('a.txt',b'hello','text/plain')),('files',('bad.pdf',b'not a pdf','application/pdf'))])
  self.assertEqual(response.status_code,200)
  case=self.client.get('/api/cases/'+cid).json()
  self.assertEqual(case['files'][0]['parse_status'],'extracted')
  self.assertEqual(case['file_failures'][0]['name'],'bad.pdf')
  self.assertEqual(case['file_failures'][0]['reason'],'PDF 无法读取或已加密')
 def test_api_rerun_keeps_review(self):
  cid=self.client.post('/api/cases',json={'name':'测试'}).json()['id']
  files=[('files',('a.txt',b'alpha text','text/plain')),('files',('b.txt',b'beta text','text/plain'))]
  self.assertEqual(self.client.post('/api/cases/'+cid+'/files',files=files).status_code,200)
  f={'kind':'text','title':'示例','detail':'示例','evidence':[{'file_id':'a','location':'1','excerpt':'文本'}]}
  from backend.agent import store
  from backend.db.findings import persist_findings
  store.initialize_agent()
  with database.db() as c:persist_findings(c,cid,'historical',[f])
  with patch('backend.api.agent.submit') as submit:
   r=self.client.post('/api/cases/'+cid+'/run');self.assertEqual(r.status_code,202);submit.assert_called_once()
   first=self.client.get('/api/cases/'+cid).json()['findings'][0]
   self.client.patch('/api/findings/'+first['id'],json={'status':'已确认'})
   store.update(r.json()['run_id'],status='completed')
   self.assertEqual(self.client.post('/api/cases/'+cid+'/run').status_code,202)
   second=self.client.get('/api/cases/'+cid).json()['findings'][0]
   self.assertEqual(first['id'],second['id']);self.assertEqual(second['status'],'已确认')
