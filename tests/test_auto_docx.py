import io,zipfile,unittest
from unittest.mock import patch
from tests.test_p3_api import P3ApiTests
from backend.ingestion.structured import parse_structured
from backend.ingestion.auto_label import propose
from backend.ingestion.file_metadata import extract_file_metadata

def docx(body,extra=None):
 out=io.BytesIO()
 with zipfile.ZipFile(out,'w') as z:
  z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
  z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+body+'</w:body></w:document>')
  z.writestr('docProps/core.xml','<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>合成作者</dc:creator></cp:coreProperties>')
  if extra:z.writestr('word/media/image1.png',b'synthetic')
 return out.getvalue()
def para(x):return '<w:p><w:r><w:t>'+x+'</w:t></w:r></w:p>'
class DocxTests(unittest.TestCase):
 def test_word_paragraphs_table_and_images_warning(self):
  raw=docx(para('合成工程投标文件')+para('投标人名称：合成工程建设有限公司')+'<w:tbl><w:tr><w:tc>'+para('项目经理')+'</w:tc><w:tc>'+para('张三')+'</w:tc></w:tr></w:tbl>',True)
  parsed=parse_structured(raw,'.docx');self.assertIn('docx_images_unchecked',parsed['quality_flags']);self.assertEqual(parsed['cells'][1]['raw'],'张三');self.assertEqual(extract_file_metadata(raw,'.docx')['fields']['author']['value'],'合成作者')
 def test_word_headers_footers_footnotes_comments_extracted_without_noise_warning(self):
  out=io.BytesIO()
  with zipfile.ZipFile(out,'w') as z:
   z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
   z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+para('招标文件正文')+'</w:body></w:document>')
   z.writestr('word/header1.xml','<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'+para('页眉项目名称：某实验室采购')+'</w:hdr>')
   z.writestr('word/footer1.xml','<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'+para('页脚单位：测试采购中心')+'</w:ftr>')
   z.writestr('word/footnotes.xml','<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:footnote w:id="1">'+para('脚注补充说明')+'</w:footnote></w:footnotes>')
   z.writestr('word/comments.xml','<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:comment w:id="1">'+para('批注核对条款')+'</w:comment></w:comments>')
   z.writestr('word/_rels/document.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://example.gov.cn" TargetMode="External"/></Relationships>')
  parsed=parse_structured(out.getvalue(),'.docx')
  full_text=parsed['pages'][0]['text']
  self.assertIn('页眉项目名称：某实验室采购',full_text)
  self.assertIn('页脚单位：测试采购中心',full_text)
  self.assertIn('脚注补充说明',full_text)
  self.assertIn('批注核对条款',full_text)
  self.assertEqual(parsed['quality_flags'],[])
 def test_doc_ole_nul_terminated_metadata_strips_wps_trailing_garbage(self):
  class FakeMeta:
   codepage=65001
   author=b'ssz\x00Normal.dotm\x00Borisven\x00\x01\xffgarbage'
   last_saved_by=b'Borisven\x00\x02\xfeWPS Office'
   creating_application=b'WPS Office_12.1\x00extra'
  class FakeOle:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def exists(self,name):return name in ('WordDocument','\x05SummaryInformation')
   def openstream(self,name):return io.BytesIO(b'\x00'*12)
   def get_metadata(self):return FakeMeta()
  with patch('olefile.OleFileIO',return_value=FakeOle()):
   meta=extract_file_metadata(b'fake-doc','.doc')
  self.assertEqual(meta['fields']['author']['value'],'ssz')
  self.assertEqual(meta['fields']['last_modified_by']['value'],'Borisven')
  self.assertEqual(meta['fields']['creator']['value'],'WPS Office_12.1')
 def test_malformed_word_and_legacy(self):
  with self.assertRaises(ValueError):parse_structured(b'bad','.docx')
  with self.assertRaisesRegex(ValueError,'另存为'):parse_structured(b'bad','.doc')
 def test_conflicting_fields_not_autobound(self):
  parsed={'blocks':[{'text':'项目投标文件'},{'text':'投标人名称：甲方工程有限公司'},{'text':'投标人名称：乙方工程有限公司'}],'cells':[],'quality_flags':[]};result=propose('test.docx',parsed);self.assertEqual(result['bidder_id'],'');self.assertTrue(result['needs_review'])
class AutoUploadTests(P3ApiTests):
 def test_docx_upload_auto_and_manual_override(self):
  raw=docx(para('合成项目投标文件')+para('投标人名称：合成工程建设有限公司')+para('标段编号：L01'))
  r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('合成.docx',raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(r.status_code,200,r.text);self.assertNotIn('error',r.json()[0])
  file=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(file['role'],'bid');self.assertEqual(file['bidder_id'],'合成工程建设有限公司');self.assertFalse(file['auto_annotation']['needs_review'])
  self.assertEqual(self.client.put(f"/api/cases/{self.cid}/files/{file['id']}/role",json={'role':'unconfirmed','bidder_id':''}).status_code,200)
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/auto-annotate').status_code,200);file=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(file['role'],'unconfirmed');self.assertTrue(file['auto_annotation']['needs_review'])
 def test_auto_fields_are_evidence_backed_and_missing_fields_remain_pending(self):
  a=docx(para('合成项目投标文件')+para('投标人名称：合成甲方建设有限公司')+para('标段编号：L01')+para('营业执照持有人：合成乙方建设有限公司'))
  b=docx(para('合成项目投标文件')+para('投标人名称：合成乙方建设有限公司')+para('标段编号：L01'))
  for n,raw in [('甲.docx',a),('乙.docx',b)]:
   response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(n,raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(response.status_code,200,response.text);self.assertNotIn('error',response.json()[0])
  result=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(result.status_code,200,result.text)
  mixed=next(x for x in result.json()['results'] if x['tool']=='inspect_mixed_documents');self.assertEqual(len(mixed['findings_candidates']),1);self.assertTrue(any('自动提取' in x for x in mixed['warnings']))
  response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('未知.txt','没有材料角色和投标人名称'.encode(),'text/plain')});self.assertEqual(response.status_code,200)
  file=next(x for x in self.client.get(f'/api/cases/{self.cid}').json()['files'] if x['name']=='未知.txt');self.assertEqual(file['role'],'unconfirmed');self.assertTrue(file['auto_annotation']['needs_review'])
 def test_old_unlabelled_material_scans_without_overwriting_manual(self):
  raw=docx(para('合成项目投标文件')+para('投标人名称：合成工程建设有限公司')+para('标段编号：L01'))
  r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('合成.docx',raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(r.status_code,200)
  file=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(file['lot_id'],'L01');self.assertIsNotNone(file['auto_annotation'].get('auto_name_source'))
class EmbeddedWordImageTests(unittest.TestCase):
 def test_real_ocr_in_word_image_is_marked_for_review(self):
  from pathlib import Path
  out=io.BytesIO()
  with zipfile.ZipFile(out,'w') as z:
   z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'+para('合成项目投标文件')+'<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p></w:body></w:document>')
   z.writestr('word/_rels/document.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>')
   z.writestr('word/media/image1.png',Path('fixtures/demo/s8/合成扫描.png').read_bytes())
  result=parse_structured(out.getvalue(),'.docx');self.assertTrue(any(x['method']=='ocr' and '委托代理人' in x['text'] for x in result['blocks']));self.assertIn('ocr_requires_review',result['quality_flags']);self.assertTrue(propose('sample.docx',result)['needs_review'])
class LegacyDocTests(unittest.TestCase):
 @unittest.skipUnless(__import__('pathlib').Path('/usr/bin/textutil').is_file(),'macOS textutil 不可用')
 def test_actual_doc_conversion_preserves_text_and_original(self):
  import tempfile,subprocess
  from pathlib import Path
  with tempfile.TemporaryDirectory() as d:
   source=Path(d)/'source.txt';target=Path(d)/'source.doc';source.write_text('合成项目投标文件\n投标人名称：合成工程建设有限公司\n标段编号：L01\n')
   run=subprocess.run(['/usr/bin/textutil','-convert','doc',str(source),'-output',str(target)],capture_output=True,timeout=15);self.assertEqual(run.returncode,0)
   raw=target.read_bytes();result=parse_structured(raw,'.doc');self.assertIn('legacy_doc_converted',result['quality_flags']);self.assertIn('合成工程建设有限公司',result['pages'][0]['text']);self.assertEqual(target.read_bytes(),raw)
class TableFieldTests(P3ApiTests):
 def test_document_table_fields_auto_mark_with_both_sources(self):
  def cell(value):return '<w:tc>'+para(value)+'</w:tc>'
  table='<w:tbl><w:tr>'+cell('投标人名称')+cell('合成工程建设有限公司')+'</w:tr><w:tr>'+cell('标段编号')+cell('L01')+'</w:tr></w:tbl>'
  r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('表格.docx',docx(para('合成工程投标文件')+table),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(r.status_code,200,r.text)
  f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual((f['role'],f['bidder_id'],f['lot_id']),('bid','合成工程建设有限公司','L01'));self.assertFalse(f['auto_annotation']['needs_review'])
  from backend.db import db
  with db() as c:row=c.execute('SELECT evidence_id,label_evidence_id FROM auto_bidder_names WHERE case_id=?',(self.cid,)).fetchone()
  self.assertTrue(row['evidence_id']);self.assertTrue(row['label_evidence_id'])
class AutoLabelSafetyTests(unittest.TestCase):
 def test_reference_company_is_not_bidder(self):
  parsed={'blocks':[{'text':'项目投标文件'},{'text':'历史业绩：投标人名称：其他工程有限公司'}],'cells':[],'quality_flags':[]}
  result=propose('document.txt',parsed);self.assertEqual(result['bidder_id'],'');self.assertTrue(result['needs_review'])
 def test_ambiguous_quote_basis_requires_review(self):
  headers=['清单编码','规格','单位','报价'];parsed={'blocks':[],'cells':[{'sheet':'S','row':1,'column':i,'raw':v} for i,v in enumerate(headers,1)],'quality_flags':[]}
  result=propose('报价.csv',parsed);self.assertEqual(result['role'],'quote');self.assertEqual(result['quote_basis'],'');self.assertTrue(result['needs_review'])
class AutoExistingSafetyTests(P3ApiTests):
 def test_bulk_recognition_never_overwrites_manual_role(self):
  raw=docx(para('合成项目投标文件')+para('投标人名称：合成工程建设有限公司')+para('标段编号：L01'))
  self.client.post(f'/api/cases/{self.cid}/files',files={'files':('合成.docx',raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
  f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(self.client.put(f"/api/cases/{self.cid}/files/{f['id']}/role",json={'role':'bid','bidder_id':'人工指定建设有限公司'}).status_code,200)
  result=self.client.post(f'/api/cases/{self.cid}/auto-annotate');self.assertEqual(result.status_code,200);f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(f['bidder_id'],'人工指定建设有限公司');self.assertTrue(f['auto_annotation']['needs_review'])
class ExistingUnparsedTests(P3ApiTests):
 def test_bulk_scans_legacy_unparsed_material_and_invalidates_version(self):
  from backend.db import db
  raw=docx(para('合成项目投标文件')+para('投标人名称：合成工程建设有限公司')+para('标段编号：L01'))
  self.client.post(f'/api/cases/{self.cid}/files',files={'files':('旧材料.docx',raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
  f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0]
  with db() as c:
   c.execute('DELETE FROM document_parses WHERE file_id=?',(f['id'],));c.execute("UPDATE files SET content='[]' WHERE id=?",(f['id'],));before=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.cid,)).fetchone()['revision']
  response=self.client.post(f'/api/cases/{self.cid}/auto-annotate');self.assertEqual(response.status_code,200,response.text)
  f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(f['parse_status'],'extracted');self.assertEqual(f['role'],'bid')
  with db() as c:after=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.cid,)).fetchone()['revision']
  self.assertGreater(after,before)
class ImageLimitRemovalTests(unittest.TestCase):
 def test_docx_processes_more_than_50_unique_images_without_limit_flag(self):
  from backend.ingestion.limits import MAX_EMBEDDED_IMAGE_OCR
  self.assertIsNone(MAX_EMBEDDED_IMAGE_OCR)
  rel_items=[];body_refs=[];out=io.BytesIO()
  with zipfile.ZipFile(out,'w') as z:
   z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
   for i in range(60):
    rid=f'rId{i+1}';name=f'img{i+1}.png'
    rel_items.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{name}"/>')
    body_refs.append(f'<w:p><w:r><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="{rid}"/></w:r></w:p>')
    z.writestr(f'word/media/{name}',f'fake-png-{i}'.encode())
   z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+para('正文')+''.join(body_refs)+'</w:body></w:document>')
   z.writestr('word/_rels/document.xml.rels','<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(rel_items)+'</Relationships>')
  with patch('backend.ingestion.structured.parse_image',side_effect=lambda b,ext:{'blocks':[{'text':b.decode()}]}):
   parsed=parse_structured(out.getvalue(),'.docx')
  self.assertNotIn('docx_images_limit',parsed['quality_flags'])
  ocr_texts=[b['text'] for b in parsed['blocks'] if b.get('method')=='ocr']
  self.assertEqual(len(ocr_texts),60)
  self.assertIn('fake-png-59',ocr_texts)
 def test_ocr_clean_extraction_and_role_reasons_separated(self):
  # Clean OCR on a recognized document should not trigger redundant yellow OCR warnings.
  parsed={'blocks':[{'text':'某项目谈判采购文件发售稿','method':'ocr'}],'cells':[],'quality_flags':['ocr_requires_review']}
  res=propose('谈判采购文件.pdf',parsed)
  self.assertEqual(res['role'],'tender_template')
  self.assertFalse(res['needs_review'],res['reasons'])
  # Unrecognized vs conflicting role reasons are reported separately.
  unrec=propose('说明.pdf',{'blocks':[{'text':'普通说明文档'}],'cells':[],'quality_flags':[]})
  self.assertIn('未能自动识别材料类型，请手动选择',unrec['reasons'])
  conflict=propose('混合.pdf',{'blocks':[{'text':'某项目招标文件'},{'text':'某项目投标文件'}],'cells':[],'quality_flags':[]})
  self.assertTrue(any(r.startswith('同时匹配到多种材料类型') for r in conflict['reasons']),conflict['reasons'])
 def test_renamed_docx_and_encrypted_docx_handling(self):
  raw_docx=docx(para('合成项目投标文件')+para('投标人名称：合成工程建设有限公司'))
  # Real DOCX renamed to .doc parses cleanly without invoking legacy conversion.
  parsed=parse_structured(raw_docx,'.doc')
  self.assertIn('合成工程建设有限公司',parsed['pages'][0]['text'])
  self.assertEqual(extract_file_metadata(raw_docx,'.doc')['fields']['author']['value'],'合成作者')
  # Encrypted OOXML (OLE2 + EncryptedPackage) reports a clear encryption message.
  ole_encrypted=bytes.fromhex('D0CF11E0A1B11AE1')+b'\x00'*32+b'EncryptedPackage'
  with self.assertRaisesRegex(ValueError,'已加密'):
   parse_structured(ole_encrypted,'.docx')
  # Legacy OLE2 .doc renamed to .docx routes through legacy_doc conversion.
  with patch('backend.ingestion.legacy_doc.convert_legacy_doc',return_value=raw_docx) as conv:
   parsed_ole=parse_structured(bytes.fromhex('D0CF11E0A1B11AE1')+b'\x00'*64,'.docx')
  conv.assert_called_once()
  self.assertIn('合成工程建设有限公司',parsed_ole['pages'][0]['text'])
 def test_ole_attachment_icon_wmf_does_not_trigger_image_warning(self):
  out=io.BytesIO()
  with zipfile.ZipFile(out,'w') as z:
   z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
   body=(
    para('谈判采购文件')
    +para('附图纸：')
    +'<w:p><w:r><w:object><v:shape xmlns:v="urn:schemas-microsoft-com:vml"><v:imagedata xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId1"/></v:shape></w:object></w:r></w:p>'
   )
   z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+body+'</w:body></w:document>')
   z.writestr('word/_rels/document.xml.rels','<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.wmf"/></Relationships>')
   z.writestr('word/media/image1.wmf',b'\xd7\xcd\xc6\x9a' + b'\x00'*32)
  parsed=parse_structured(out.getvalue(),'.docx')
  self.assertNotIn('docx_images_unchecked',parsed['quality_flags'])
  res=propose('谈判采购文件.docx',parsed)
  self.assertEqual(res['role'],'tender_template')
  self.assertFalse(res['needs_review'],res['reasons'])
