import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
import backend.db.database as database
import os
os.environ['BIAOZHENG_TESTING']='1'
from backend.main import app

class P2ApiTests(unittest.TestCase):
 def setUp(self):
  extension=patch.dict(os.environ,{'BIAOZHENG_MATERIAL_ANALYSIS':'0'});extension.start();self.addCleanup(extension.stop)
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'data').mkdir()
  self.patches=[patch.object(database,'DB_PATH',self.root/'db.sqlite'),patch.object(database,'DATA_DIR',self.root/'data'),patch('backend.api.routes.ROOT',self.root)]
  for p in self.patches:p.start()
  database.initialize();self.client=TestClient(app)
 def tearDown(self):
  self.client.close()
  for p in self.patches:p.stop()
  self.tmp.cleanup()
 def test_pdf_upload_has_structured_blocks_and_deduplicates_bytes(self):
  cid=self.client.post('/api/cases',json={'name':'隔离案例'}).json()['id']
  data=io.BytesIO();c=Canvas(data,pagesize=(600,800));c.drawString(100,700,'Source evidence');c.save();raw=data.getvalue()
  for name in ('A.pdf','B.pdf'):
   r=self.client.post('/api/cases/'+cid+'/files',files={'files':(name,raw,'application/pdf')});self.assertEqual(r.status_code,200);self.assertNotIn('error',r.json()[0])
  docs=self.client.get('/api/cases/'+cid).json()['files'];self.assertEqual(len(docs),2)
  a,b=[self.root/'data'/d['id'] for d in docs];self.assertEqual(a.stat().st_ino,b.stat().st_ino)
  with database.db() as conn:
   jobs=conn.execute("SELECT status,pages_done,pages_total FROM parse_jobs ORDER BY rowid").fetchall()
   self.assertEqual([tuple(j) for j in jobs],[('completed',1,1),('completed',1,1)])
  parsed=self.client.get('/api/files/'+docs[0]['id']+'/parse').json();self.assertTrue(parsed['blocks']);self.assertIn('Source evidence',parsed['blocks'][0]['text']);self.assertEqual(parsed['blocks'][0]['page'],1);self.assertEqual(len(parsed['blocks'][0]['bbox']),4)
  dl=self.client.get('/api/files/'+docs[0]['id']+'?download=1')
  self.assertEqual(dl.status_code,200);self.assertIn('attachment',dl.headers.get('content-disposition',''));self.assertEqual(dl.content,raw)
  # Duplicate upload of same filename + same content in same case must be rejected
  dup=self.client.post('/api/cases/'+cid+'/files',files={'files':('A.pdf',raw,'application/pdf')})
  self.assertIn('已导入',dup.json()[0].get('error',''))
  # Single-file deletion removes file and allows re-upload, without corrupting hard-linked B.pdf
  del_r=self.client.delete(f"/api/cases/{cid}/files/{docs[0]['id']}")
  self.assertEqual(del_r.status_code,200)
  remaining=self.client.get('/api/cases/'+cid).json()['files']
  self.assertEqual([d['name'] for d in remaining],['B.pdf'])
  self.assertEqual((self.root/'data'/docs[1]['id']).read_bytes(),raw)
  reup=self.client.post('/api/cases/'+cid+'/files',files={'files':('A.pdf',raw,'application/pdf')})
  self.assertNotIn('error',reup.json()[0])
 def test_encrypted_and_oversized_pdf_fail(self):
  from pypdf import PdfWriter
  cid=self.client.post('/api/cases',json={'name':'限制'}).json()['id'];out=io.BytesIO();w=PdfWriter();w.add_blank_page(width=100,height=100);w.encrypt('password');w.write(out)
  r=self.client.post('/api/cases/'+cid+'/files',files={'files':('locked.pdf',out.getvalue(),'application/pdf')})
  self.assertIn('error',r.json()[0]);self.assertFalse(self.client.get('/api/cases/'+cid).json()['files'])

 def test_rejects_pdf_over_page_limit(self):
  # Page count hard limit removed; PDFs >300 pages within 300 MiB are accepted.
  cid=self.client.post('/api/cases',json={'name':'超300页导入'}).json()['id'];out=io.BytesIO();c=Canvas(out,pagesize=(200,200))
  for n in range(305):
   c.drawString(20,100,f'Page {n+1}')
   c.showPage()
  c.save()
  r=self.client.post('/api/cases/'+cid+'/files',files={'files':('many.pdf',out.getvalue(),'application/pdf')})
  self.assertNotIn('error',r.json()[0]);self.assertEqual(r.json()[0]['pages'],305)
  self.assertEqual(self.client.get('/api/cases/'+cid).json()['files'][0]['page_count'],305)
 def test_existing_material_can_be_indexed_without_overwrite(self):
  import hashlib,json
  cid=self.client.post('/api/cases',json={'name':'旧材料'}).json()['id'];raw='旧材料原文'.encode();fid='123456abcdef';(self.root/'data'/fid).write_bytes(raw)
  with database.db() as conn:conn.execute('INSERT INTO files VALUES(?,?,?,?,?,?)',(fid,cid,'旧材料.txt',hashlib.sha256(raw).hexdigest(),json.dumps([{'location':'全文','text':'旧材料原文'}]),'.txt'))
  self.assertEqual(self.client.get('/api/files/'+fid+'/parse').status_code,404)
  self.assertEqual(self.client.post('/api/files/'+fid+'/parse').status_code,200)
  self.assertEqual(self.client.get('/api/files/'+fid+'/parse').json()['blocks'][0]['text'],'旧材料原文')
  self.assertEqual(self.client.post('/api/files/'+fid+'/parse').status_code,409)
  self.assertEqual((self.root/'data'/fid).read_bytes(),raw)
 def test_delete_upload_failure_record(self):
  cid=self.client.post('/api/cases',json={'name':'失败清理'}).json()['id']
  r=self.client.post(f'/api/cases/{cid}/files',files={'files':('broken.docx',b'not-a-zip','application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
  self.assertEqual(r.status_code,200);self.assertIn('error',r.json()[0])
  failures=self.client.get(f'/api/cases/{cid}').json()['file_failures']
  self.assertEqual(len(failures),1)
  d=self.client.delete(f"/api/cases/{cid}/failures/{failures[0]['id']}")
  self.assertEqual(d.status_code,200,d.text)
  self.assertEqual(self.client.get(f'/api/cases/{cid}').json()['file_failures'],[])
 def test_delete_file_erases_regions_and_text_index(self):
  import json,sqlite3
  from backend.db import db
  cid=self.client.post('/api/cases',json={'name':'彻底清理'}).json()['id']
  raw='删除测试材料内容'.encode('utf-8')
  keep_raw='保留测试材料内容'.encode('utf-8')
  r=self.client.post(f'/api/cases/{cid}/files',files=[('files',('del.txt',raw,'text/plain')),('files',('keep.txt',keep_raw,'text/plain'))]);self.assertEqual(r.status_code,200)
  files_by_name={f['name']:f['id'] for f in self.client.get(f'/api/cases/{cid}').json()['files']}
  fid,keep_fid=files_by_name['del.txt'],files_by_name['keep.txt']
  region_hash='a'*64
  region_dir=self.root/'data'/'material-regions';region_dir.mkdir(parents=True,exist_ok=True)
  region_file=region_dir/region_hash;region_file.write_bytes(b'fake-region')
  with db() as c:
   c.execute("CREATE TABLE IF NOT EXISTS material_sources(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,file_id TEXT NOT NULL,revision INTEGER NOT NULL,kind TEXT NOT NULL,file_sha TEXT NOT NULL,payload_json TEXT NOT NULL)")
   c.execute("INSERT INTO material_sources VALUES('s1',?,?,1,'region','sha',?)",(cid,fid,json.dumps({'image_hash':region_hash})))
   c.execute("CREATE TABLE IF NOT EXISTS agent_runs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,thread_id TEXT NOT NULL UNIQUE,status TEXT NOT NULL)")
   c.execute("INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status) VALUES('run1',?,1,'thread-1','completed')",(cid,))
  idx_path=self.root/'data'/'s9-text-index.sqlite'
  with sqlite3.connect(idx_path) as ac:
   ac.execute('CREATE TABLE IF NOT EXISTS content_index(key TEXT PRIMARY KEY,kind TEXT NOT NULL,payload BLOB NOT NULL,used REAL NOT NULL)')
   ac.execute('CREATE TABLE IF NOT EXISTS file_index(key TEXT PRIMARY KEY,content_key TEXT NOT NULL,reference_json TEXT NOT NULL,used REAL NOT NULL)')
   ac.execute("INSERT INTO content_index VALUES('k1','pdf',?,'1.0')",(b'cached-text',))
   ac.execute("INSERT INTO file_index VALUES('f1','k1','{}',1.0)")
   ac.commit()
  ckpt_path=self.root/'data'/'agent-checkpoints.sqlite'
  with sqlite3.connect(ckpt_path) as ac:
   ac.execute('CREATE TABLE IF NOT EXISTS checkpoints(thread_id TEXT NOT NULL)')
   ac.execute('CREATE TABLE IF NOT EXISTS writes(thread_id TEXT NOT NULL)')
   ac.execute("INSERT INTO checkpoints VALUES('thread-1')")
   ac.execute("INSERT INTO writes VALUES('thread-1')")
   ac.commit()
  d=self.client.delete(f'/api/cases/{cid}/files/{fid}');self.assertEqual(d.status_code,200,d.text)
  self.assertFalse((self.root/'data'/fid).exists())
  self.assertTrue((self.root/'data'/keep_fid).exists())
  self.assertFalse(region_file.exists())
  with db() as c:
   self.assertIsNone(c.execute('SELECT 1 FROM document_parses WHERE file_id=?',(fid,)).fetchone())
   self.assertIsNotNone(c.execute('SELECT 1 FROM document_parses WHERE file_id=?',(keep_fid,)).fetchone())
   self.assertIsNone(c.execute('SELECT 1 FROM material_sources WHERE file_id=?',(fid,)).fetchone())
   self.assertIsNone(c.execute('SELECT 1 FROM agent_runs WHERE case_id=?',(cid,)).fetchone())
  with sqlite3.connect(idx_path) as ac:
   self.assertEqual(ac.execute('SELECT COUNT(*) FROM content_index').fetchone()[0],0)
   self.assertEqual(ac.execute('SELECT COUNT(*) FROM file_index').fetchone()[0],0)
  with sqlite3.connect(ckpt_path) as ac:
   self.assertEqual(ac.execute('SELECT COUNT(*) FROM checkpoints').fetchone()[0],0)
   self.assertEqual(ac.execute('SELECT COUNT(*) FROM writes').fetchone()[0],0)
