"""Authentication and disclosure contract tests; no model success is simulated."""
import json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
os.environ['BIAOZHENG_TESTING']='1'
from backend.main import app
from backend import security
from backend.db import database
from backend.agent import store

class DemoSecurityTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.hashed=security.password_hash('synthetic-demo-password-123')
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.data=self.root/'data';self.data.mkdir()
  self.patches=[patch.dict(os.environ,{'BIAOZHENG_FORCE_AUTH':'1','BIAOZHENG_PUBLIC_ORIGIN':'https://demo.example.test'}),patch.object(database,'DATA_DIR',self.data),patch.object(database,'DB_PATH',self.data/'cases.db')]
  for p in self.patches:p.start()
  self.write_credentials();database.initialize();store.initialize_agent();security.initialize();self.client=TestClient(app,base_url='https://demo.example.test')
 def tearDown(self):
  self.client.close()
  for p in reversed(self.patches):p.stop()
  self.tmp.cleanup()
 def write_credentials(self,generation='one'):
  p=self.data/'demo-auth.json';p.write_text(json.dumps({'username':'demo','password_hash':self.hashed,'generation':generation}));p.chmod(0o600)
 def login(self):
  r=self.client.post('/api/auth/login',json={'username':'demo','password':'synthetic-demo-password-123'},headers={'Origin':'https://demo.example.test'});self.assertEqual(r.status_code,200,r.text)
  self.headers={'Origin':'https://demo.example.test','X-CSRF-Token':r.json()['csrf_token']};return r
 def test_all_business_resources_require_session(self):
  for path in ('/api/cases','/api/cases/x','/api/files/x','/api/runs/x','/api/runs/x/events','/api/reports/x/html','/api/health'):
   self.assertEqual(self.client.get(path).status_code,401,path)
  self.assertEqual(self.client.get('/api/auth/session').json()['authenticated'],False)
 def test_secure_cookie_csrf_and_logout_revocation(self):
  r=self.login();cookie=r.headers['set-cookie'];self.assertIn('HttpOnly',cookie);self.assertIn('Secure',cookie);self.assertIn('SameSite=strict',cookie)
  self.assertEqual(self.client.post('/api/cases',json={'name':'拒绝'}).status_code,403)
  self.assertEqual(self.client.post('/api/cases',json={'name':'拒绝'},headers={**self.headers,'Origin':'https://evil.test'}).status_code,403)
  self.assertEqual(self.client.post('/api/cases',json={'name':'演示项目'},headers=self.headers).status_code,200)
  raw=self.client.cookies.get(security.COOKIE);self.assertEqual(self.client.post('/api/auth/logout',headers=self.headers).status_code,200)
  self.client.cookies.set(security.COOKIE,raw);self.assertEqual(self.client.get('/api/cases').status_code,401)
 def test_password_rotation_and_expiration(self):
  self.login();self.write_credentials('two');self.assertEqual(self.client.get('/api/cases').status_code,401)
  self.login()
  with security.connect() as c:c.execute('UPDATE sessions SET created=?',(time.time()-security.ABSOLUTE-1,))
  self.assertEqual(self.client.get('/api/cases').status_code,401)
 def test_internal_routes_never_exposed_to_demo_account(self):
  self.login()
  for path in ('/api/runs/x/models/y','/api/runs/x/tools/y','/api/reports/x/snapshot'):
   self.assertEqual(self.client.get(path).status_code,403,path)
  for path in ('/docs','/openapi.json','/.env','/.git/config','/workspace/assets/x.js.map','/static/app.js','/workspace/index.html'):
   self.assertEqual(self.client.get(path).status_code,404,path)
 def test_wrong_login_throttle_and_origin(self):
  body={'username':'demo','password':'wrong'}
  self.assertEqual(self.client.post('/api/auth/login',json=body).status_code,403)
  for _ in range(5):self.assertEqual(self.client.post('/api/auth/login',json=body,headers={'Origin':'https://demo.example.test'}).status_code,401)
  self.assertEqual(self.client.post('/api/auth/login',json=body,headers={'Origin':'https://demo.example.test'}).status_code,429)
 def test_sse_filters_internal_records_and_json_removes_design_fields(self):
  self.login();cid=self.client.post('/api/cases',json={'name':'演示项目'},headers=self.headers).json()['id'];rid=store.create(cid)
  store.emit(rid,'model_request',{'request_key':'private-model-key','instruction':'DO_NOT_LEAK'})
  store.emit(rid,'decision',{'reason':'private-planning'})
  store.emit(rid,'completed',{'completed':1,'total':1});store.update(rid,status='completed',final_json=json.dumps({'hypotheses':[{'normal_explanations':['private-rule'],'rule_version':'private-version','stop_reason':'已核对原文'}]}))
  stream=self.client.get('/api/runs/'+rid+'/events');self.assertNotIn('private-',stream.text);self.assertNotIn('DO_NOT_LEAK',stream.text);self.assertIn('completed',stream.text)
  result=self.client.get('/api/runs/'+rid);self.assertEqual(result.status_code,200);self.assertNotIn('private-',result.text);self.assertIn('已核对原文',result.text)
 def test_unknown_host_and_unsafe_origin_configuration_fail_closed(self):
  self.assertEqual(self.client.get('/api/auth/session',headers={'Host':'evil.test'}).status_code,400)
  with patch.dict(os.environ,{'BIAOZHENG_PUBLIC_ORIGIN':'http://public.example.test'}):
   with self.assertRaises(RuntimeError):security.initialize()
 def test_password_hash_and_session_store_contain_no_plain_password_or_session_cookie(self):
  r=self.login();raw=self.client.cookies.get(security.COOKIE)
  self.assertNotIn('synthetic-demo-password',self.hashed)
  with security.connect() as c:
   row=dict(c.execute('SELECT * FROM sessions').fetchone());self.assertNotEqual(row['token'],raw)
  self.assertEqual((self.data/'demo-auth.json').stat().st_mode&0o077,0)
  self.assertEqual((self.data/'demo-auth.sqlite').stat().st_mode&0o077,0)
  self.assertFalse(r.json()['diagnostics'])
