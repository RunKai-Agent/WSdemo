"""Accepted long parses must reach screening and source-bound Agent tools."""
import json
import unittest
from unittest.mock import patch
import test_p3_api as base
from backend.db import db
from backend.tools import service
from backend.tools.text_compare import compare_documents
from backend.tools.file_metadata import compare_file_metadata

class FullParseTests(unittest.TestCase):
 setUp=base.P3ApiTests.setUp
 tearDown=base.P3ApiTests.tearDown
 add=base.P3ApiTests.add
 def test_tail_sources_survive_rectangle_and_cell_counts(self):
  fid=self.add('长材料.txt','原始全文','bid','甲')
  blocks=[{'text':f'正常段落{i}','line':i+1,'method':'text'} for i in range(1101)]
  cells=[{'sheet':'表1','row':i+1,'column':1,'address':f'A{i+1}','raw':str(i)} for i in range(10001)]
  with db() as c:c.execute('UPDATE document_parses SET blocks_json=?,cells_json=? WHERE file_id=?',(json.dumps(blocks),json.dumps(cells),fid))
  _,docs=service.load_case(self.cid)
  self.assertEqual(len(docs[0]['blocks']),1101);self.assertEqual(docs[0]['blocks'][-1]['text'],'正常段落1100')
  self.assertEqual(len(docs[0]['cells']),10001);self.assertFalse(docs[0]['parse_limit_exceeded'])
 def test_source_failure_identifies_template_not_both_bids(self):
  blocks=[{'text':'正常施工正文','source':'a'}]
  r=compare_documents(blocks,blocks,[{'text':'  ','source':'t'}])
  self.assertEqual(r.coverage['missing_text_sides'],['templates']);self.assertIn('招标模板',r.warnings[0])
 def test_generic_metadata_is_excluded_but_specific_author_survives(self):
  def metadata(case,fid):
   return {'file_id':fid,'sha256':fid,'parser_version':'test','bidder_id':fid,'fields':{k:{'value':v} for k,v in [('author','anonymous'),('creator','anonymous'),('producer','ReportLab PDF Library – (opensource)'),('last_modified_by','某具体编制人员')]}}
  with patch('backend.tools.file_metadata.read_metadata',side_effect=metadata):
   r=compare_file_metadata('c',[{'id':x,'name':x,'kind':'.pdf'} for x in ('a','b')])
  self.assertEqual([x['field'] for x in r.findings_candidates],['last_modified_by'])
  self.assertEqual(len(r.exclusions),3);self.assertTrue(all('不构成' in x['reason'] for x in r.exclusions))
 def test_missing_entity_text_is_needs_input_not_success(self):
  from backend.tools.entities import extract_links
  self.assertEqual(extract_links([{'bidder_id':'甲','blocks':[]}]).status,'needs_input')
 def test_split_pdf_person_field_keeps_both_sources(self):
  from backend.tools.s8_identity import extract_people
  blocks=[{'text':'项目经理：','source':'label','location':{'page':2,'bbox':[.1,.2,.2,.22],'method':'pdf_text'}},{'text':'张三，负责本项目施工。','source':'name','location':{'page':2,'bbox':[.22,.2,.6,.22],'method':'pdf_text'}}]
  doc={'case_id':'c','bidder_id':'甲','lot_id':'L01','blocks':blocks}
  people=extract_people([doc]);self.assertEqual(len(people),1)
  self.assertEqual(people[0]['source_id'],'name');self.assertEqual(people[0]['additional_sources'],['label'])
  self.assertEqual(people[0]['name'],'张三');self.assertEqual(people[0]['verification_status'],'unverified')
  blocks[1]['location']['page']=3;self.assertEqual(extract_people([doc]),[])
 def test_split_contact_offsets_refer_to_original_value(self):
  from backend.tools.entities import extract_links
  def doc(bidder):return {'bidder_id':bidder,'blocks':[{'text':'联系电话：','source':bidder+'label','location':{'page':1,'bbox':[.1,.2,.2,.22],'method':'pdf_text'}},{'text':'13812345678','source':bidder+'value','location':{'page':1,'bbox':[.22,.2,.5,.22],'method':'pdf_text'}}]}
  result=extract_links([doc('甲'),doc('乙')]);self.assertEqual(len(result.findings_candidates),1)
  self.assertEqual(result.metrics['entities'][0]['span'],[0,11]);self.assertEqual(len(result.findings_candidates[0]['sources']),4)
 def test_source_membership_cache_does_not_hide_changed_parse(self):
  from backend.agent.graph import verify_id
  fid=self.add('证据.txt','必须核对的原始正文','bid','甲')
  _,docs=service.load_case(self.cid);eid=docs[0]['blocks'][0]['source'];cache={}
  self.assertTrue(verify_id(self.cid,eid,cache))
  with db() as c:c.execute('UPDATE document_parses SET blocks_json=? WHERE file_id=?',('[]',fid))
  self.assertFalse(verify_id(self.cid,eid,cache))
 def test_metadata_alone_never_becomes_an_agent_investigation(self):
  from backend.tools.assessment_contract import observations
  from backend.agent.hypotheses import build
  snapshot={'case_id':'c','material_revision':1,'input_rules_key':'new','results':[{'tool':'compare_file_metadata','status':'ok','findings_candidates':[{'field':'author','value':'某具体作者','support_only':True,'evidence_ids':['a','b']}]}]}
  self.assertEqual(observations(snapshot)[0]['status'],'supporting_information')
  self.assertFalse(any(x.get('tool')=='compare_file_metadata' for x in build(snapshot)))
 def test_verification_session_reads_current_parse_and_closes(self):
  from backend.agent.graph import verify_id
  from backend.tools.source_verification import session,_current
  fid=self.add('批量证据.txt','批次内原始正文','bid','甲');_,docs=service.load_case(self.cid);eid=docs[0]['blocks'][0]['source'];cache={}
  with session():
   self.assertTrue(verify_id(self.cid,eid,cache))
   with db() as c:c.execute('UPDATE document_parses SET blocks_json=? WHERE file_id=?',('[]',fid))
   self.assertFalse(verify_id(self.cid,eid,cache))
  self.assertIsNone(_current.get())
 def test_large_payload_closure_keeps_lease_and_cancellation_checks(self):
  from backend.s9.payloads import closure
  from backend.s9.control import controlled
  calls=[];result={'results':[{'large':list(range(3000))}]}
  with db() as c:
   with controlled(lambda:calls.append(True)):closure(c,result)
  self.assertGreater(len(calls),5);self.assertEqual(result['text_objects'],{})
  def cancel():raise InterruptedError('cancelled')
  with db() as c:
   with self.assertRaises(InterruptedError):
    with controlled(cancel):closure(c,{'results':[{'large':list(range(3000))}]})
