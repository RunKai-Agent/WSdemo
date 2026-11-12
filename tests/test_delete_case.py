from tests.test_p3_api import P3ApiTests
from backend.db import db
from backend.agent.store import initialize_agent

class DeleteCaseTests(P3ApiTests):
 def setUp(self):
  super().setUp();initialize_agent()
 def test_delete_hides_project_and_preserves_local_material(self):
  fid=self.add('材料.txt','合成材料','bid','甲')
  other=self.client.post('/api/cases',json={'name':'保留项目'}).json()['id']
  r=self.client.delete(f'/api/cases/{self.cid}');self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()['retained_locally'])
  ids=[x['id'] for x in self.client.get('/api/cases').json()];self.assertNotIn(self.cid,ids);self.assertIn(other,ids)
  self.assertEqual(self.client.get(f'/api/cases/{self.cid}').status_code,404);self.assertEqual(self.client.get(f'/api/files/{fid}').status_code,404)
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/files',files={'files':('新材料.txt',b'hello','text/plain')}).status_code,404)
  with db() as c:self.assertTrue(c.execute('SELECT 1 FROM files WHERE id=?',(fid,)).fetchone())
  self.assertTrue((self.root/'data'/fid).exists());self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,404)
 def test_delete_refuses_active_investigation_and_upload(self):
  with db() as c:c.execute("INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status) VALUES('run',?,0,'thread','running')",(self.cid,))
  self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,409)
  with db() as c:
   c.execute("UPDATE agent_runs SET status='complete' WHERE id='run'")
   c.execute("INSERT INTO parse_jobs(id,case_id,name,status) VALUES('job',?,'file','running')",(self.cid,))
  self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,409)
  with db() as c:c.execute("UPDATE parse_jobs SET status='completed' WHERE id='job'")
  self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,200)
