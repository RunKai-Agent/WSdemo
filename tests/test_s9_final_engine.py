"""Independent sparse oracle, immutable factoring and delayed publication checks."""
import random,time,unittest
from unittest.mock import patch
from backend.tools.text_sparse import build_sparse
from backend.tools.text_fingerprints import fingerprints
from tests.test_s9_exact import oracle
from backend.tools.text_session import session
from tests.test_s9_result_contract import ContractApi
from backend.s9 import jobs
from backend.db import db

class SparseOracle(unittest.TestCase):
 def test_all_intervals_against_independent_oracle(self):
  rng=random.Random(9731)
  cases=[('甲'*60,'甲'*43),('甲乙'*35,'乙甲'*40)]
  for _ in range(40):
   a=''.join(rng.choice('甲乙丙丁') for _ in range(95));b='前'+a[10:60]+'后';cases.append((a,b))
  for a,b in cases:
   indexes=[]
   for text in (a,b):
    index={}
    for h,p in fingerprints(text):index.setdefault(h,[]).append(p)
    indexes.append(index)
   cat=build_sparse(a,b,*indexes,max_seeds=100000)
   self.assertEqual(set(cat.matches()),set(oracle(a,b)))
 def test_dense_fallback_and_collision(self):
  self.assertIsNone(build_sparse('甲'*10000,'甲'*10000,{0:list(range(9990))},{0:list(range(9990))}))
  self.assertFalse(list(build_sparse('甲'*40,'乙'*40,{0:[0]},{0:[0]}).matches()))

 def test_normalization_fast_path_matches_cluster_provenance(self):
  from backend.tools.text_sources import _prepare_text
  for text in ['AbC汉字é','q\u0307abc','ΟΣ','İ','각한글','e\u0301','ﬃÅ','abcd']:
   blocks=[{'text':text[:1],'source':'a','file_id':'f','location':{'method':'text','line':1}},{'text':text[1:],'source':'b','file_id':'f','location':{'method':'text','line':2}}]
   fast=_prepare_text(blocks)
   with patch('backend.tools.text_sources.unicodedata.is_normalized',return_value=False):slow=_prepare_text(blocks)
   self.assertEqual(fast,slow)

class FinalJobTests(unittest.TestCase):
 setUp=ContractApi.setUp
 tearDown=ContractApi.tearDown
 add=ContractApi.add
 def test_long_full_content_retained_in_shared_snapshot(self):
  self.add('t.txt','无关招标模板','tender_template');text='甲'*600
  self.add('a.txt',text,'bid','甲');self.add('b.txt',text,'bid','乙');self.add('c.txt',text,'bid','丙')
  r=jobs.run_sync(self.cid);self.assertEqual(r['payload_version'],'shared-v1');self.assertEqual(len(r['text_content_groups']),1)
  item=r['text_content_groups'][0]
  from backend.s9.payloads import full_text
  self.assertEqual(full_text(item,r['text_objects'],normalized=True),text);self.assertEqual(len(item['sources']),3);self.assertTrue(item['text_truncated'])
  from backend.s9.positions import Directory
  d=Directory(r);page=d.groups(limit=2);self.assertEqual(len(page['items'][0]['documents']),3);self.assertTrue(any(e['duplicate'] for e in d.entries))
  fresh=jobs.run_sync(self.cid);self.assertEqual(r,fresh)
 def test_publication_preparation_allows_heartbeats(self):
  self.add('t.txt','无关招标模板','tender_template');text='施工组织相同的连续原文用于测试完整来源映射以及发布事务与心跳隔离的行为'
  self.add('a.txt',text,'bid','甲');self.add('b.txt',text,'bid','乙')
  from backend.db.reviews import prepare_snapshot
  from backend.s9.control import check
  def delayed(*args,**kwargs):
   time.sleep(.56);check();return prepare_snapshot(*args,**kwargs)
  job=jobs.create(self.cid)
  with patch('backend.db.reviews.prepare_snapshot',side_effect=delayed):jobs.work(job)
  self.assertEqual(jobs.get(self.cid,job)['status'],'completed')

 def test_long_template_explanation_keeps_prior_review(self):
  self.add('t.txt','无关模板','tender_template');text='甲'*600
  self.add('a.txt',text,'bid','甲');self.add('b.txt',text,'bid','乙');jobs.run_sync(self.cid)
  old=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'][0]
  self.assertEqual(self.client.post(f"/api/finding-versions/{old['id']}/reviews",json={'decision':'confirmed','note':'原长文本意见'}).status_code,201)
  self.add('new-template.txt',text,'tender_template');jobs.run_sync(self.cid)
  items=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];new=next(f for f in items if f['finding_id']==old['finding_id']);self.assertEqual(new['status'],'explained')
  history=self.client.get(f"/api/findings/{old['finding_id']}/versions").json()['versions'];self.assertTrue(any(any(r['note']=='原长文本意见' for r in v['reviews']) for v in history))

 def test_snapshot_compression_is_lossless_and_checked(self):
  from backend.s9.payloads import dumps_snapshot,loads_snapshot
  import json
  value={'contract_version':'s9-result-v4','snapshot_key':'sealed','text':'正文'*600000}
  packed=dumps_snapshot(value);self.assertEqual(loads_snapshot(packed),value);self.assertLess(len(packed),len(value['text']))
  bad=json.loads(packed);bad['payload_sha256']='wrong'
  with self.assertRaises(ValueError):loads_snapshot(json.dumps(bad))
 def test_agent_pair_contract_and_cached_source_validation(self):
  from backend.agent import store
  from backend.agent.tools import execute,Action
  self.add('t.txt','无关模板','tender_template');text='相同的施工材料原文必须完整保留并能够定位每一个来源位置用于测试直接工具行为'
  a=self.add('a.txt',text,'bid','甲');b=self.add('b.txt',text,'bid','乙');run=store.create(self.cid);action=Action(tool='compare_documents',file_a=a,file_b=b)
  result=execute(run,action);self.assertEqual(len(result['contract']['parties']),2);self.assertTrue(result['findings_candidates'])
  (self.root/'data'/a).write_text('原件发生外部修改')
  cached=execute(run,action);self.assertEqual(cached['status'],'error');self.assertIsNone(cached['contract']['candidate_count'])
