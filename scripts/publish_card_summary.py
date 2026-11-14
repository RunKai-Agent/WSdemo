"""Publish static UI only, preserving the running backend and all case data."""
import hashlib,json,os,re,shutil,sqlite3,urllib.request
from pathlib import Path
root=Path.cwd();work=root/'work/card-summary';out=root/'artifacts/card-summary';dist=root/'frontend/dist';candidate=work/'candidate-dist'
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def tables(path):
 c=sqlite3.connect(f'file:{path}?mode=ro',uri=True);result={}
 for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
  if not re.fullmatch('[a-zA-Z0-9_]+',name):raise RuntimeError('unexpected table')
  try:rows=c.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
  except sqlite3.OperationalError:rows=c.execute(f'SELECT * FROM "{name}"').fetchall()
  result[name]={'count':len(rows),'hash':hashlib.sha256(json.dumps(rows,ensure_ascii=False,default=str).encode()).hexdigest()}
 c.close();return result
def originals():return {p.name:sha(p) for p in (root/'data').iterdir() if p.is_file() and re.fullmatch('[a-f0-9]{12}',p.name)}
if not (candidate/'index.html').is_file():raise SystemExit('candidate missing')
backup=work/f'prepublish-{sha(candidate/"index.html")[:12]}.sqlite'
if backup.exists():raise SystemExit('release backup exists; refuse repeat')
c=sqlite3.connect(f'file:{root/"data/cases.db"}?mode=ro',uri=True)
active={t:c.execute(f"SELECT count(*) FROM {t} WHERE status IN ('queued','running','waiting_input','recoverable')").fetchone()[0] for t in ['agent_runs','s9_jobs','parse_jobs']}
if any(active.values()):c.close();raise SystemExit('active jobs; publish refused')
dst=sqlite3.connect(backup);c.backup(dst);dst.close();c.close()
before=tables(backup);files=originals();checkpoint=root/'data/agent-checkpoints.sqlite';check_before=tables(checkpoint) if checkpoint.exists() else None
rollback=work/f'previous-dist-{sha(candidate/"index.html")[:12]}';shutil.copytree(dist,rollback)
record={'status':'preparing','change':'card-summary-v1','backend_restarted':False,'active_before':active}
try:
 for p in (candidate/'assets').iterdir():shutil.copy2(p,dist/'assets'/p.name)
 shutil.copy2(candidate/'index.html',dist/'index.html.next');os.replace(dist/'index.html.next',dist/'index.html')
 html=urllib.request.urlopen('http://127.0.0.1:8765/').read().decode();script=re.search(r'<script[^>]+src="([^"]+)"',html)[1]
 served=urllib.request.urlopen('http://127.0.0.1:8765'+script).read()
 if hashlib.sha256(served).hexdigest()!=sha(candidate/script.removeprefix('/workspace/')):raise RuntimeError('bundle mismatch')
 if before!=tables(root/'data/cases.db'):raise RuntimeError('database changed during publish')
 if originals()!=files:raise RuntimeError('original material changed')
 if check_before is not None and check_before!=tables(checkpoint):raise RuntimeError('checkpoint changed')
 record.update(status='pass',script=script,database_unchanged=True,originals_unchanged=True,original_count=len(files),checkpoints_unchanged=True,backup=str(backup.relative_to(root)))
except Exception:
 shutil.copy2(rollback/'index.html',dist/'index.html');record['status']='failed';raise
finally:(out/'release.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
print(json.dumps(record,ensure_ascii=False))
