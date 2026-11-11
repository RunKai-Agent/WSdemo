import io, unittest
from pypdf import PdfWriter
from openpyxl import Workbook
from backend.ingestion.file_metadata import extract_file_metadata

class MetadataProbeTests(unittest.TestCase):
 def test_pdf_declared_metadata_and_missing_ip(self):
  output=io.BytesIO();pdf=PdfWriter();pdf.add_blank_page(width=100,height=100);pdf.add_metadata({'/Author':'Synthetic Author','/Creator':'Synthetic Tool'});pdf.write(output)
  result=extract_file_metadata(output.getvalue(),'.pdf');self.assertEqual(result['fields']['author']['value'],'Synthetic Author');self.assertNotIn('ip',result['fields']);self.assertTrue(any('未接入' in x for x in result['warnings']))
 def test_xlsx_declared_creator_and_modification(self):
  wb=Workbook();wb.properties.creator='Synthetic Author';wb.properties.lastModifiedBy='Synthetic Editor';output=io.BytesIO();wb.save(output);wb.close()
  result=extract_file_metadata(output.getvalue(),'.xlsx');self.assertEqual(result['fields']['author']['value'],'Synthetic Author');self.assertEqual(result['fields']['last_modified_by']['value'],'Synthetic Editor')
 def test_unsupported_or_damaged(self):
  self.assertEqual(extract_file_metadata(b'anything','.png')['status'],'not_supported')
  with self.assertRaises(ValueError):extract_file_metadata(b'damaged','.pdf')

class ContactRulesTests(unittest.TestCase):
 def test_contact_is_labelled_and_same_name_is_not_same_person(self):
  from backend.tools.entities import extract_links
  docs=[{'bidder_id':'A','blocks':[{'text':'联系人：张三','source':'one'}]},{'bidder_id':'B','blocks':[{'text':'联系人：张三','source':'two'}]}]
  r=extract_links(docs);self.assertEqual(r.findings_candidates[0]['kind'],'联系人');self.assertIn('待核验',r.findings_candidates[0]['interpretation']);self.assertEqual(r.findings_candidates[0]['sources'],['one','two'])
 def test_unlabelled_name_does_not_count(self):
  from backend.tools.entities import extract_links
  docs=[{'bidder_id':'A','blocks':[{'text':'张三','source':'one'}]},{'bidder_id':'B','blocks':[{'text':'张三','source':'two'}]}]
  self.assertFalse(extract_links(docs).findings_candidates)

class CompanyReferenceTests(unittest.TestCase):
 def test_only_confirmed_other_names_and_context(self):
  from backend.tools.company_references import inspect_company_mentions
  docs=[{'bidder_id':'A','blocks':[{'text':'本报价由北京乙方建设有限公司编制','source':'x'},{'text':'过往业绩：北京乙方建设有限公司项目','source':'y'}]}]
  result=inspect_company_mentions(docs,{'A':['北京甲方建设有限公司'],'B':['北京乙方建设有限公司']});self.assertEqual(len(result.findings_candidates),1);self.assertEqual(result.findings_candidates[0]['source'],'x');self.assertEqual(result.exclusions[0]['source'],'y')
  self.assertFalse(inspect_company_mentions(docs,{'A':['北京甲方建设有限公司']}).findings_candidates)
 def test_empty_names_are_not_evidence(self):
  from backend.tools.company_references import inspect_company_mentions
  self.assertEqual(inspect_company_mentions([{'bidder_id':'A','blocks':[]}],{}).status,'needs_input')

class AddressSeparationTests(unittest.TestCase):
 def test_office_address_is_not_a_file_creation_location(self):
  from backend.tools.entities import extract_links
  docs=[{'bidder_id':'A','blocks':[{'text':'办公地址：北京市朝阳区合成路一号','source':'a'}]},{'bidder_id':'B','blocks':[{'text':'办公地址：北京市朝阳区合成路一号','source':'b'}]}]
  result=extract_links(docs);self.assertEqual(result.findings_candidates[0]['kind'],'办公地址');self.assertIn('不等于文件制作地点',result.findings_candidates[0]['interpretation']);self.assertTrue(any('IP' in w for w in result.warnings))

class SameNameCompanyTests(unittest.TestCase):
 def test_shared_name_not_assumed_to_be_other_company(self):
  from backend.tools.company_references import inspect_company_mentions
  doc=[{'bidder_id':'A','blocks':[{'text':'由北京同名建设有限公司编制','source':'a'}]}];names={'A':['北京同名建设有限公司'],'B':['北京同名建设有限公司']}
  result=inspect_company_mentions(doc,names);self.assertEqual(result.findings_candidates,[]);self.assertIn('多个主体',result.exclusions[0]['interpretation'])

class OcrContactsTests(unittest.TestCase):
 def test_ocr_name_is_not_conclusive_and_phone_is_masked(self):
  from backend.tools.entities import extract_links
  blocks=lambda source:[{'text':'联系人：张三\n联系电话：13812345678','source':source,'location':{'quality_flags':['verify_ocr']}}]
  result=extract_links([{'bidder_id':'A','blocks':blocks('a')},{'bidder_id':'B','blocks':blocks('b')}]);self.assertTrue(all('OCR识别待人工核验' in x['interpretation'] for x in result.findings_candidates));phone=next(x for x in result.findings_candidates if x['kind']=='联系电话');self.assertNotEqual(phone['value'],'13812345678')
 def test_holdout_context(self):
  import json
  from pathlib import Path
  from backend.tools.company_references import inspect_company_mentions
  data=json.loads(Path('fixtures/holdout/s7/ground_truth.json').read_text());docs=[{'bidder_id':'A','blocks':[{'text':data['text'],'source':'s'}]}];result=inspect_company_mentions(docs,{'A':[data['bidder_a']],'B':[data['bidder_b']]});self.assertFalse(result.findings_candidates);self.assertTrue(result.exclusions)
