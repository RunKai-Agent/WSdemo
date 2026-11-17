"""Read-only guard shared by the GitHub deployment entry point."""
import argparse,sqlite3
from pathlib import Path

def check_idle(data):
 path=Path(data)/'cases.db'
 if not path.exists():return
 c=sqlite3.connect(f'file:{path.resolve()}?mode=ro',uri=True)
 try:
  for table in ('agent_runs','s9_jobs','parse_jobs','user_demo_jobs','material_analysis_jobs'):
   if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() and c.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running','importing','screening') LIMIT 1").fetchone():raise RuntimeError('有任务正在运行，暂不构建或切换版本；任务结束后再更新')
 finally:c.close()
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('data');a=p.parse_args()
 try:check_idle(a.data)
 except RuntimeError as e:raise SystemExit(str(e))
