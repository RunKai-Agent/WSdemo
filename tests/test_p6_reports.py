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
  h=self.client.get(f'/api/reports/{rid}/html');p=self.client.get(f'/api/reports/{rid}/pdf');self.assertEqual(h.status_code,200);self.assertIn('合成演示',h.text);self.assertIn('测试复核说明',h.text);self.assertIn('data-evidence-ids=',h.text)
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
 def test_legacy_reading_preserves_original_and_snapshot(self):
  import json
  from backend.db import db
  self.add('模板.txt',BASE,'tender_template');self.add('甲的详细材料名称.txt',UNIQUE,'bid','甲');self.add('乙的详细材料名称.txt',UNIQUE,'bid','乙');self.client.post(f'/api/cases/{self.cid}/screen')
  result=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(result.status_code,201,result.text);rid=result.json()['id']
  legacy_html=b'<html>archived-original-sha</html>';legacy_pdf=b'%PDF-original'
  with db() as c:
   c.execute('UPDATE report_snapshots SET html_blob=?,pdf_blob=? WHERE id=?',(legacy_html,legacy_pdf,rid))
   before=tuple(c.execute('SELECT snapshot_json,snapshot_hash,html_blob,pdf_blob FROM report_snapshots WHERE id=?',(rid,)).fetchone())
  h=self.client.get(f'/api/reports/{rid}/html');p=self.client.get(f'/api/reports/{rid}/pdf')
  self.assertEqual(h.status_code,200);self.assertIn('生成时原版',h.text);self.assertNotIn('archived-original-sha',h.text);self.assertIn('data-evidence-ids=',h.text)
  text=''.join(page.extract_text() for page in PdfReader(io.BytesIO(p.content)).pages)
  for content in (h.text,text):
   for unwanted in ('SHA-256','快照','报告留存记录','甲的详细材料名称.txt','乙的详细材料名称.txt'):self.assertNotIn(unwanted,content)
   self.assertIn('相同正文',content)
  self.assertEqual(self.client.get(f'/api/reports/{rid}/html?view=original').content,legacy_html)
  self.assertEqual(self.client.get(f'/api/reports/{rid}/pdf?view=original').content,legacy_pdf)
  self.add('新补充材料.txt','新的事实','supplement')
  self.assertEqual(h.content,self.client.get(f'/api/reports/{rid}/html').content)
  self.assertEqual(p.content,self.client.get(f'/api/reports/{rid}/pdf').content)
  with db() as c:
   self.assertEqual(before,tuple(c.execute('SELECT snapshot_json,snapshot_hash,html_blob,pdf_blob FROM report_snapshots WHERE id=?',(rid,)).fetchone()))
   snapshot=json.loads(before[0]);snapshot['case']['name']='篡改';c.execute('UPDATE report_snapshots SET snapshot_json=? WHERE id=?',(json.dumps(snapshot),rid))
  for view in ('reading','original'):self.assertEqual(self.client.get(f'/api/reports/{rid}/html?view={view}').status_code,409)

class ReadingFactTests(unittest.TestCase):
 def quote(self,amounts):
  return {'kind':'analyze_quote_pattern','detail':{'patterns':['固定比例'],'items':[{'a_amount':str(a),'b_amount':str(b),'ratio':'1.02','files':{'a':{'bidder':'东海建设'},'b':{'bidder':'西山建设'}}} for a,b in amounts]}}
 def test_quote_uses_saved_amounts_and_real_parties(self):
  from backend.reports.reading import finding_text
  self.assertEqual(finding_text(self.quote([(100,102),(200,204)])),'2个可比清单项中，西山建设报价均比东海建设高2%')
  self.assertIn('报价均相同',finding_text(self.quote([(100,100),(200,200)])))
  self.assertNotIn('高2%',finding_text(self.quote([(100,102),(200,205)])))
 def test_quote_reader_rounds_only_display_and_keeps_small_nonzero(self):
  from backend.reports.reading import finding_text
  self.assertIn('低约1.9608%',finding_text(self.quote([(102,100),(204,200)])))
  self.assertNotIn('高0%',finding_text(self.quote([('100000000000','100000000001')])))
  self.assertIn('1.000E-9%',finding_text(self.quote([('100000000000','100000000001')])))
 def test_excluded_finding_stays_out_of_pending_findings(self):
  from backend.reports.reading import sections
  s={'synthetic':True,'case':{'name':'测试','id':'case'},'created_at':'2026-01-01T00:00:00+00:00','material_revision':1,'screen':{'results':[]},'files':[],'evidence':{},'run':None,'findings':[{'kind':'extract_and_link_entities','status':'candidate','detail':{'kind':'联系电话','value':'138****5678','subjects':['东海','西山']},'evidence_ids':[],'reviews':[{'decision':'excluded','note':'已核实为公开咨询电话'}]}]}
  text='\n'.join(value for _,value,_ in sections(s))
  self.assertIn('已核实的事项',text);self.assertIn('已核实为公开咨询电话',text);self.assertNotIn('调查发现与待核实事项',text)
