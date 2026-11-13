import json,random,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from tests.test_s9_exact import oracle
from backend.tools.text_catalog import MatchCatalog,read_catalog
from backend.tools.text_index import fingerprint_index,exact_catalog,windows,WINDOW_CHARS
from backend.tools.text_compare import compare_documents
from backend.tools.text_dense import catalog_page


def block(text,source,file=None,line=None):
 return {'text':text,'source':source,'file_id':file or source,'location':{'line':line or 1,'method':'text'}}

class CatalogAcceptance(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.patch=patch('backend.db.database.DATA_DIR',self.root);self.patch.start()
 def tearDown(self):self.patch.stop();self.temp.cleanup()
 def test_all_maximal_intervals_against_independent_oracle(self):
  rng=random.Random(912)
  samples=[('甲'*70,'甲'*55),('abc'*25,'x'+'abc'*22),('ab'*20+'c'+'ab'*20,'ab'*35),('xyz'*15+'a'*40,'a'*30+'xyz'*15)]
  for _ in range(45):
   a=''.join(rng.choice('甲乙丙丁') for _ in range(80));b=''.join(rng.choice('甲乙丙丁') for _ in range(75));start=rng.randrange(30);b=b[:10]+a[start:start+35]+b[45:];samples.append((a,b))
  for a,b in samples:
   with self.subTest(a=a[:10],b=b[:10]):
    c=MatchCatalog(a,b);expected=oracle(a,b);self.assertEqual(set(c.matches()),expected);self.assertEqual(set(read_catalog(c.compact()).matches()),expected)
    for side,text in enumerate((a,b)):
     coverage={p for match in expected for p in range(match[side*2],match[side*2+1])}
     self.assertEqual({p for start,end in c.coverage(side) for p in range(start,end)},coverage)
 def test_window_boundary_and_persistent_positions(self):
  rng=random.Random(913);text=''.join(chr(rng.randrange(0x4e00,0x7fff)) for _ in range(13000));pos=WINDOW_CHARS-15;passage=text[pos:pos+30]
  left,key,hit=fingerprint_index(text,'bid',{'file':'a','parser':'v1'});self.assertFalse(hit)
  right,_,_=fingerprint_index(passage,'bid',{'file':'b','parser':'v1'});self.assertTrue(set(left)&set(right))
  with patch('backend.tools.text_index.fingerprints',side_effect=AssertionError('must reuse persisted positions')):
   again,key2,hit=fingerprint_index(text,'bid',{'file':'a','parser':'v1'});self.assertTrue(hit);self.assertEqual(left,again);self.assertEqual(key,key2)
  template,tk,_=fingerprint_index(text,'template');self.assertNotEqual(key,tk)
  c,k,hit=exact_catalog(text,passage);self.assertIn((pos,pos+30,0,30),set(c.matches()))
  c2,k2,hit=exact_catalog(text,passage);self.assertTrue(hit);self.assertEqual(k,k2)
 def test_hash_collision_cannot_create_a_match(self):
  with patch('backend.tools.text_index.fingerprints',return_value=[(1,0)]):
   result=compare_documents([block('甲'*5000,'a')],[block('乙'*5000,'b')],[block('丙'*100,'t')])
  self.assertEqual(result.status,'ok');self.assertFalse(result.findings_candidates);self.assertEqual(result.metrics['a']['matched_characters'],0)
 def test_long_attachment_and_template_interval_change(self):
  rng=random.Random(914);long=''.join(chr(rng.randrange(0x4e00,0x7fff)) for _ in range(16000));passage=long[4080:4200]
  a=[block(long,'a')];b=[block(passage,'b')]
  first=compare_documents(a,b,[block('unrelated template','t')]);self.assertEqual(first.status,'ok');self.assertTrue(first.findings_candidates);self.assertEqual(first.metrics['b']['matched_characters'],120)
  raw=next(c for c in first.metrics['match_catalogs'] if c['scope']=='raw');page=catalog_page(first,'raw',raw['id'],limit=10);self.assertTrue(page['items']);self.assertEqual(page['items'][0]['left_occurrences'][0]['sources'][0]['source'],'a')
  changed=compare_documents(a,b,[block(passage[:60],'t')]);self.assertEqual(changed.status,'ok');self.assertTrue(changed.findings_candidates);self.assertEqual(changed.metrics['b']['non_template_characters'],60);self.assertEqual(changed.findings_candidates[0]['length'],60)
  explained=compare_documents(a,b,[block(passage,'t')]);self.assertFalse(explained.findings_candidates);self.assertEqual(explained.metrics['b']['non_template_characters'],0);self.assertTrue(explained.exclusions)
 def test_dense_repetition_compact_complete_and_no_pair_enumeration(self):
  with patch.object(MatchCatalog,'matches',side_effect=AssertionError('do not expand location pairs during comparison')):
   result=compare_documents([block('甲'*12000,'a')],[block('甲'*10000,'b')],[block('unrelated template','t')])
  self.assertEqual(result.status,'ok');self.assertTrue(result.coverage['occurrences_complete']);self.assertEqual(result.metrics['a']['matched_characters'],12000);self.assertEqual(result.metrics['b']['matched_characters'],10000)
  raw=next(c for c in result.metrics['match_catalogs'] if c['scope']=='raw');catalog=read_catalog(raw['catalog']);self.assertLess(len(json.dumps(raw)),1000000);self.assertEqual(catalog.longest()[1]-catalog.longest()[0],10000)
  page=catalog_page(result,'raw',raw['id'],limit=3);self.assertEqual(len(page['items']),3);self.assertEqual(page['next_offset'],3)
 def test_duplicate_runs_keep_all_files_without_pair_product(self):
  text='共同重复片段'*10
  # Unknown ordering fences separate file occurrences; content is indexed once.
  result=compare_documents([block(text,'a1','A'),block(text,'a2','B')],[block(text,'b1','C'),block(text,'b2','D')],[block('unrelated','t')])
  # Force grouped representation with a long passage to exercise deduplication.
  text=text*100
  result=compare_documents([block(text,'a1','A'),block(text,'a2','B')],[block(text,'b1','C'),block(text,'b2','D')],[block('unrelated','t')])
  self.assertEqual(set(result.findings_candidates[0]['sources']),{'a1','a2','b1','b2'})
  raw=next(c for c in result.metrics['match_catalogs'] if c['scope']=='raw');self.assertEqual(len(raw['left_occurrences']),2);self.assertEqual(len(raw['right_occurrences']),2)
 def test_public_catalogs_cover_every_raw_and_non_template_interval(self):
  a='甲'*35+'乙'*35+'丙'*35
  b='甲'*40+'乙'*35+'丙'*40
  template='乙'*35
  result=compare_documents([block(a,'a')],[block(b,'b')],[block(template,'t')])
  actual={scope:set() for scope in ('raw','non_template')}
  for record in result.metrics['match_catalogs']:
   if record['scope'] not in actual:continue
   lo=record['left_occurrences'][0]['normalized_span'][0];ro=record['right_occurrences'][0]['normalized_span'][0]
   actual[record['scope']].update((x+lo,y+lo,u+ro,v+ro) for x,y,u,v in read_catalog(record['catalog']).matches())
  expected=oracle(a,b);self.assertEqual(actual['raw'],expected)
  masks=[{i for m in oracle(text,template) for i in range(m[0],m[1])} for text in (a,b)];novel=set()
  for x,y,u,v in expected:
   start=None
   for p in range(y-x+1):
    valid=p<y-x and x+p not in masks[0] and u+p not in masks[1]
    if valid and start is None:start=p
    if not valid and start is not None:
     if p-start>=30:novel.add((x+start,x+p,u+start,u+p))
     start=None
  self.assertEqual(actual['non_template'],novel)
 def test_reference_aliases_and_version_changes_preserve_identity(self):
  text='共同重复片段'*1000
  compare_documents([block(text,'a1','A'),block(text,'a2','B')],[block(text,'b1','C'),block(text,'b2','D')],[block('unrelated','t')])
  c=sqlite3.connect(self.root/'s9-text-index.sqlite');references=''.join(r[0] for r in c.execute('SELECT reference_json FROM file_index'));c.close()
  for source in ('a1','a2','b1','b2'):self.assertIn(source,references)
  _,key,_=fingerprint_index(text)
  with patch('backend.tools.text_index.NORMALIZATION_VERSION','future-rule-version'):
   _,changed,hit=fingerprint_index(text);self.assertNotEqual(key,changed);self.assertFalse(hit)
 def test_template_content_groups_preserve_all_source_occurrences(self):
  text='甲乙丙丁戊己'*20
  result=compare_documents([block(text,'a')],[block(text,'b')],[block(text,'t1','T1'),block(text,'t2','T2')])
  self.assertFalse(result.findings_candidates);self.assertEqual(result.metrics['a']['non_template_characters'],0)
  records=[r for r in result.metrics['match_catalogs'] if r['scope']=='template_a'];self.assertEqual(len(records),1);self.assertEqual(len(records[0]['right_occurrences']),2)
  page=catalog_page(result,'template_a',records[0]['id'],limit=1);sources={s['source'] for o in page['items'][0]['right_occurrences'] for s in o['sources']};self.assertEqual(sources,{'t1','t2'});self.assertTrue({'t1','t2'}<=set(result.evidence_ids))
