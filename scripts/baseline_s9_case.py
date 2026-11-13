"""Read-only source SQLite snapshot; all application writes target a temporary copy."""
import hashlib,itertools,json,sqlite3,tempfile,time,shutil
from pathlib import Path
from backend import config
root=config.ROOT
source=sqlite3.connect(f'file:{config.DB_PATH}?mode=ro',uri=True)
with tempfile.TemporaryDirectory(prefix='s9-baseline-',dir=root/'work/s9-0') as tmp:
 dest=Path(tmp)/'cases.db';copy=sqlite3.connect(dest);source.backup(copy);copy.close();source.close()
 config.DB_PATH=dest
 from backend.db import database
 database.DB_PATH=dest
 from backend.tools.service import load_case,screen_case,quote_rows
 c=sqlite3.connect(dest);c.row_factory=sqlite3.Row
 cases=[dict(x) for x in c.execute('select c.id,c.name,count(f.id) n from cases c join files f on c.id=f.case_id group by c.id having count(f.id)=10')]
 report=[];frozen=[]
 for case in cases:
  revision,docs=load_case(case['id']);templates=[b for d in docs if d['role']=='tender_template' for b in d['blocks']];bids=[d for d in docs if d['role']=='bid'];quotes=[d for d in docs if d['role']=='quote']
  files=[]
  for d in docs:
   p=root/'data'/d['id'];assert hashlib.sha256(p.read_bytes()).hexdigest()==d['sha']
   frozen_raw=root/'fixtures/holdout/s9/raw';frozen_raw.mkdir(exist_ok=True)
   shutil.copyfile(p,frozen_raw/d['id'])
   files.append(dict(id=d['id'],name=d['name'],sha256=d['sha'],role=d['role'],blocks=len(d['blocks']),cells=len(d['cells'])))
   if d['role'] in ('bid','tender_template'):frozen.append({'case':case['id'],'file':d['id'],'role':d['role'],'blocks':d['blocks']})
  pairs=[]
  for a,b in itertools.combinations(bids,2):
   if a['bidder_id']==b['bidder_id']:continue
   pairs.append({'a':a['id'],'b':b['id'],'old_combinations':len(a['blocks'])*len(b['blocks'])+(len(a['blocks'])+len(b['blocks']))*len(templates)})
  start=time.perf_counter();screen=screen_case(case['id']);elapsed=time.perf_counter()-start
  quote_results=[{'inputs':r.get('inputs'),'status':r['status'],'metrics':r['metrics'],'exclusions':r['exclusions']} for r in screen['results'] if r['tool']=='analyze_quote_pattern']
  report.append(dict(case=case,revision=revision,files=files,pairs=pairs,screen_seconds=elapsed,results=[{'tool':r['tool'],'inputs':r.get('inputs'),'status':r['status'],'warnings':r['warnings'],'coverage':r['coverage']} for r in screen['results']],quotes=quote_results))
 Path(root/'fixtures/holdout/s9/actual-parsed.json').write_text(json.dumps(frozen,ensure_ascii=False))
 Path(root/'artifacts/s9-0/actual-baseline.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 print(json.dumps([{'case':r['case']['name'],'seconds':r['screen_seconds'],'combinations':sorted(set(p['old_combinations'] for p in r['pairs'])),'quotes':[{'matched':q['metrics'].get('matched_count'),'valid':q['metrics'].get('valid_count'),'status':q['status']} for q in r['quotes']]} for r in report],ensure_ascii=False))
