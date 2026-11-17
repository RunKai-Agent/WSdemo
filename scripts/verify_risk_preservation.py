"""Reclassify an isolated copy and prove all original records/files remain. No LLM."""
import argparse,collections,hashlib,json,os,shutil,sqlite3,tempfile
from pathlib import Path
from unittest.mock import patch
os.environ['BIAOZHENG_TESTING']='1'
os.environ['BIAOZHENG_MATERIAL_ANALYSIS']='1'
from backend.db import database
from backend.agent import graph,store as agent_store
from backend.material_analysis import store,jobs
from backend.api.material_analysis import view

def rows(c,table):return collections.Counter(tuple(r) for r in c.execute('SELECT * FROM "'+table+'"'))
def main(source,out):
 out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='risk-preserve-') as td:
  root=Path(td);data=root/'data';data.mkdir();a=sqlite3.connect('file:'+str(source/'data/cases.db')+'?mode=ro',uri=True);b=sqlite3.connect(root/'copy.sqlite');a.backup(b);b.close()
  tables=[r[0] for r in a.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'")];before={t:rows(a,t) for t in tables};files=list(a.execute('SELECT id,sha FROM files'));cases=[r[0] for r in a.execute('SELECT DISTINCT case_id FROM material_publications')];a.close()
  for fid,sha in files:
   p=source/'data'/fid;assert hashlib.sha256(p.read_bytes()).hexdigest()==sha;shutil.copy2(p,data/fid)
  with patch.object(database,'DB_PATH',root/'copy.sqlite'),patch.object(database,'DATA_DIR',data),patch.object(graph,'DATA_DIR',data),patch.object(graph,'call_json',side_effect=AssertionError('no model')),patch('backend.agent.model.call_json',side_effect=AssertionError('no model')):
   database.initialize();agent_store.initialize_agent();store.install();result={}
   for cid in cases:
    old=store.current(cid);ident=jobs.create(cid);jobs.work(ident);job=jobs.get(cid);assert job['status']=='completed',job
    decision=view(cid);ledger=[]
    for row in old:
     latest=[r for r in store.current(cid,job['input_key']) if r['stable_key']==row['stable_key']]
     assert latest,('lost classification',row['id'])
     d=latest[0]['payload']['judgment'];ledger.append({'old_id':row['id'],'new_id':latest[0]['id'],'decision':d['decision'],'rule_id':d.get('rule_id'),'reason':d['reason']})
    result[cid]={'old_publications':len(old),'ledger':ledger,'view':decision,'job':job}
   c=sqlite3.connect(root/'copy.sqlite');preserved={t:sum((old & rows(c,t)).values())==sum(old.values()) for t,old in before.items()};c.close();assert all(preserved.values()),preserved
   assert all(hashlib.sha256((data/fid).read_bytes()).hexdigest()==sha for fid,sha in files)
   report={'tables_retained':preserved,'original_file_count':len(files),'all_original_files_retained':True,'cases':result};(out/'preservation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({'tables':len(tables),'files':len(files),'cases':{cid:{'risks':r['view']['active_count'],'asks':r['view']['material_count'],'reclassified':len(r['ledger'])} for cid,r in result.items()}},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('out',type=Path);v=p.parse_args();main(v.source,v.out)
