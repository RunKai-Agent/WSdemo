"""Verify migration twice on a read-only backup; never modify the user's database."""
import hashlib,sqlite3,tempfile
from pathlib import Path
from unittest.mock import patch
import backend.db.database as database

def digest(path,tables):
 with sqlite3.connect('file:'+str(path)+'?mode=ro&immutable=1',uri=True) as conn:
  present={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
  return {table:hashlib.sha256(repr(sorted(conn.execute('SELECT * FROM '+table).fetchall(),key=repr)).encode()).hexdigest() for table in tables if table in present}

def main():
 source=Path(database.DB_PATH).resolve()
 if not source.is_file():raise RuntimeError('项目数据库不存在')
 if Path(str(source)+'-wal').exists():raise RuntimeError('存在 WAL；请停止项目后再核验只读副本')
 before=hashlib.sha256(source.read_bytes()).hexdigest()
 with tempfile.TemporaryDirectory(prefix='s8-migration-') as temp:
  root=Path(temp);(root/'data').mkdir();copy=root/'copy.db'
  with sqlite3.connect('file:'+str(source)+'?mode=ro&immutable=1',uri=True) as original,sqlite3.connect(copy) as target:original.backup(target)
  tables=('cases','files','document_metadata','case_findings','case_finding_versions','finding_reviews','report_snapshots','case_revisions','s8_records')
  baseline=digest(copy,tables)
  with patch.object(database,'DB_PATH',copy),patch.object(database,'DATA_DIR',root/'data'):
   database.initialize();database.initialize()
  if digest(copy,tables)!=baseline:raise RuntimeError('迁移改变了已保存数据')
  if hashlib.sha256(source.read_bytes()).hexdigest()!=before:raise RuntimeError('原数据库内容发生变化')
  print('PASS: read-only backup; two migrations; preserved '+str(len(baseline))+' existing tables; source unchanged')
if __name__=='__main__':main()
