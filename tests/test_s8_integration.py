from unittest.mock import patch
from tests.test_p3_api import P3ApiTests
from backend.db import db
from backend.agent.store import initialize_agent

class S8Integration(P3ApiTests):
 def setUp(self):
  super().setUp();self.graph_patch=patch('backend.agent.graph.DATA_DIR',self.root/'data');self.graph_patch.start();initialize_agent()
 def tearDown(self):
  self.graph_patch.stop();super().tearDown()
 def test_verified_members_to_screen_review_and_report(self):
  for bidder in ('甲','乙'):
   self.add(bidder+'.txt','项目经理：张三 身份证 公安机关 证件：110101199001011237','bid',bidder)
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/screen').status_code,200)
  with db() as c:rows=c.execute('SELECT e.id,m.bidder_id FROM evidence_records e JOIN document_metadata m ON e.file_id=m.file_id WHERE e.case_id=?',(self.cid,)).fetchall()
  self.assertEqual(len(rows),2)
  for row in rows:
   rec={'case_id':self.cid,'lot_id':'L','bidder_id':row['bidder_id'],'source_system':'manual','external_id':row['bidder_id'],'kind':'member','role':'project_manager','name':'张三','subject_type':'person','identifier_type':'身份证','identifier_value':'110101199001011237','issuer':'公安机关','source_type':'document','source_id':row['id'],'verification_status':'confirmed'}
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json=rec);self.assertEqual(r.status_code,200,r.text)
  response=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(response.status_code,200,response.text)
  group=next(x for x in response.json()['results'] if x['tool']=='screen_management_members');self.assertEqual(group['findings_candidates'][0]['relation'],'identifier_match');self.assertNotIn('110101199001011237',response.text)
  findings=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];self.assertTrue(any(f['kind']=='screen_management_members' for f in findings))
  report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
  html=self.client.get('/api/reports/'+report.json()['id']+'/html').text;self.assertNotIn('110101199001011237',html)
  snapshot=self.client.get('/api/reports/'+report.json()['id']+'/snapshot').text;self.assertNotIn('110101199001011237',snapshot)
 def test_explicit_lot_binding_and_extraction(self):
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'unknown'})
  a=self.add('lot-a.txt','项目经理：张三','bid','甲');b=self.add('lot-b.txt','项目经理：张三','bid','乙')
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/screen').status_code,200)
  group=next(x for x in self.client.post(f'/api/cases/{self.cid}/screen').json()['results'] if x['tool']=='screen_management_members');self.assertEqual(group['status'],'needs_input')
  for file_id in (a,b):
   url=f'/api/cases/{self.cid}/s8-document-lots';body={'file_id':file_id,'lot_id':'L1'}
   self.assertEqual(self.client.post(url,json=body).status_code,200);self.assertTrue(self.client.post(url,json=body).json()['replayed'])
  group=next(x for x in self.client.post(f'/api/cases/{self.cid}/screen').json()['results'] if x['tool']=='screen_management_members')
  self.assertEqual(group['findings_candidates'][0]['relation'],'name_match_needs_review')
 def test_xlsx_explicit_roles_preserve_cell_sources(self):
  import io
  from openpyxl import Workbook
  for bidder in ('甲','乙'):
   wb=Workbook();sheet=wb.active;sheet['A1']='安全员';sheet['B1']='李四';sheet['A2']='说明';sheet['B2']=bidder
   stream=io.BytesIO();wb.save(stream);wb.close()
   r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(bidder+'.xlsx',stream.getvalue(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')});self.assertEqual(r.status_code,200,r.text)
   fid=next(x['id'] for x in self.client.get(f'/api/cases/{self.cid}').json()['files'] if x['name']==bidder+'.xlsx')
   self.assertEqual(self.client.put(f'/api/cases/{self.cid}/files/{fid}/role',json={'role':'bid','bidder_id':bidder}).status_code,200)
   self.assertEqual(self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':fid,'lot_id':'L'}).status_code,200)
  response=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(response.status_code,200,response.text)
  group=next(x for x in response.json()['results'] if x['tool']=='screen_management_members');self.assertEqual(group['findings_candidates'][0]['relation'],'name_match_needs_review');self.assertEqual(len(group['findings_candidates'][0]['sources']),4)
 def test_scan_pdf_and_image_separate_authorization_sources(self):
  from pathlib import Path
  for i,(filename,mime) in enumerate([('合成扫描.png','image/png'),('合成扫描.pdf','application/pdf')]):
   raw=Path('fixtures/demo/s8',filename).read_bytes();r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(filename,raw,mime)});self.assertEqual(r.status_code,200,r.text);self.assertNotIn('error',r.json()[0])
   fid=next(x['id'] for x in self.client.get(f'/api/cases/{self.cid}').json()['files'] if x['name']==filename)
   self.assertEqual(self.client.put(f'/api/cases/{self.cid}/files/{fid}/role',json={'role':'bid','bidder_id':'合成甲方建设有限公司'}).status_code,200)
   self.assertEqual(self.client.post(f'/api/cases/{self.cid}/screen').status_code,200)
   with db() as c:rows=c.execute('SELECT id,excerpt,source_location FROM evidence_records WHERE case_id=? AND file_id=?',(self.cid,fid)).fetchall()
   def source(text):return next(x['id'] for x in rows if text in x['excerpt'])
   rec={'case_id':self.cid,'lot_id':'L','bidder_id':'合成甲方建设有限公司','source_system':'manual','external_id':'scan-'+str(i),'kind':'handler','role':'authorization_agent','name':'张三','subject_type':'person','identifier_type':'合成执业证','identifier_value':'SYN-A12345','issuer':'合成机构','principal':'合成甲方建设有限公司','authorization_scope':'办理本项目投标','source_type':'document','source_id':source('委托代理人：张三'),'verification_status':'confirmed','field_sources':{'role':source('委托代理人：张三'),'principal':source('合成甲方建设有限公司'),'authorization_scope':source('授权事项'),'identifier_value':source('证件编号')}}
   response=self.client.post(f'/api/cases/{self.cid}/s8-records',json=rec);self.assertEqual(response.status_code,200,response.text)
   bad={**rec,'external_id':'bad-'+str(i),'role':'project_manager','kind':'member'};self.assertEqual(self.client.post(f'/api/cases/{self.cid}/s8-records',json=bad).status_code,422)
   correction={**rec,'external_id':'corrected-'+str(i),'name':'张叁','manual_ocr_correction':True,'ocr_original_name':'张三','correction_note':'合成校正测试'}
   response=self.client.post(f'/api/cases/{self.cid}/s8-records',json=correction);self.assertEqual(response.status_code,200,response.text)
 def test_same_handler_person_and_organization_are_independent(self):
  for bidder in ('甲','乙'):
   text=f'委托代理人：张三 委托主体：{bidder} 授权事项：投标 证件类型：合成执业证 发证机关：合成机构 证件编号：SYN-P12345\n受托单位：合成代理有限公司 委托主体：{bidder} 授权事项：投标 证件类型：合成机构编号 发证机关：合成机构 机构编号：SYN-O12345'
   self.add(bidder+'.txt',text,'bid',bidder)
  self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:rows=c.execute('SELECT e.id,e.excerpt,m.bidder_id FROM evidence_records e JOIN document_metadata m ON e.file_id=m.file_id WHERE e.case_id=?',(self.cid,)).fetchall()
  for row in rows:
   org='受托单位' in row['excerpt'];bidder=row['bidder_id'];rec={'case_id':self.cid,'lot_id':'L','bidder_id':bidder,'source_system':'manual','external_id':bidder+('org' if org else 'person'),'kind':'handler','role':'authorization_agent','name':'合成代理有限公司' if org else '张三','subject_type':'organization' if org else 'person','identifier_type':'合成机构编号' if org else '合成执业证','identifier_value':'SYN-O12345' if org else 'SYN-P12345','issuer':'合成机构','principal':bidder,'authorization_scope':'投标','source_type':'document','source_id':row['id'],'verification_status':'confirmed'}
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json=rec);self.assertEqual(r.status_code,200,r.text)
  screen=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in screen['results'] if x['tool']=='screen_bid_handlers')
  self.assertEqual(len(group['findings_candidates']),2);self.assertTrue(all(x['relation']=='identifier_match' for x in group['findings_candidates']))
 def test_mixed_pdf_pages_and_reasonable_context(self):
  import io
  from reportlab.pdfgen import canvas
  from reportlab.pdfbase import pdfmetrics
  from reportlab.pdfbase.ttfonts import TTFont
  font='S8SyntheticChinese';pdfmetrics.registerFont(TTFont(font,'third_party/fonts/NotoSansSC-Regular.ttf'))
  out=io.BytesIO();pdf=canvas.Canvas(out)
  for line in ('营业执照持有人：合成乙方建设有限公司','授权书委托方：合成乙方建设有限公司','业绩 投标人名称：合成乙方建设有限公司','联合体 投标人名称：合成乙方建设有限公司'):
   pdf.setFont(font,15);pdf.drawString(40,750,line);pdf.showPage()
  pdf.save();r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('混装.pdf',out.getvalue(),'application/pdf')});self.assertEqual(r.status_code,200,r.text)
  fid=next(x['id'] for x in self.client.get(f'/api/cases/{self.cid}').json()['files'] if x['name']=='混装.pdf');self.client.put(f'/api/cases/{self.cid}/files/{fid}/role',json={'role':'bid','bidder_id':'甲'})
  b=self.add('乙.txt','投标人名称：合成乙方建设有限公司','bid','乙')
  for document_id in (fid,b):self.assertEqual(self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':document_id,'lot_id':'L'}).status_code,200)
  self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:ref=c.execute("SELECT e.id FROM evidence_records e JOIN files f ON e.file_id=f.id WHERE e.case_id=? AND f.name='乙.txt'",(self.cid,)).fetchone()['id']
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/confirmed-bidder-names',json={'bidder_id':'乙','name':'合成乙方建设有限公司','evidence_id':ref}).status_code,200)
  r=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(r.status_code,200,r.text);group=next(x for x in r.json()['results'] if x['tool']=='inspect_mixed_documents')
  self.assertEqual({x['location']['page'] for x in group['findings_candidates']},{1,2});self.assertEqual(len(group['exclusions']),2);self.assertEqual(group['status'],'partial')
  report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
  html=self.client.get('/api/reports/'+report.json()['id']+'/html').text;self.assertIn('第1页',html);self.assertIn('第2页',html);self.assertIn('疑似文件混装',html)
 def test_s8_original_tamper_cannot_support_fresh_screen(self):
  a=self.add('原件甲.txt','项目经理：张三','bid','甲');b=self.add('原件乙.txt','项目经理：张三','bid','乙')
  for fid in (a,b):self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':fid,'lot_id':'L'})
  first=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in first['results'] if x['tool']=='screen_management_members');self.assertTrue(group['findings_candidates'])
  finding=next(x for x in self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'] if x['kind']=='screen_management_members')
  with db() as c:invalid_eid=c.execute('SELECT id FROM evidence_records WHERE case_id=? AND file_id=?',(self.cid,a)).fetchone()['id']
  # Files can be content-deduplicated via hard links; replacing the directory entry
  # prevents altering another test document and simulates a corrupt original.
  path=self.root/'data'/a;path.unlink();path.write_text('tampered')
  new=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in new['results'] if x['tool']=='screen_management_members');self.assertFalse(group['findings_candidates'])
  flagged=next(x for x in self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'] if x['id']==finding['id']);self.assertTrue(flagged['invalid_source']);self.assertTrue(flagged['stale'])
  self.assertEqual(self.client.get(f'/api/cases/{self.cid}/evidence/{invalid_eid}').status_code,409)
  self.assertEqual(self.client.post('/api/finding-versions/'+finding['id']+'/reviews',json={'decision':'confirmed','note':'合成'}).status_code,409)
 def test_purchaser_agent_context_is_not_bidder_authorization(self):
  for bidder in ('甲','乙'):
   self.add(bidder+'.txt',f'招标人委托代理人：张三 委托主体：{bidder} 授权事项：投标 合成证件 合成机关 编号：SYN-001','bid',bidder)
  self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:rows=c.execute('SELECT e.id,m.bidder_id FROM evidence_records e JOIN document_metadata m ON e.file_id=m.file_id WHERE e.case_id=?',(self.cid,)).fetchall()
  for row in rows:
   bidder=row['bidder_id'];rec={'case_id':self.cid,'lot_id':'L','bidder_id':bidder,'source_system':'manual','external_id':'purchaser-'+bidder,'kind':'handler','role':'authorization_agent','name':'张三','subject_type':'person','identifier_type':'合成证件','identifier_value':'SYN-001','issuer':'合成机关','principal':bidder,'authorization_scope':'投标','source_type':'document','source_id':row['id'],'verification_status':'confirmed'}
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json=rec);self.assertEqual(r.status_code,200,r.text)
  result=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in result['results'] if x['tool']=='screen_bid_handlers');self.assertFalse(group['findings_candidates']);self.assertEqual(group['status'],'needs_input')
 def test_mixed_reference_requires_matching_confirmed_lot(self):
  a=self.add('A.txt','营业执照持有人：合成乙方建设有限公司','bid','甲');b=self.add('B.txt','投标人名称：合成乙方建设有限公司','bid','乙')
  for file_id,lot in ((a,'L1'),(b,'L2')):self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':file_id,'lot_id':lot})
  self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:ref=c.execute('SELECT id FROM evidence_records WHERE case_id=? AND file_id=?',(self.cid,b)).fetchone()['id']
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/confirmed-bidder-names',json={'bidder_id':'乙','name':'合成乙方建设有限公司','evidence_id':ref}).status_code,200)
  result=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in result['results'] if x['tool']=='inspect_mixed_documents');self.assertFalse(group['findings_candidates'])
  self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':b,'lot_id':'L1'})
  result=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in result['results'] if x['tool']=='inspect_mixed_documents');self.assertEqual(len(group['findings_candidates']),1)
 def test_confirmed_company_code_mixed_detection(self):
  alphabet='0123456789ABCDEFGHJKLMNPQRTUWXY';prefix='91350211M000100Y4';weights=(1,3,9,27,19,26,16,17,20,29,25,13,8,24,10,30,28);code=prefix+alphabet[(31-sum(alphabet.index(x)*w for x,w in zip(prefix,weights))%31)%31]
  a=self.add('A.txt','营业执照统一社会信用代码：'+code,'bid','甲');b=self.add('B.txt','统一社会信用代码：'+code,'bid','乙')
  for fid in (a,b):self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':fid,'lot_id':'L'})
  self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:ref=c.execute('SELECT id FROM evidence_records WHERE case_id=? AND file_id=?',(self.cid,b)).fetchone()['id']
  url=f'/api/cases/{self.cid}/confirmed-bidder-identifiers';body={'bidder_id':'乙','identifier':code,'evidence_id':ref}
  self.assertEqual(self.client.post(url,json={**body,'bidder_id':'甲'}).status_code,422);self.assertEqual(self.client.post(url,json=body).status_code,200);self.assertTrue(self.client.post(url,json=body).json()['replayed'])
  result=self.client.post(f'/api/cases/{self.cid}/screen').json();group=next(x for x in result['results'] if x['tool']=='inspect_mixed_documents');self.assertEqual(group['findings_candidates'][0]['field'],'统一社会信用代码');self.assertIn(ref,group['evidence_ids'])
