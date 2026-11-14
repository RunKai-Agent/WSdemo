import unittest
from backend.tools.s8_identity import identity_relation,screen_people

def person(bidder,**kw):
 return {'case_id':'C','lot_id':'L','bidder_id':bidder,'source_id':'source-'+bidder,'role':'project_manager','original_role':'项目经理','name':'张三','identifier_type':'certificate','issuer':'机构','identifier_value':'A-1234','verification_status':'confirmed',**kw}

class IdentityTests(unittest.TestCase):
 def test_verified_match_and_scope(self):
  a,b=person('A'),person('B');self.assertEqual(identity_relation(a,b),'identifier_match');self.assertEqual(len(screen_people([a,b],'management').findings_candidates),1)
  b['lot_id']='other';self.assertFalse(screen_people([a,b],'management').findings_candidates)
 def test_conflict_and_unverified(self):
  a,b=person('A'),person('B',identifier_value='A-1235');self.assertEqual(identity_relation(a,b),'identifier_conflict');b['verification_status']='ocr';self.assertEqual(identity_relation(a,b),'name_match_needs_review')
 def test_unrelated_contact_is_not_handler(self):
  self.assertEqual(screen_people([person('A',role='contact'),person('B',role='contact')],'handler').status,'needs_input')
 def test_handler_requires_authorization(self):
  a,b=person('A',role='authorization_agent'),person('B',role='authorization_agent');self.assertEqual(screen_people([a,b],'handler').status,'needs_input');a.update(principal='A',subject_type='person',authorization_scope='投标');b.update(principal='B',subject_type='person',authorization_scope='投标');self.assertEqual(len(screen_people([a,b],'handler').findings_candidates),1)

 def test_invalid_chinese_identity_checksum_is_not_verified_match(self):
  a,b=person('A',identifier_type='身份证',identifier_value='11010119900101123X'),person('B',identifier_type='身份证',identifier_value='11010119900101123X')
  self.assertEqual(identity_relation(a,b),'name_match_needs_review')
 def test_explicit_xlsx_cells_require_lot_and_preserve_both_sources(self):
  from backend.tools.s8_identity import extract_people
  def doc(bidder,lot):
   return {'case_id':'C','lot_id':lot,'bidder_id':bidder,'blocks':[],'cells':[{'sheet':'成员','row':1,'column':1,'raw':'项目经理','source':bidder+'role'},{'sheet':'成员','row':1,'column':2,'raw':'张三','source':bidder+'name'}]}
  rows=extract_people([doc('A','L'),doc('B','L')]);result=screen_people(rows,'management')
  self.assertEqual(result.findings_candidates[0]['relation'],'name_match_needs_review')
  self.assertEqual(set(result.findings_candidates[0]['sources']),{'Arole','Aname','Brole','Bname'})
  self.assertEqual(screen_people(extract_people([doc('A',''),doc('B','')]),'management').status,'needs_input')

 def test_ocr_name_candidates_remain_partial(self):
  a,b=person('A',verification_status='unverified',source_quality='ocr_unverified'),person('B',verification_status='unverified')
  result=screen_people([a,b],'management');self.assertEqual(result.status,'partial');self.assertEqual(result.findings_candidates[0]['relation'],'name_match_needs_review')
 def test_three_management_roles_separately(self):
  records=[]
  for role,name,number in [('project_manager','合成甲','CERT-1'),('technical_lead','合成乙','CERT-2'),('safety_officer','合成丙','CERT-3')]:
   records.extend([person('A',role=role,name=name,identifier_value=number,source_id='A-'+role),person('B',role=role,name=name,identifier_value=number,source_id='B-'+role)])
  result=screen_people(records,'management');self.assertEqual(len(result.findings_candidates),3);self.assertTrue(all(x['relation']=='identifier_match' for x in result.findings_candidates))
 def test_limits_report_partial_not_full_coverage(self):
  records=[person(str(i),name='合成人员',source_id='e'+str(i)) for i in range(201)]
  result=screen_people(records,'management');self.assertEqual(result.status,'partial');self.assertLessEqual(len(result.findings_candidates)+len(result.exclusions),200);self.assertTrue(any('上限' in w for w in result.warnings))
 def test_unsupported_issuer_is_not_confirmed_identity(self):
  a=person('A',identifier_fields_verified=False);b=person('B')
  self.assertEqual(identity_relation(a,b),'name_match_needs_review')
 def test_org_extraction_is_candidate_until_authorization_complete(self):
  from backend.tools.s8_identity import extract_people
  docs=[{'case_id':'C','lot_id':'L','bidder_id':bidder,'blocks':[{'text':'受托单位：合成代理有限公司','source':bidder,'location':{}}],'cells':[]} for bidder in ('A','B')]
  records=extract_people(docs);self.assertEqual(len(records),2);self.assertTrue(all(r['subject_type']=='organization' for r in records));self.assertEqual(screen_people(records,'handler').status,'needs_input')
 def test_org_xlsx_extraction_cites_header_and_value(self):
  from backend.tools.s8_identity import extract_people
  docs=[{'case_id':'C','lot_id':'L','bidder_id':'A','blocks':[],'cells':[{'sheet':'S','row':1,'column':1,'raw':'受托单位','source':'h'},{'sheet':'S','row':1,'column':2,'raw':'合成代理有限公司','source':'v'}]}]
  record=extract_people(docs)[0];self.assertEqual(record['subject_type'],'organization');self.assertEqual(record['additional_sources'],['h'])
 def test_verified_national_id_does_not_require_same_issuer(self):
  a=person('A',identifier_type='身份证',identifier_value='110101199001011237',issuer='')
  b=person('B',identifier_type='居民身份证',identifier_value='110101199001011237',issuer='另一签发机关')
  self.assertEqual(identity_relation(a,b),'identifier_match')
  b['verification_status']='unverified';self.assertEqual(identity_relation(a,b),'name_match_needs_review')
 def test_personal_id_does_not_establish_organization_identity(self):
  a=person('A',name='甲公司',subject_type='organization',identifier_type='身份证',identifier_value='110101199001011237',issuer='公安机关')
  b=person('B',name='乙公司',subject_type='organization',identifier_type='身份证',identifier_value='110101199001011237',issuer='公安机关')
  self.assertEqual(identity_relation(a,b),'unknown')
