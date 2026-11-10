import hashlib,io,unittest
from unittest.mock import patch
from pypdf import PdfReader
from test_p3_api import P3ApiTests
from test_p3_tools import BASE,UNIQUE
import backend.agent.graph as graph
from backend.agent.store import initialize_agent

class ReportTests(P3ApiTests):
 def setUp(self):
  super().setUp();initialize_agent();self.graphpatch=patch.object(graph,'DATA_DIR',self.root/'data');self.graphpatch.start()
 def tearDown(self):self.graphpatch.stop();super().tearDown()
 def test_immutable_report_and_evidence(self):
  self.add('模板.txt',BASE,'tender_template');self.add('甲.txt',BASE+'\n'+UNIQUE,'bid','甲');self.add('乙.txt',BASE+'\n'+UNIQUE,'bid','乙')
  self.client.post(f'/api/cases/{self.cid}/screen');findings=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];self.assertTrue(findings)
  f=findings[0];self.client.post(f"/api/finding-versions/{f['id']}/reviews",json={'decision':'confirmed','note':'测试复核说明'})
  r=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(r.status_code,201,r.text);rid=r.json()['id']
  h=self.client.get(f'/api/reports/{rid}/html');p=self.client.get(f'/api/reports/{rid}/pdf');self.assertEqual(h.status_code,200);self.assertIn('合成演示',h.text);self.assertIn('测试复核说明',h.text);self.assertIn('/evidence/',h.text)
  reader=PdfReader(io.BytesIO(p.content));fonts=[v.get_object() for page in reader.pages for v in page['/Resources']['/Font'].values()];self.assertTrue(any(x.get('/FontDescriptor') and x['/FontDescriptor'].get_object().get('/FontFile2') for x in fonts));text=''.join(page.extract_text() for page in reader.pages);self.assertIn('围串标线索调查报告',text);self.assertIn('测试复核说明',text)
  snap=self.client.get(f'/api/reports/{rid}/snapshot').json();self.assertTrue(snap['evidence']);self.assertEqual(snap['material_revision'],r.json()['material_revision'])
  old=(hashlib.sha256(h.content).hexdigest(),hashlib.sha256(p.content).hexdigest());self.add('新增.txt','补充材料','supplement')
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/reports',json={}).status_code,409)
  self.assertEqual(old,(hashlib.sha256(self.client.get(f'/api/reports/{rid}/html').content).hexdigest(),hashlib.sha256(self.client.get(f'/api/reports/{rid}/pdf').content).hexdigest()))
  self.client.post(f'/api/cases/{self.cid}/screen');new=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(new.status_code,201,new.text);self.assertGreater(new.json()['material_revision'],r.json()['material_revision'])
 def test_forged_evidence_is_rejected(self):
  import json
  from backend.db import db
  self.add('模板.txt',BASE,'tender_template');self.add('甲.txt',BASE+'\n'+UNIQUE,'bid','甲');self.add('乙.txt',BASE+'\n'+UNIQUE,'bid','乙');self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:
   row=c.execute('SELECT id,result_json FROM screen_runs WHERE case_id=?',(self.cid,)).fetchone();data=json.loads(row['result_json']);data['results'][0]['evidence_ids'].append('badid');c.execute('UPDATE screen_runs SET result_json=? WHERE id=?',(json.dumps(data),row['id']))
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/reports',json={}).status_code,409)
 def test_tampered_source_is_rejected(self):
  self.add('模板.txt',BASE,'tender_template');a=self.add('甲.txt',BASE+'\n'+UNIQUE,'bid','甲');self.add('乙.txt',BASE+'\n'+UNIQUE,'bid','乙');self.client.post(f'/api/cases/{self.cid}/screen');(self.root/'data'/a).write_text('tampered')
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/reports',json={}).status_code,409)
