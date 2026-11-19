"""General cover variants, row labels and safe reannotation of legacy uploads."""
import io,unittest
from unittest.mock import patch
from tests.test_auto_docx import docx,para
from tests.test_p3_api import P3ApiTests
from backend.ingestion.auto_label import propose

def parsed(*texts):return {'blocks':[{'text':t,'page':1,'method':'pdf_text'} for t in texts],'cells':[],'quality_flags':[]}
class CoverTests(unittest.TestCase):
 def test_bid_volume_and_corroborated_cover_company(self):
  p=parsed('某市路网修复工程','投标文件 商务技术卷','项目编号 XM-26 标段 L01','编制单位 云成市政工程有限公司')
  r=propose('07_投标文件_云成市政工程有限公司.pdf',p)
  self.assertEqual((r['role'],r['bidder_id'],r['lot_id']),('bid','云成市政工程有限公司','L01'));self.assertFalse(r['needs_review'])
 def test_compiler_is_not_automatically_bidder_without_corroboration(self):
  r=propose('投标文件.pdf',parsed('投标文件 技术部分','编制单位 咨询工程有限公司','标段 L01'))
  self.assertEqual(r['role'],'bid');self.assertEqual(r['bidder_id'],'');self.assertTrue(r['needs_review'])
 def test_explicit_bidder_wins_over_compiler_and_filename(self):
  r=propose('投标文件_乙方建设有限公司.pdf',parsed('投标文件 商务卷','编制单位 乙方建设有限公司','投标人名称：甲方建设有限公司','标段：L01'))
  self.assertEqual(r['bidder_id'],'甲方建设有限公司')
 def test_two_explicit_bidder_fields_remain_conflicting(self):
  r=propose('投标文件_甲方建设有限公司.pdf',parsed('投标文件 商务技术卷','投标人名称：甲方建设有限公司','投标人名称：乙方建设有限公司','标段 L01'))
  self.assertEqual(r['bidder_id'],'');self.assertTrue(r['needs_review'])
 def test_adjacent_quote_issuer_and_lot_are_content_fields(self):
  pairs=[(1,1,'清单编码'),(1,2,'规格'),(1,3,'单位'),(1,4,'单价'),(2,6,'投标人'),(2,7,'云成市政工程有限公司'),(5,6,'标段'),(5,7,'L01')]
  cells=[{'sheet':'清单','row':r,'column':c,'raw':t} for r,c,t in pairs]
  r=propose('随机命名.xlsx',{'blocks':[],'cells':cells,'quality_flags':[]})
  self.assertEqual((r['role'],r['bidder_id'],r['lot_id'],r['quote_basis']),('quote','云成市政工程有限公司','L01','unit_price'));self.assertFalse(r['needs_review'])
 def test_unpriced_tender_boq_is_not_a_bidder_quote(self):
  p={'blocks':[],'cells':[{'sheet':'清单','row':r,'column':c,'raw':t} for r,c,t in [(1,1,'招标工程量清单'),(2,1,'清单编码'),(2,2,'规格'),(2,3,'单位'),(2,4,'单价'),(3,1,'001'),(3,2,'DN600'),(3,3,'m'),(3,4,'')]],'quality_flags':[]}
  r=propose('清单.xlsx',p);self.assertEqual(r['role'],'supplement');self.assertFalse(r['needs_review'])
 def test_answer_and_archive_titles(self):
  for title,role in [('现场踏勘及统一答疑','tender_template'),('供应询价与材料组织记录','supplement'),('投标归档与履约前核验往来','supplement')]:
   with self.subTest(title=title):self.assertEqual(propose('普通名称.pdf',parsed(title))['role'],role)
 def test_ocr_and_multi_lot_are_not_silently_confirmed(self):
  p=parsed('投标文件 商务技术卷','投标人名称：云成市政工程有限公司','标段 L01','标段 L02');p['blocks'][1]['method']='ocr'
  r=propose('投标.pdf',p);self.assertEqual(r['lot_id'],'');self.assertTrue(r['needs_review'])

 def test_bid_annex_requires_a_bidder_field_and_reads_split_lot(self):
  for title in ('临时工程测算附表','投标技术与资格附件','报价口径及投标函'):
   with self.subTest(title=title):
    result=propose('随意命名.pdf',parsed(title,'投标人名称：云成市政工程有限公司；标段编号：','D07。'))
    self.assertEqual((result['role'],result['bidder_id'],result['lot_id']),('bid','云成市政工程有限公司','D07'))
    self.assertEqual(propose('附件.pdf',parsed(title,'编制单位 云成市政工程有限公司'))['role'],'unconfirmed')
    conflict=propose('附件.pdf',parsed(title,'投标人名称：云成市政工程有限公司','投标人名称：顺江建设有限公司'))
    self.assertEqual(conflict['role'],'unconfirmed')

 def test_common_form_requires_tender_provenance(self):
  result=propose('未命名.pdf',parsed('踏勘公共表式','招标方提供的示例仅用于演示计算。'))
  self.assertEqual(result['role'],'tender_template')
  self.assertEqual(propose('公共表式.pdf',parsed('踏勘公共表式','本公司提供的示例。'))['role'],'unconfirmed')

 def test_bid_support_attachments_require_an_explicit_bidder(self):
  for title in ('采购询价与引用范围','人员及签审登记','投标人员与签审记录表'):
   with self.subTest(title=title):
    bidder='投标人名称：云成市政工程有限公司；标段编号：D07'
    result=propose('资料.pdf',parsed(title,bidder))
    self.assertEqual((result['role'],result['bidder_id'],result['lot_id']),('bid','云成市政工程有限公司','D07'))
    self.assertFalse(result['needs_review'])
    for fields in (('编制单位 云成市政工程有限公司',),('供应商名称：云成市政工程有限公司',),(bidder,'投标人名称：顺江建设有限公司')):
     result=propose('资料_云成市政工程有限公司.pdf',parsed(title,*fields))
     self.assertEqual(result['role'],'unconfirmed')
     self.assertTrue(result['needs_review'])

class LegacyAnnotationTests(P3ApiTests):
 def test_existing_unlabelled_cover_can_be_annotated_without_reupload(self):
  raw=docx(para('投标文件 商务技术卷')+para('编制单位 云成市政工程有限公司')+para('标段 L01'))
  old={'role':'unconfirmed','bidder_id':'','lot_id':'','quote_basis':'','needs_review':True,'reasons':['材料类型未识别或存在冲突'],'basis':'解析字段'}
  with patch('backend.ingestion.auto_label.propose',return_value=old):
   r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('投标文件_云成市政工程有限公司.docx',raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(r.status_code,200,r.text)
  before=self.client.get(f'/api/cases/{self.cid}').json()['files'][0]
  self.assertEqual(before['role'],'unconfirmed');r=self.client.post(f'/api/cases/{self.cid}/auto-annotate');self.assertEqual(r.status_code,200,r.text)
  after=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual((after['role'],after['bidder_id'],after['lot_id']),('bid','云成市政工程有限公司','L01'));self.assertEqual(after['sha'],before['sha']);self.assertFalse(after['auto_annotation']['needs_review'])
 def test_clear_supplement_is_applied_without_fake_bidder(self):
  raw=docx(para('供应询价与材料组织记录')+para('资料归档说明'))
  self.client.post(f'/api/cases/{self.cid}/files',files={'files':('归档.docx',raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
  f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(f['role'],'supplement');self.assertFalse(f.get('bidder_id'));self.assertFalse(f['auto_annotation']['needs_review'])

 def test_recognition_notes_do_not_require_review_for_new_or_saved_labels(self):
  import json
  from backend.db import db
  for title,text,role,note in (
   ('投标技术与资格附件','投标人名称：云成市政工程有限公司；标段编号：D07','bid','附件标题与投标人字段一致'),
   ('踏勘公共表式','招标方提供的示例仅用于演示计算。','tender_template','原文记载为招标方提供的公共表式或示例'),
  ):
   name=title+'.docx'
   upload=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(name,docx(para(title)+para(text)),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
   self.assertEqual(upload.status_code,200,upload.text)
   def row():
    return next(f for f in self.client.get(f'/api/cases/{self.cid}').json()['files'] if f['name']==name)
   current=row()
   self.assertEqual(current['role'],role)
   self.assertEqual(current['auto_annotation']['recognition_notes'],[note])
   self.assertFalse(current['auto_annotation']['needs_review'])
   with db() as c:
    annotation=current['auto_annotation']
    annotation.pop('recognition_notes')
    annotation['reasons']=[note]
    c.execute('UPDATE auto_annotations SET result_json=? WHERE file_id=?',(json.dumps(annotation),current['id']))
   self.assertFalse(row()['auto_annotation']['needs_review'])
   self.assertEqual(row()['auto_annotation']['reasons'],[])
   with db() as c:
    annotation['reasons'].append('OCR 自动识别结果需对照原件核验')
    c.execute('UPDATE auto_annotations SET result_json=? WHERE file_id=?',(json.dumps(annotation),current['id']))
   self.assertTrue(row()['auto_annotation']['needs_review'])
   self.assertEqual(row()['auto_annotation']['reasons'],['OCR 自动识别结果需对照原件核验'])
