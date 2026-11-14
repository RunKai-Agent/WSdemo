"""Read-only production backup; all migrations and computation run on a disposable copy."""
import os,json,sqlite3,tempfile,hashlib,shutil,re
from pathlib import Path
from unittest.mock import patch
os.environ['BIAOZHENG_TESTING']='1'
project=Path.cwd();source=project/'data';before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir() if p.is_file() and re.fullmatch('[a-f0-9]{12}',p.name)}
import backend.db.database as database
import backend.tools.service as service
import backend.agent.graph as graph
import backend.ingestion.lot_scope as lot_scope
from backend.s9.payloads import loads_snapshot
from backend.agent.store import initialize_agent
results=[]
with tempfile.TemporaryDirectory(prefix='business-user-copy-',dir=project/'work') as tmp:
 root=Path(tmp);(root/'data').mkdir();original=sqlite3.connect(f'file:{source/"cases.db"}?mode=ro',uri=True);copy=sqlite3.connect(root/'copy.db');original.backup(copy);original.close();copy.row_factory=sqlite3.Row
 cases=[r[0] for r in copy.execute('SELECT c.id FROM cases c WHERE NOT EXISTS(SELECT 1 FROM deleted_cases d WHERE d.case_id=c.id) ORDER BY c.rowid DESC')]
 old={}
 for cid in cases:
  row=copy.execute('SELECT result_json FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(cid,)).fetchone()
  old[cid]=loads_snapshot(row[0]) if row else None
 copy.close()
 for fid in before:shutil.copy2(source/fid,root/'data'/fid)
 with patch.object(database,'DB_PATH',root/'copy.db'),patch.object(database,'DATA_DIR',root/'data'),patch.object(service,'ROOT',root),patch.object(graph,'DATA_DIR',root/'data'),patch.object(lot_scope,'ROOT',root):
  database.initialize();initialize_agent()
  for cid in cases[:2]:
   result=service.screen_case(cid);a=result['assessment'];prior=old[cid]
   _,documents=service.load_case(cid)
   declared_synthetic=any('合成演示' in b.get('text','') or '合成测试' in b.get('text','') for d in documents for b in d['blocks'])
   results.append({'case_hash':hashlib.sha256(cid.encode()).hexdigest()[:12],'dataset_origin':'user_workspace','input_declares_synthetic':declared_synthetic,'synthetic':True if declared_synthetic else None,'previous_raw_candidates':sum(len(g.get('findings_candidates',[])) for g in (prior or {}).get('results',[])) if prior else None,'raw_candidates':a['raw_candidate_count'],'business_issues':a['issue_count'],'needs_investigation':sum(o['status']=='needs_investigation' for o in a['observations']),'explained_or_excluded':sum(o['status']!='needs_investigation' for o in a['observations']),'gaps':[{'tool':g['tool'],'state':g['state'],'optional':g['optional']} for g in a['gaps']],'status':a['status']})
after={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir() if p.is_file() and re.fullmatch('[a-f0-9]{12}',p.name)}
assert before==after
out={'production_read_only':True,'originals_unchanged':True,'original_count':len(before),'copied_cases':results,'limitation':'没有可靠业务标签，不估计识别准确率；真实材料未标注为合成正例。'}
Path('artifacts/business-remediation/user-copy.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False))
