from tests.test_p3_api import P3ApiTests
from backend.db import initialize,db

class ProjectDisplayTests(P3ApiTests):
 def test_display_numbers_persist_and_do_not_reuse_deleted_number(self):
  first=next(x for x in self.client.get('/api/cases').json() if x['id']==self.cid);self.assertEqual(first['display_number'],'WS-0001')
  second=self.client.post('/api/cases',json={'name':'第二个'}).json();self.assertEqual(second['display_number'],'WS-0002')
  initialize();initialize()
  after=next(x for x in self.client.get('/api/cases').json() if x['id']==self.cid);self.assertEqual(after['display_number'],'WS-0001')
  from backend.agent.store import initialize_agent
  initialize_agent();self.assertEqual(self.client.delete(f"/api/cases/{second['id']}").status_code,200)
  third=self.client.post('/api/cases',json={'name':'第三个'}).json();self.assertEqual(third['display_number'],'WS-0003');self.assertNotEqual(third['id'],third['display_number'])
 def test_legacy_case_receives_stable_number_on_migration(self):
  with db() as c:c.execute("INSERT INTO cases VALUES('legacy123456','旧项目','2020-01-01T00:00:00Z')")
  initialize();a=next(x for x in self.client.get('/api/cases').json() if x['id']=='legacy123456')['display_number'];initialize();b=next(x for x in self.client.get('/api/cases').json() if x['id']=='legacy123456')['display_number'];self.assertEqual(a,b)
