"""Read-only backup of live database; migrate temporary clone only."""
import hashlib,json,re,shutil,sqlite3,tempfile,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import backend.db.database as database
from backend.config import ROOT
from backend.agent.store import initialize_agent

def collect(c,table,sort):
 return [tuple(x) for x in c.execute('SELECT * FROM '+table+' ORDER BY '+sort)]
with tempfile.TemporaryDirectory(prefix='p7-migration-') as temp:
 root=Path(temp);data=root/'data';data.mkdir();dbpath=root/'cases.db'
 with sqlite3.connect(f'file:{ROOT / "data/cases.db"}?mode=ro',uri=True) as src,sqlite3.connect(dbpath) as dst:src.backup(dst)
 with sqlite3.connect(dbpath) as c:
  before={t:collect(c,t,k) for t,k in [('cases','id'),('files','id'),('review_history','event_id'),('finding_reviews','rowid')]}
 for f in before['files']:
  fid=f[0]
  if not re.fullmatch('[a-f0-9]{12}',fid):raise RuntimeError('unexpected_file_id')
  source=ROOT/'data'/fid
  if not source.is_file() or source.is_symlink():raise RuntimeError('missing_original')
  if hashlib.sha256(source.read_bytes()).hexdigest()!=f[3]:raise RuntimeError('source_hash_mismatch')
  shutil.copyfile(source,data/fid)
 with patch.object(database,'DB_PATH',dbpath),patch.object(database,'DATA_DIR',data):
  database.initialize();database.initialize();initialize_agent();initialize_agent()
 with sqlite3.connect(dbpath) as c:
  after={t:collect(c,t,k) for t,k in [('cases','id'),('files','id'),('review_history','event_id'),('finding_reviews','rowid')]}
 if before!=after:raise RuntimeError('migration_changed_user_records')
 print(json.dumps({'result':'pass','live_db':'read-only backup','migration_runs':2,'counts':{k:len(v) for k,v in before.items()},'original_hashes':'verified'},ensure_ascii=False))
