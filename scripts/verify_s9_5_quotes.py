"""Actual three CSV copies, isolated annotations; never change user materials."""
import hashlib,json,sqlite3
from itertools import combinations
from pathlib import Path
from tests.test_s9_quote_api import QuoteApiTests
from backend import config
root=Path.cwd();original=config.DB_PATH
before=hashlib.sha256(original.read_bytes()).hexdigest()
with sqlite3.connect(f'file:{original}?mode=ro',uri=True) as c:
 c.row_factory=sqlite3.Row
 records=[dict(r) for r in c.execute("SELECT f.id,f.name,f.sha,m.bidder_id FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE m.role='quote' AND NOT EXISTS(SELECT 1 FROM deleted_cases d WHERE d.case_id=f.case_id) ORDER BY f.id")]
assert len(records)==3, 'Expected active actual three-file quote fixture'
blobs={r['id']:(root/'data'/r['id']).read_bytes() for r in records}
assert all(hashlib.sha256(blobs[r['id']]).hexdigest()==r['sha'] for r in records)
fixture=QuoteApiTests('test_annotation_recomputes_version_sources_and_agent');fixture.setUp()
try:
 ids=[]
 for r in records:ids.append(fixture.upload(r['name'],r['bidder_id'],blobs[r['id']].decode('utf-8-sig')))
 initial,groups=fixture.screen();assert len(groups)==3
 pre=[]
 for g in groups:
  m=g['metrics'];assert (m['matched_count'],m['valid_count'],m['excluded_entries'])==(8,0,8)
  assert m['reason_counts']=={'price_basis_missing':8}
  for e in g['exclusions']:
   assert e['missing_basis_sides']==['a','b']
   for side in ('a','b'):
    assert e[side+'_rows'][0]['file']['file_id']==g['inputs'][side]
    for eid in e[side+'_rows'][0]['field_sources'].values():assert fixture.client.get(f'/api/cases/{fixture.cid}/evidence/{eid}').status_code==200
  pre.append({'files':[e['file_name'] for e in g['contract']['parties']],'matched':8,'valid':0,'excluded':8,'reasons':m['reason_counts']})
 for fid,r in zip(ids,records):
  response=fixture.client.put(f'/api/cases/{fixture.cid}/files/{fid}/role',json={'role':'quote','bidder_id':r['bidder_id'],'quote_basis':'unit_price'});assert response.status_code==200
 assert fixture.client.get(f'/api/cases/{fixture.cid}/screen/latest').json()['stale']
 rerun,groups=fixture.screen();assert rerun['material_revision']>initial['material_revision']
 after=[]
 for g in groups:
  m=g['metrics'];assert g['status']=='ok' and m['matched_count']==m['valid_count']==8 and not g['exclusions']
  assert all(row['basis_origin']=='file_annotation' and row['basis_annotation_revision'] for e in m['items'] for side in ('a','b') for row in e[side+'_rows'])
  after.append({'files':[e['file_name'] for e in g['contract']['parties']],'matched':8,'valid':8,'excluded':0,'status':g['status']})
 # Same annotated CSVs: incompatible currency/tax must still exclude affected rows.
 from backend.tools.service import load_case,quote_rows
 from backend.tools.pricing import compare_quotes
 _,docs=load_case(fixture.cid);a,b=[quote_rows(d)[0] for d in docs[:2]]
 a[0]['currency']='USD';b[1]['tax_basis']='不含税'
 incompatible=compare_quotes(a,b);assert incompatible.metrics['valid_count']==6
 assert incompatible.metrics['reason_counts']=={'currency_mismatch':1,'tax_basis_mismatch':1}
 result={'status':'passed','actual_file_sha256':{r['name']:r['sha'] for r in records},'initial':pre,'annotated_copy':after,'annotation_test_assumption':'在隔离副本中显式设置 unit_price，仅验证版本重算；不代表替用户确认原件真实报价口径','revision_before':initial['material_revision'],'revision_after':rerun['material_revision'],'incompatible_after_annotation':{'valid':6,'reasons':incompatible.metrics['reason_counts']},'original_database_unchanged':before==hashlib.sha256(original.read_bytes()).hexdigest(),'original_files_unchanged':all(hashlib.sha256((root/'data'/r['id']).read_bytes()).hexdigest()==r['sha'] for r in records)}
 assert result['original_database_unchanged'] and result['original_files_unchanged']
 Path('artifacts/s9-5/actual-quotes.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({'status':'passed','pairs':len(groups),'pre_valid':0,'post_valid':8,'original_unchanged':True}))
finally:fixture.tearDown()
