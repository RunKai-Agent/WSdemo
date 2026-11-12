import unittest
from tests.test_p3_api import P3ApiTests
from backend.ingestion.structured import _merge_adjacent_pdf_fragments
from backend.tools.service import confirmed_company_identifiers
from backend.db import db

# Synthetic code with a computed check digit, not a real company's identity.
def code(prefix):
 alphabet='0123456789ABCDEFGHJKLMNPQRTUWXY';weights=(1,3,9,27,19,26,16,17,20,29,25,13,8,24,10,30,28)
 return prefix+alphabet[(31-sum(alphabet.index(c)*w for c,w in zip(prefix,weights))%31)%31]

class IdentityRemediationTests(P3ApiTests):
 def upload_bid(self,extra):
  text='合成工程投标文件\n投标人名称：合成工程建设有限公司\n'+extra+'\n标段编号：L01'
  r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('bid.txt',text.encode(),'text/plain')});self.assertEqual(r.status_code,200,r.text);self.assertNotIn('error',r.json()[0])
  return self.client.get(f'/api/cases/{self.cid}').json()['files'][-1]
 def test_auto_code_is_sourced_and_idempotent(self):
  value=code('91310000MA1234567');f=self.upload_bid('统一社会信用代码：'+value)
  self.assertEqual(f['auto_annotation']['credit_code'],value)
  self.assertEqual(confirmed_company_identifiers(self.cid)['合成工程建设有限公司'][0]['origin'],'automatic')
  self.client.post(f'/api/cases/{self.cid}/auto-annotate')
  with db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM auto_bidder_identifiers').fetchone()[0],1)
 def test_invalid_and_conflicting_codes_are_not_automatically_bound(self):
  value=code('91310000MA1234567');other=code('91310000MA1234568')
  for text in ('统一社会信用代码：'+value[:-1]+'I','统一社会信用代码：'+value+'\n统一社会信用代码：'+other):
   f=self.upload_bid(text);self.assertEqual(f['auto_annotation']['credit_status'],'review');self.assertEqual(confirmed_company_identifiers(self.cid),{})
 def test_company_code_in_word_table_is_bound_with_label_source(self):
  from tests.test_auto_docx import docx,para
  def cell(v):return '<w:tc>'+para(v)+'</w:tc>'
  value=code('91310000MA1234567')
  table='<w:tbl><w:tr>'+cell('投标人名称')+cell('合成工程建设有限公司')+'</w:tr><w:tr>'+cell('统一社会信用代码')+cell(value)+'</w:tr></w:tbl>'
  r=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('bid.docx',docx(para('合成工程投标文件')+table),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(r.status_code,200,r.text)
  f=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.assertEqual(f['auto_annotation']['credit_code'],value)
  with db() as c:self.assertTrue(c.execute('SELECT label_evidence_id FROM auto_bidder_identifiers').fetchone()[0])
 def test_other_company_reference_does_not_bind_code(self):
  f=self.upload_bid('营业执照持有人：其他建设有限公司\n统一社会信用代码：'+code('91310000MA1234567'))
  self.assertEqual(f['auto_annotation']['credit_status'],'review');self.assertEqual(confirmed_company_identifiers(self.cid),{})
 def test_candidates_exclude_irrelevant_paragraphs(self):
  f=self.upload_bid('统一社会信用代码：'+code('91310000MA1234567')+'\n项目经理：张三\n【虚构模拟材料 | 仅供软件测试】')
  result=self.client.get(f"/api/cases/{self.cid}/files/{f['id']}/name-sources").json()['sources'];texts=[x['text'] for x in result]
  self.assertTrue(any('投标人名称' in x for x in texts));self.assertTrue(any('统一社会信用代码' in x for x in texts));self.assertFalse(any('模拟材料' in x or '项目经理' in x for x in texts))

class FragmentTests(unittest.TestCase):
 def test_adjacent_fragments_merge_without_joining_separate_rows(self):
  def b(text,box):return {'text':text,'bbox':box,'page':1,'method':'pdf_text','quality_flags':[]}
  blocks=[b('投标人',[.1,.1,.13,.12]),b('名称',[.131,.1,.15,.12]),b('另行',[.1,.2,.12,.22])]
  out=_merge_adjacent_pdf_fragments(blocks);self.assertEqual([x['text'] for x in out],['投标人名称','另行']);self.assertEqual(out[0]['bbox'],[.1,.1,.15,.12])
