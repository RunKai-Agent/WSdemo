"""Bounded S9-2 verification on read-only user-case snapshots or isolated probes."""
import os
os.environ['OMP_NUM_THREADS']='1';os.environ['OPENBLAS_NUM_THREADS']='1'
import argparse,hashlib,itertools,json,random,resource,sqlite3,tempfile,time
from pathlib import Path


def cases():
 from backend import config
 original=config.DB_PATH;before=hashlib.sha256(original.read_bytes()).hexdigest()
 with tempfile.TemporaryDirectory(prefix='s9-2-case-') as tmp:
  dest=Path(tmp)/'cases.db';source=sqlite3.connect(f'file:{original}?mode=ro',uri=True);copy=sqlite3.connect(dest);source.backup(copy)
  archived=[r[0] for r in copy.execute('SELECT d.case_id FROM deleted_cases d WHERE d.case_id IN (SELECT case_id FROM files GROUP BY case_id HAVING COUNT(*)=10)')]
  # Historical frozen cases are reactivated only in this disposable copy.
  for cid in archived:copy.execute('DELETE FROM deleted_cases WHERE case_id=?',(cid,))
  copy.commit();copy.close();source.close()
  config.DB_PATH=dest
  from backend.db import database
  database.DB_PATH=dest;database.DATA_DIR=Path(tmp)/'index'
  from backend.s9.checkpoints import install
  with database.db() as migration:install(migration)
  from backend.tools.service import load_case,screen_case
  from backend.agent.graph import verify_id
  c=sqlite3.connect(dest);rows=c.execute('SELECT c.id,c.name FROM cases c JOIN files f ON f.case_id=c.id GROUP BY c.id HAVING COUNT(*)=10').fetchall();c.close();reports=[]
  for cid,name in rows:
   revision,docs=load_case(cid);bids=[d for d in docs if d['role']=='bid'];templates=[b for d in docs if d['role']=='tender_template' for b in d['blocks']]
   pairs={frozenset((a['id'],b['id'])):len(a['blocks'])*len(b['blocks'])+(len(a['blocks'])+len(b['blocks']))*len(templates) for a,b in itertools.combinations(bids,2) if a['bidder_id']!=b['bidder_id']}
   start=time.perf_counter();result=screen_case(cid);elapsed=time.perf_counter()-start
   text=[r for r in result['results'] if r['tool']=='compare_documents']
   entries=[]
   for r in text:
    if r['status']=='needs_input':
     entries.append({'inputs':r['inputs'],'old_combinations':pairs[frozenset(r['inputs'].values())],'status':r['status'],'warnings':r['warnings'],'complete':False});continue
    assert r['status']=='ok' and r['coverage']['complete'],r
    assert all(verify_id(cid,e,{}) for e in r['evidence_ids'])
    entries.append({'inputs':r['inputs'],'old_combinations':pairs[frozenset(r['inputs'].values())],'status':r['status'],'complete':r['coverage']['complete'],'candidates':len(r['findings_candidates']),'evidence_count':len(r['evidence_ids'])})
   reports.append({'id':cid,'name':name,'revision':revision,'seconds':elapsed,'text':entries})
 assert {1376,1496}<={r['old_combinations'] for case in reports for r in case['text'] if r['status']=='ok' and r['complete']}
 assert before==hashlib.sha256(original.read_bytes()).hexdigest(),'Original DB changed during verification'
 return {'cases':reports,'original_database_unchanged':True,'archived_fixture_cases_reenabled_only_in_copy':archived}


def probe(kind):
 import backend.db.database as database
 from backend.tools.text_compare import compare_documents
 from backend.tools.text_catalog import MatchCatalog
 from unittest.mock import patch
 rng=random.Random(915)
 if kind=='long':
  a=''.join(chr(rng.randrange(0x4e00,0x7fff)) for _ in range(100000));b=a[4080:4200]
 else:a='甲乙丙丁戊己'*10000;b='甲乙丙丁戊己'*8000
 def block(text,s):return {'text':text,'source':s,'file_id':s}
 with tempfile.TemporaryDirectory(prefix='s9-2-probe-') as tmp,patch.object(database,'DATA_DIR',Path(tmp)),patch.object(MatchCatalog,'matches',side_effect=AssertionError('No pair expansion')):
  start=time.perf_counter();result=compare_documents([block(a,'a')],[block(b,'b')],[block('unrelated template','t')]);cold=time.perf_counter()-start
  start=time.perf_counter();warm=compare_documents([block(a,'a')],[block(b,'b')],[block('unrelated template','t')]);hot=time.perf_counter()-start
  assert result.status=='ok' and result.coverage['complete'] and result.findings_candidates
  assert warm.findings_candidates==result.findings_candidates
  size=sum(p.stat().st_size for p in Path(tmp).rglob('*') if p.is_file())
  return {'kind':kind,'characters':len(a)+len(b),'cold_seconds':cold,'hot_seconds':hot,'rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'index_disk_bytes':size,'result_bytes':len(result.model_dump_json().encode()),'complete':True,'no_pair_expansion':True,'matched_characters':result.metrics['b']['matched_characters']}

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('mode',choices=['cases','long','repeat']);a=p.parse_args();result=cases() if a.mode=='cases' else probe(a.mode);print(json.dumps(result,ensure_ascii=False))
