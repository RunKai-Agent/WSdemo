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
