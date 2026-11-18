import unittest
from unittest.mock import patch
from test_p3_api import P3ApiTests
from backend.material_analysis import store,index,adjudication,batch,verification
from backend.db import db
class BatchTests(unittest.TestCase):
 setUp=P3ApiTests.setUp
 tearDown=P3ApiTests.tearDown
 add=P3ApiTests.add
 def seed(self):
  self.add('模板.txt','项目名称：本次道路工程。\n共同的安全文明施工和防尘措施。','tender_template')
  self.add('甲.txt','运输费计算记录：17×23=398。另行确认计价单位。','bid','甲')
  self.add('乙.txt','运输费计算记录：17×23=398。另行确认计价单位。','bid','乙')
  store.install();revision,docs=__import__('backend.tools.service',fromlist=['load_case']).load_case(self.cid)
  with batch.session(self.cid,revision,False):index.build(self.cid)
  items=index.items(self.cid,revision,'text');templates=[x['id'] for x in items if x['role']=='tender_template'];refs=[x['id'] for x in items if x['role']=='bid']
  return revision,refs,templates
 def test_prepared_judgment_is_identical_and_reads_templates_once(self):
  rev,refs,templates=self.seed();baseline=adjudication.evaluate(self.cid,refs,'semantic',{},templates)
  original=store.read_source
  with patch.object(store,'read_source',wraps=original) as read:
   with batch.session(self.cid,rev):
    for _ in range(4):self.assertEqual(adjudication.evaluate(self.cid,refs,'semantic',{},templates),baseline)
  self.assertEqual(sum(call.args[1] in templates for call in read.call_args_list),len(templates))
  self.assertEqual(baseline['decision'],'risk')
 def test_verification_is_request_scoped_and_detects_changed_original(self):
  rev,refs,templates=self.seed();ref=refs[0]
  with patch.object(store,'read_source',wraps=store.read_source) as read:
   with verification.session():
    self.assertTrue(store.verify(self.cid,ref));self.assertTrue(store.verify(self.cid,ref))
   self.assertEqual(read.call_count,1)
  source=store.read_source(self.cid,ref);path=self.root/'data'/source['file_id']
  with self.assertRaises(ValueError):
   with verification.session():
    self.assertTrue(store.verify(self.cid,ref));path.write_bytes(b'changed')
  self.assertFalse(store.verify(self.cid,ref))
 def test_failed_batch_rolls_back_uncommitted_publications(self):
  rev,refs,templates=self.seed()
  with self.assertRaises(InterruptedError):
   with batch.session(self.cid,rev):
    store.publish(self.cid,rev,'key','special',{'title':'真实计算错误'},refs)
    raise InterruptedError('cancelled')
  with db() as c:self.assertEqual(c.execute('SELECT count(*) FROM material_publications').fetchone()[0],0)
  self.assertIsNone(batch.current(self.cid))
 def test_compact_semantic_catalog_retains_every_selected_pair(self):
  import os,itertools,numpy as np
  from pathlib import Path
  from backend.material_analysis import checks,semantic
  rev,refs,templates=self.seed()
  # Independent real local inference; assert the catalog contains every pair
  # selected by the existing nearest-neighbour/threshold contract.
  items=index.items(self.cid,rev,'text');ts=[x for x in items if x['role']=='tender_template'];bids=[x for x in items if x['role'] in ('bid','quote','supplement') and x['bidder_id'] and len(x['payload']['text'])>=20]
  with patch.dict(os.environ,{'BIAOZHENG_ANALYSIS_MODEL_DIR':str(Path.cwd()/'data/analysis-models')}):
   vectors=semantic.embeddings([x['payload']['text'] for x in ts+bids]);bv=vectors[len(ts):];expected=set()
   for i,a in enumerate(bids):
    scores=bv@bv[i];eligible=[j for j,b in enumerate(bids) if j>i and checks.comparable(a,b)]
    for j in sorted(eligible,key=lambda n:-scores[n])[:12]:
     if scores[j]>=.64:expected.add((a['id'],bids[j]['id'],round(float(scores[j]),4)))
   # This seed is a genuine risk, which must remain a separately verified row.
   with batch.session(self.cid,rev):checks.text_checks({'case_id':self.cid,'revision':rev,'input_key':'quality'},lambda:None)
  rows=store.current(self.cid,'quality');actual=set()
  for row in rows:
   p=row['payload'];catalog=p.get('comparison_catalog')
   if catalog:
    for a,b,score in catalog['pairs']:actual.add((catalog['sources'][a],catalog['sources'][b],score))
   elif row['kind']=='semantic':
    a,b=row['evidence_ids'][:2];actual.add((a,b,p['semantic_score']))
  self.assertEqual(actual,expected)
  self.assertTrue(any(r['payload']['judgment']['decision']=='risk' for r in rows))
 def test_source_is_readable_before_its_batch_commits(self):
  rev,refs,templates=self.seed()
  with db() as c:file=dict(c.execute('SELECT id,sha FROM files WHERE case_id=? LIMIT 1',(self.cid,)).fetchone())
  with batch.session(self.cid,rev):
   ref=store.source(self.cid,rev,file,'text',{'text':'批次内新来源','parent':'p','offset':0})
   self.assertEqual(store.read_source(self.cid,ref)['payload']['text'],'批次内新来源')
 def test_migration_keeps_old_risk_but_does_not_republish_ordinary_history(self):
  rev,refs,templates=self.seed()
  risk=store.publish(self.cid,rev,'old','semantic',{'title':'共同计算异常'},refs)
  ordinary=store.publish(self.cid,rev,'old','semantic',{'title':'单一材料观察'},refs[:1])
  self.assertEqual(len(store.current(self.cid)),2)
  rows=store.current(self.cid,migration_key='new')
  self.assertIn(risk,[r['id'] for r in rows]);self.assertNotIn(ordinary,[r['id'] for r in rows])
  with db() as c:self.assertEqual(c.execute('SELECT count(*) FROM material_publications').fetchone()[0],2)
 def test_current_key_filter_does_not_decode_old_large_payloads(self):
  rev,refs,templates=self.seed()
  store.publish(self.cid,rev,'old','semantic',{'title':'旧记录'},refs[:1])
  current=store.publish(self.cid,rev,'new','semantic',{'title':'当前记录'},refs)
  # An unreadable historic payload cannot break the current-key projection.
  with db() as c:c.execute("UPDATE material_publications SET payload_json='not-json' WHERE input_key='old'")
  self.assertEqual([r['id'] for r in store.current(self.cid,'new')],[current])
 def test_legacy_findings_reuse_one_fresh_assessment_per_request(self):
  from backend.tools import service,business_assessment
  rev,refs,templates=self.seed();screen=service.screen_case(self.cid)
  parents=[store.read_source(self.cid,ref)['payload']['parent'] for ref in refs]
  item={'detail':{},'evidence_ids':parents,'kind':'inspect_company_mentions'}
  with patch.object(business_assessment,'assess',wraps=business_assessment.assess) as assess:
   with batch.session(self.cid,rev):
    first=adjudication.legacy_decision(self.cid,item,screen)
    second=adjudication.legacy_decision(self.cid,item,screen)
   self.assertEqual(assess.call_count,1);self.assertEqual(first,second)
