"""Idle-only local upgrade with consistent backup, bounded logs and preservation checks."""
import os,re,json,time,signal,sqlite3,hashlib,subprocess,shutil,urllib.request
from pathlib import Path
project=Path.cwd();work=project/'work/screen-summary';out=project/'artifacts/screen-summary';candidate=work/'candidate-dist';data=project/'data'
record={'status':'preparing','change':'screen-summary-v1'}
def originals():return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in data.iterdir() if p.is_file() and re.fullmatch('[a-f0-9]{12}',p.name)}
def inspect(path):
 c=sqlite3.connect(f'file:{path}?mode=ro',uri=True);tables={}
 for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
  if not re.fullmatch('[a-zA-Z0-9_]+',name):raise RuntimeError('unexpected_table_name')
  h=hashlib.sha256();count=0
  try:rows=c.execute(f'SELECT * FROM "{name}" ORDER BY rowid')
  except sqlite3.OperationalError:rows=c.execute(f'SELECT * FROM "{name}"')
  for row in rows:
   h.update(json.dumps(row,ensure_ascii=False,separators=(',',':'),default=lambda v:v.hex() if isinstance(v,bytes) else str(v)).encode());h.update(b'\n');count+=1
  tables[name]={'rows':count,'sha256':h.hexdigest()}
 c.close();return tables
if not (candidate/'index.html').is_file():raise SystemExit('candidate build missing')
read=sqlite3.connect(f'file:{data/"cases.db"}?mode=ro',uri=True)
active={t:read.execute(f"SELECT count(*) FROM {t} WHERE status IN ('queued','running','waiting_input','recoverable')").fetchone()[0] for t in ('agent_runs','s9_jobs','parse_jobs')}
if any(active.values()):read.close();raise SystemExit('active tasks; upgrade refused')
backup=work/'prepublish.sqlite'
if backup.exists():read.close();raise SystemExit('prepublish backup exists; refusing to overwrite or repeat release')
copy=sqlite3.connect(backup);read.backup(copy);copy.close()
revision_before=dict(read.execute('SELECT case_id,revision FROM case_revisions'));read.close();before=inspect(backup);files_before=originals()
checkpoint=data/'agent-checkpoints.sqlite';checkpoint_before=inspect(checkpoint) if checkpoint.exists() else None
if checkpoint.exists():
 src=sqlite3.connect(f'file:{checkpoint}?mode=ro',uri=True);dst=sqlite3.connect(work/'prepublish-checkpoints.sqlite');src.backup(dst);src.close();dst.close()
record.update(active_before=active,original_count=len(files_before),backup=str(backup.relative_to(project)),tables_before=before)
old_pids=subprocess.check_output(['lsof','-tiTCP:8765','-sTCP:LISTEN'],text=True).split()
if len(old_pids)!=1:raise SystemExit('expected one local server process')
old_pid=int(old_pids[0]);os.kill(old_pid,signal.SIGTERM)
for _ in range(100):
 try:os.kill(old_pid,0)
 except ProcessLookupError:break
 time.sleep(.1)
else:raise SystemExit('old server did not exit; upgrade stopped')
try:
 dist=project/'frontend/dist';(dist/'assets').mkdir(exist_ok=True)
 for p in (candidate/'assets').iterdir():
  if p.is_file():shutil.copy2(p,dist/'assets'/p.name)
 shutil.copy2(candidate/'index.html',dist/'index.html.next');os.replace(dist/'index.html.next',dist/'index.html')
 env={**os.environ,'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'}
 env.pop('BIAOZHENG_TESTING',None)
 with (work/'server-bootstrap.log').open('w') as log:
  server=subprocess.Popen([str(project/'.venv/bin/uvicorn'),'backend.main:app','--host','127.0.0.1','--port','8765','--no-access-log','--log-config',str(project/'work/s9-3/live-logging.json')],cwd=project,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 health=None
 for _ in range(150):
  try:
   health=json.loads(urllib.request.urlopen('http://127.0.0.1:8765/api/health',timeout=1).read())
   if health.get('screen_summary_contract')=='screen-summary-v1':break
  except Exception:pass
  if server.poll() is not None:raise RuntimeError('new_server_exited')
  time.sleep(.1)
 else:raise RuntimeError('new_server_health_timeout')
 html=urllib.request.urlopen('http://127.0.0.1:8765/').read().decode();script=re.search(r'<script[^>]+src="([^"]+)"',html)[1];served=urllib.request.urlopen('http://127.0.0.1:8765'+script).read();expected=candidate/script.removeprefix('/workspace/')
 if hashlib.sha256(served).hexdigest()!=hashlib.sha256(expected.read_bytes()).hexdigest():raise RuntimeError('static_build_mismatch')
 after=inspect(data/'cases.db');changed=[name for name in before if before[name]!=after.get(name)];unexpected=set(changed)-{'case_revisions','s8_rule_state'}
 read=sqlite3.connect(f'file:{data/"cases.db"}?mode=ro',uri=True);revision_after=dict(read.execute('SELECT case_id,revision FROM case_revisions'));read.close()
 if set(revision_before)!=set(revision_after) or any(revision_after[k]-v not in (0,1) for k,v in revision_before.items()):raise RuntimeError('unexpected_revision_change')
 if unexpected:raise RuntimeError('unexpected_existing_table_changes:'+','.join(sorted(unexpected)))
 if originals()!=files_before:raise RuntimeError('originals_changed')
 if checkpoint_before is not None and checkpoint_before!=inspect(checkpoint):raise RuntimeError('checkpoint_records_changed')
 record.update(status='pass',pid=server.pid,health=health,changed_existing_tables=changed,new_tables=sorted(set(after)-set(before)),tables_after=after,originals_unchanged=True,checkpoints_unchanged=True,script=script,script_sha256=hashlib.sha256(served).hexdigest(),database_restored=False,rollback_used=False)
 # Bound generated bundles to the candidate and rollback versions.
 keep=set(re.findall(r'assets/([^" ]+\.js)',(candidate/'index.html').read_text()+(work/'rollback/frontend/dist/index.html').read_text()))
 removed=[]
 for p in (dist/'assets').glob('index-*.js'):
  if p.name not in keep:p.unlink();removed.append(p.name)
 record['unreferenced_bundles_removed']=removed
except Exception as exc:
 record.update(status='failed',error_type=type(exc).__name__,error_code=str(exc)[:100],database_restored=False)
 # Never overwrite the live database: a rollback keeps any post-upgrade writes.
 if 'server' in globals() and server.poll() is None:
  server.terminate()
  try:server.wait(timeout=10)
  except subprocess.TimeoutExpired:raise RuntimeError('rollback_server_stop_timeout')
 olddist=work/'rollback/frontend/dist'
 for p in (olddist/'assets').iterdir():
  if p.is_file():shutil.copy2(p,project/'frontend/dist/assets'/p.name)
 shutil.copy2(olddist/'index.html',project/'frontend/dist/index.html')
 with (work/'rollback-bootstrap.log').open('w') as log:
  rollback=subprocess.Popen([str(project/'.venv/bin/uvicorn'),'backend.main:app','--host','127.0.0.1','--port','8765','--no-access-log','--log-config',str(project/'work/s9-3/live-logging.json')],cwd=work/'rollback',stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 record.update(rollback_used=True,rollback_pid=rollback.pid)
 raise
finally:(out/'release.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
print(json.dumps({k:record[k] for k in ('status','pid','original_count','originals_unchanged','checkpoints_unchanged','changed_existing_tables','new_tables','script')},ensure_ascii=False))
