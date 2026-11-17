import io,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import backend.db.database as database
import os
os.environ['BIAOZHENG_TESTING']='1'
from backend.main import app
from test_p3_tools import BASE, UNIQUE

class P3ApiTests(unittest.TestCase):
 def setUp(self):
  from unittest.mock import patch
  extension=patch.dict('os.environ',{'BIAOZHENG_MATERIAL_ANALYSIS':'0'});extension.start();self.addCleanup(extension.stop)
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'data').mkdir()
  self.patches=[patch.object(database,'DB_PATH',self.root/'db.sqlite'),patch.object(database,'DATA_DIR',self.root/'data'),patch('backend.api.routes.ROOT',self.root),patch('backend.tools.service.ROOT',self.root),patch('backend.ingestion.lot_scope.ROOT',self.root),patch('backend.agent.graph.DATA_DIR',self.root/'data')]
  for p in self.patches:p.start()
  database.initialize();self.client=TestClient(app)
  self.cid=self.client.post('/api/cases',json={'name':'测试'}).json()['id']
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single'})
 def tearDown(self):
  self.client.close()
  for p in self.patches:p.stop()
  self.temp.cleanup()
 def add(self,name,text,role,bidder=''):
  r=self.client.post('/api/cases/'+self.cid+'/files',files={'files':(name,text.encode(),'text/plain')});self.assertEqual(r.status_code,200);self.assertNotIn('error',r.json()[0]);doc=next(x for x in self.client.get('/api/cases/'+self.cid).json()['files'] if x['name']==name)
  self.assertEqual(self.client.put(f"/api/cases/{self.cid}/files/{doc['id']}/role",json={'role':role,'bidder_id':bidder,**({'quote_basis':'unit_price'} if role=='quote' else {})}).status_code,200);return doc['id']
 def test_case_screen_and_evidence_access(self):
  self.add('模板.txt',BASE,'tender_template');self.add('甲.txt',BASE+'\n'+UNIQUE,'bid','甲');self.add('乙.txt',BASE+'\n'+UNIQUE,'bid','乙')
  history=Path('fixtures/demo/p3/history.csv').read_text();self.add('历史.csv',history,'history')
  r=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(r.status_code,200);results=r.json()['results'];texts=[x for x in results if x['tool']=='compare_documents'];self.assertEqual(len(texts),1);self.assertTrue(texts[0]['findings_candidates']);self.assertGreaterEqual(len(texts[0]['evidence_ids']),3)
  evidence=self.client.get(f"/api/cases/{self.cid}/evidence/{texts[0]['evidence_ids'][0]}");self.assertEqual(evidence.status_code,200);self.assertIn('file_id',evidence.json())
  latest=self.client.get(f'/api/cases/{self.cid}/screen/latest').json();self.assertFalse(latest['stale']);self.assertIsNotNone(latest['result'])
  self.add('补充.txt','新材料','supplement');self.assertTrue(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
  other=self.client.post('/api/cases',json={'name':'其他'}).json()['id'];self.assertEqual(self.client.get(f"/api/cases/{other}/evidence/{texts[0]['evidence_ids'][0]}").status_code,404)
  history_result=next(x for x in results if x['tool']=='screen_history');self.assertEqual(history_result['metrics']['output']['OCID']['H1']['R028'],1.0);self.assertTrue(history_result['findings_candidates']);self.assertEqual(len(history_result['evidence_ids']),21)
 def test_quotes_are_taken_from_cells_and_recomputed(self):
  header='清单编码,规格,单位,报价,币种,税口径,类别\n'
  a=header+''.join(f'{i},规格,项,{i*100},CNY,含税,普通\n' for i in range(1,7))
  b=header+''.join(f'{i},规格,项,{i*102},CNY,含税,普通\n' for i in range(1,7))
  self.add('报价甲.csv',a,'quote','甲');self.add('报价乙.csv',b,'quote','乙')
  results=self.client.post(f'/api/cases/{self.cid}/screen').json()['results'];q=next(x for x in results if x['tool']=='analyze_quote_pattern')
  self.assertEqual(q['status'],'ok');self.assertEqual(q['metrics']['valid_count'],6);self.assertIn('固定比例',q['findings_candidates'][0]['patterns']);self.assertEqual(set(q['evidence_ids']),{eid for item in q['metrics']['items'] for side in ('a_field_sources','b_field_sources') for eid in item[side].values()})
  e=self.client.get(f"/api/cases/{self.cid}/evidence/{q['evidence_ids'][0]}").json();self.assertIn('row',e['source_location'])
 def test_frozen_synthetic_demo_end_to_end(self):
  root=Path('fixtures/demo/p3')
  for name,role,bidder in [('招标模板.txt','tender_template',''),('甲投标文件.txt','bid','甲'),('乙投标文件.txt','bid','乙'),('甲报价.csv','quote','甲'),('乙报价.csv','quote','乙'),('history.csv','history','')]:
   self.add(name,(root/name).read_text(),role,bidder)
  result=self.client.post(f'/api/cases/{self.cid}/screen').json()['results']
  text=next(r for r in result if r['tool']=='compare_documents');price=next(r for r in result if r['tool']=='analyze_quote_pattern');entity=next(r for r in result if r['tool']=='extract_and_link_entities');history=next(r for r in result if r['tool']=='screen_history')
  self.assertTrue(text['findings_candidates']);self.assertTrue(text['exclusions'])
  self.assertEqual(price['metrics']['valid_count'],6);self.assertIn('固定比例',price['findings_candidates'][0]['patterns']);self.assertEqual(len(price['exclusions']),1)
  self.assertEqual(len(entity['findings_candidates']),2);self.assertEqual(history['metrics']['output']['OCID']['H1']['R028'],1.0)
  for r in (text,price,entity,history):self.assertTrue(r['evidence_ids'])
 def test_missing_role_and_cross_case(self):
  d=self.add('a.txt',BASE,'bid','甲');r=self.client.put(f'/api/cases/other/files/{d}/role',json={'role':'bid','bidder_id':'x'});self.assertEqual(r.status_code,404)
  self.assertEqual(self.client.put(f'/api/cases/{self.cid}/files/{d}/role',json={'role':'bid','bidder_id':''}).status_code,422)
