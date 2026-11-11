import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import backend.db.database as database
from backend.main import app
from backend.tools.s8_mixed import inspect_mixed_documents

class S8ApiTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);(root/'data').mkdir()
  self.patches=[patch.object(database,'DB_PATH',root/'db.sqlite'),patch.object(database,'DATA_DIR',root/'data')]
  for p in self.patches:p.start()
  database.initialize();database.initialize();self.client=TestClient(app)
  self.case=self.client.post('/api/cases',json={'name':'合成'}).json()['id']
  self.url=f'/api/cases/{self.case}/s8-records'
  self.rec={'case_id':self.case,'lot_id':'L','bidder_id':'A','source_system':'synthetic','external_id':'one','kind':'member','role':'project_manager','name':'张某','subject_type':'person','source_type':'platform_event','source_id':'event-1'}
 def tearDown(self):
  self.client.close()
  for p in self.patches:p.stop()
  self.tmp.cleanup()
 def test_platform_registration_replay_and_correction(self):
  self.assertEqual(self.client.post(self.url,json=self.rec).status_code,400)
  self.client.post(f'/api/cases/{self.case}/business-bidders',json={'lot_id':'L','bidder_id':'A','source_system':'synthetic'})
  a=self.client.post(self.url,json=self.rec);self.assertEqual(a.status_code,200,a.text)
  self.assertTrue(self.client.post(self.url,json=self.rec).json()['replayed'])
  self.assertEqual(self.client.post(self.url,json={**self.rec,'name':'李某'}).status_code,409)
  b={**self.rec,'external_id':'two','name':'李某','supersedes_id':a.json()['id']}
  self.assertEqual(self.client.post(self.url,json=b).status_code,200)
  self.assertEqual(self.client.post(self.url,json={**b,'external_id':'three'}).status_code,409)
  self.assertEqual(self.client.post(self.url,json={**self.rec,'external_id':'four','verification_status':'confirmed'}).status_code,422)
  self.assertNotIn('identifier_value',self.client.get(self.url).json()['records'][0])
 def test_bad_document_source(self):
  bad={**self.rec,'source_type':'document','source_id':'made-up'}
  self.assertEqual(self.client.post(self.url,json=bad).status_code,422)
 def test_mixed_fields_and_context(self):
  docs=[{'bidder_id':'A','blocks':[{'source':'s1','text':'营业执照持有人：乙方建筑有限公司','location':{'page':1}},{'source':'s2','text':'业绩 投标人名称：乙方建筑有限公司','location':{'page':2}}]}]
  names={'B':[{'name':'乙方建筑有限公司','evidence_id':'id-b'}]}
  r=inspect_mixed_documents(docs,names)
  self.assertEqual(len(r.findings_candidates),1);self.assertEqual(len(r.exclusions),1);self.assertEqual(r.status,'partial')
  self.assertEqual(set(r.evidence_ids),{'s1','s2','id-b'})
  docs[0]['blocks']=[{'source':'h','text':'过往业绩','location':{'page':1}},{'source':'s','text':'投标人名称：乙方建筑有限公司','location':{'page':1}}]
  r=inspect_mixed_documents(docs,names);self.assertEqual(len(r.findings_candidates),0);self.assertEqual(len(r.exclusions),1)

 def test_reasonable_context_and_ambiguous_names_are_not_mixed(self):
  names={'B':[{'name':'合成乙方建设有限公司','evidence_id':'other'}]}
  for context in ('业绩','联合体','招标人','分包','模板'):
   docs=[{'bidder_id':'A','blocks':[{'source':'s','text':context+' 投标人名称：合成乙方建设有限公司','location':{'page':1}}]}]
   result=inspect_mixed_documents(docs,names);self.assertFalse(result.findings_candidates);self.assertEqual(len(result.exclusions),1)
  ambiguous={'A':[{'name':'合成乙方建设有限公司','evidence_id':'own'}],**names}
  result=inspect_mixed_documents([{'bidder_id':'A','blocks':[{'source':'s','text':'投标人名称：合成乙方建设有限公司','location':{}}]}],ambiguous)
  self.assertFalse(result.findings_candidates);self.assertEqual(len(result.exclusions),1)
  result=inspect_mixed_documents([{'bidder_id':'A','blocks':[]}],{})
  self.assertEqual(result.status,'needs_input')
 def test_same_sources_can_keep_independent_person_and_organization_findings(self):
  from backend.db import db
  from backend.db.reviews import insert_snapshot
  base={'relation':'identifier_match','subjects':['A','B'],'roles':['授权代理人','授权代理人'],'sources':['source-a','source-b']}
  groups=[{'status':'ok','tool':'screen_bid_handlers','findings_candidates':[{**base,'subject_type':'person','subject_names':['张三','张三']},{**base,'subject_type':'organization','subject_names':['合成机构有限公司','合成机构有限公司']}]}]
  with db() as c:
   revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.case,)).fetchone()['revision'];insert_snapshot(c,{'case_id':self.case,'material_revision':revision,'results':groups})
   count=c.execute("SELECT count(*) FROM case_findings WHERE case_id=? AND kind='screen_bid_handlers'",(self.case,)).fetchone()[0]
  self.assertEqual(count,2)
 def test_rule_change_invalidates_existing_findings_once(self):
  from backend.db import db
  with db() as c:
   c.execute("INSERT INTO case_findings(id,case_id,stable_key,kind) VALUES('f',?,'key','screen_management_members')",(self.case,));before=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.case,)).fetchone()['revision'];c.execute("UPDATE s8_rule_state SET fingerprint='old' WHERE id=1")
  database.initialize();database.initialize()
  with db() as c:
   after=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.case,)).fetchone()['revision'];self.assertEqual(after,before+1);self.assertTrue(c.execute("SELECT 1 FROM case_findings WHERE id='f'").fetchone())
 def test_unreadable_seal_or_empty_pages_are_not_cleared(self):
  docs=[{'bidder_id':'A','blocks':[]}];names={'B':[{'name':'合成乙方建设有限公司','evidence_id':'s'}]}
  result=inspect_mixed_documents(docs,names,require_lot=True)
  self.assertEqual(result.status,'needs_input');self.assertFalse(result.findings_candidates);self.assertTrue(any('印章' in warning for warning in result.warnings))
