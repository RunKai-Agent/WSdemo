import asyncio,contextvars,hashlib,io,json,logging,os,shutil,sqlite3,threading,time,uuid
from pathlib import Path
from fastapi import UploadFile
from backend.db import db,database
from backend.db.cases import create as create_project
from backend.s9 import jobs as screening

ASSETS=Path(__file__).resolve().parents[1]/'demo_assets'
_work_context=contextvars.ContextVar('demo_write',default=False)
_worker=None
_backup_lock=threading.Lock()
class DemoError(ValueError):pass

SCHEMA='''
CREATE TABLE IF NOT EXISTS user_demo_cases(case_id TEXT PRIMARY KEY,catalog_key TEXT NOT NULL,manifest_hash TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX IF NOT EXISTS user_demo_active ON user_demo_cases(catalog_key,manifest_hash) WHERE active=1;
CREATE TABLE IF NOT EXISTS user_demo_jobs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,mode TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'queued',completed_files INTEGER NOT NULL DEFAULT 0,total_files INTEGER NOT NULL,screen_id TEXT,error TEXT NOT NULL DEFAULT '',lease_token TEXT,lease_until REAL NOT NULL DEFAULT 0,created_at REAL NOT NULL,updated_at REAL NOT NULL,UNIQUE(case_id,mode));
CREATE INDEX IF NOT EXISTS user_demo_pending ON user_demo_jobs(status,lease_until);
CREATE TABLE IF NOT EXISTS user_demo_materials(case_id TEXT NOT NULL,name TEXT NOT NULL,file_id TEXT NOT NULL,sha TEXT NOT NULL,origin TEXT NOT NULL,PRIMARY KEY(case_id,name));
'''
LABELS={'queued':'正在准备演示项目','importing':'正在导入演示材料','screening':'正在进行规则初筛','completed':'演示项目已准备好','failed':'演示准备未完成','cancelled':'演示准备已取消'}
ERRORS={'resources':'演示文件暂不可用，请稍后重试。','space':'可用空间不足，已有材料已保留，请联系管理员。','busy':'项目有其他任务正在进行，请结束后重试。','changed':'材料或演示版本已更新，请核对材料后重试。','failed':'演示准备未完成，已有材料已保留，可以重试。','screen':'本次初筛未完成，已有材料已保留，可以继续初筛。'}

def install():
 with db() as c:c.executescript(SCHEMA)

def catalog_data():
 try:
  m=json.loads((ASSETS/'catalog.json').read_text())
  for item in m['files']+list(m['exports'].values()):
   name=item['name'];p=ASSETS/name
   if name!=Path(name).name or p.is_symlink() or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:raise ValueError()
  return m,hashlib.sha256(json.dumps(m,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
 except (OSError,ValueError,KeyError,TypeError):raise DemoError('resources') from None

def guard(case_id):
 if _work_context.get():return
 with db() as c:
  if not c.execute("SELECT 1 FROM sqlite_master WHERE name='user_demo_jobs'").fetchone():return
  busy=c.execute("SELECT 1 FROM user_demo_jobs WHERE case_id=? AND status IN ('queued','importing','screening')",(case_id,)).fetchone()
 if busy:
  from fastapi import HTTPException
  raise HTTPException(409,'演示材料正在准备，请稍后再操作。')

def check_idle(c,case_id):
 for table in ('agent_runs','s9_jobs','parse_jobs'):
  if c.execute(f"SELECT 1 FROM {table} WHERE case_id=? AND status IN ('queued','running') LIMIT 1",(case_id,)).fetchone():raise DemoError('busy')

def resources():
 database.DATA_DIR.mkdir(exist_ok=True,parents=True)
 size=Path(database.DB_PATH).stat().st_size if Path(database.DB_PATH).exists() else 0
 if shutil.disk_usage(database.DATA_DIR).free<max(256*1024*1024,size*2+16*1024*1024):raise DemoError('space')

def backup_once():
 import fcntl
 with _backup_lock:
  p=database.DATA_DIR/'backups';p.mkdir(exist_ok=True)
  with (p/'user-demo-backup.lock').open('a+b') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX)
   target=p/'before-user-demo.sqlite'
   if target.exists():return
   tmp=p/'before-user-demo.tmp'
   try:
    with db() as src:
     dest=sqlite3.connect(tmp)
     try:src.backup(dest)
     finally:dest.close()
    os.chmod(tmp,0o600);os.replace(tmp,target)
   finally:tmp.unlink(missing_ok=True)

def existing_case(c,m,fingerprint):
 rows=c.execute('SELECT case_id FROM user_demo_cases WHERE catalog_key=? AND manifest_hash=? AND active=1',(m['key'],fingerprint)).fetchall()
 for r in rows:
  if c.execute('SELECT 1 FROM cases WHERE id=? AND NOT EXISTS(SELECT 1 FROM deleted_cases WHERE case_id=?)',(r[0],r[0])).fetchone():return r[0]
  c.execute('UPDATE user_demo_cases SET active=0 WHERE case_id=?',(r[0],))
 return None

def start(mode='import',case_id=None):
 install();m,fingerprint=catalog_data();resources();backup_once()
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if mode=='import':
   if case_id:
    known=c.execute('SELECT manifest_hash FROM user_demo_cases WHERE case_id=?',(case_id,)).fetchone()
    if not known or known[0]!=fingerprint:raise DemoError('changed')
   else:case_id=existing_case(c,m,fingerprint)
   if not case_id:
    case_id=create_project(c,m['title'])['id'];c.execute('INSERT INTO user_demo_cases VALUES(?,?,?,1)',(case_id,m['key'],fingerprint))
  else:
   demo=c.execute('SELECT manifest_hash FROM user_demo_cases WHERE case_id=?',(case_id,)).fetchone()
   if not demo:raise LookupError('不是演示项目')
   if demo[0]!=fingerprint:raise DemoError('changed')
  active=c.execute("SELECT id,mode FROM user_demo_jobs WHERE case_id=? AND status IN ('queued','importing','screening')",(case_id,)).fetchone()
  if active:
   if mode=='supplement' and active['mode']!=mode:raise DemoError('busy')
   return active[0]
  row=c.execute('SELECT * FROM user_demo_jobs WHERE case_id=? AND mode=?',(case_id,mode)).fetchone()
  if row and row['status']=='completed':return row['id']
  if row and row['lease_token'] and row['lease_until']>time.time():raise DemoError('busy')
  check_idle(c,case_id)
  now=time.time()
  if row:
   c.execute("UPDATE user_demo_jobs SET status='queued',error='',lease_token=NULL,lease_until=0,updated_at=? WHERE id=?",(now,row['id']));ident=row['id']
  else:
   ident=uuid.uuid4().hex;total=sum((i['origin']=='synthetic_supplement')==(mode=='supplement') for i in m['files'])
   c.execute('INSERT INTO user_demo_jobs(id,case_id,mode,total_files,created_at,updated_at) VALUES(?,?,?,?,?,?)',(ident,case_id,mode,total,now,now))
 wake();return ident

def status(ident):
 install()
 with db() as c:
  row=c.execute('SELECT * FROM user_demo_jobs WHERE id=?',(ident,)).fetchone()
  if not row or c.execute('SELECT 1 FROM deleted_cases WHERE case_id=?',(row['case_id'],)).fetchone():raise LookupError('任务不存在')
  value={'id':row['id'],'case_id':row['case_id'],'status':row['status'],'label':LABELS.get(row['status'],'演示准备未完成'),'completed_files':row['completed_files'],'total_files':row['total_files'],'message':ERRORS.get(row['error'],'') if row['error'] else '', 'is_supplement':row['mode']=='supplement','can_retry':row['status'] in ('failed','cancelled')}
  return value

def catalog():
 install();m,fingerprint=catalog_data()
 with db() as c:
  alive=c.execute('SELECT d.case_id FROM user_demo_cases d JOIN cases x ON x.id=d.case_id WHERE d.catalog_key=? AND d.manifest_hash=? AND d.active=1 AND NOT EXISTS(SELECT 1 FROM deleted_cases WHERE case_id=d.case_id)',(m['key'],fingerprint)).fetchone();cid=alive[0] if alive else None
  row=c.execute('SELECT id FROM user_demo_jobs WHERE case_id=? ORDER BY updated_at DESC LIMIT 1',(cid,)).fetchone() if cid else None
 return {'title':m['title'],'description':m['description'],'notice':m['source_notice'],'files':[{'name':i['name'],'role':{'bid':'投标文件','quote':'报价材料','supplement':'脱敏参考材料','tender_template':'演示模板'}[i['role']],'origin':{'anonymized_source':'脱敏原文','synthetic':'合成情节','synthetic_supplement':'合成补充模板'}[i['origin']]} for i in m['files']],'case_id':cid,'job':status(row[0]) if row else None}

def cancel(ident):
 value=status(ident)
 with db() as c:
  c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT status,screen_id FROM user_demo_jobs WHERE id=?',(ident,)).fetchone()
  if row['status']=='completed':return value
  # Do not interrupt a currently writing step; cancellation is observed next step.
  c.execute("UPDATE user_demo_jobs SET status='cancelled',updated_at=? WHERE id=?",(time.time(),ident))
 if row['screen_id']:
  try:screening.cancel(value['case_id'],row['screen_id'])
  except (ValueError,LookupError):pass
 return status(ident)

def retry(ident):
 value=status(ident)
 with db() as c:mode=c.execute('SELECT mode FROM user_demo_jobs WHERE id=?',(ident,)).fetchone()[0]
 return start(mode,value['case_id'])

async def import_item(cid,item):
 from backend.api import routes,p3
 from backend.api.s8_records import DocumentLot,bind_document_lot
 with db() as c:
  row=c.execute('SELECT id FROM files WHERE case_id=? AND name=? AND sha=? ORDER BY rowid DESC LIMIT 1',(cid,item['name'],item['sha256'])).fetchone()
 if not row:
  raw=(ASSETS/item['name']).read_bytes()
  result=await routes.upload(cid,[UploadFile(io.BytesIO(raw),filename=item['name'])])
  if not result or result[0].get('error'):raise DemoError('failed')
  with db() as c:row=c.execute('SELECT id FROM files WHERE case_id=? AND name=? AND sha=? ORDER BY rowid DESC LIMIT 1',(cid,item['name'],item['sha256'])).fetchone()
 fid=row[0]
 p3.update_role(cid,fid,p3.MaterialRole(role=item['role'],bidder_id=item['bidder_id'],quote_basis='unit_price' if item['role']=='quote' else None))
 if item['role'] in ('bid','quote'):bind_document_lot(cid,DocumentLot(file_id=fid,lot_id='__whole_project__'))
 with db() as c:c.execute('INSERT OR REPLACE INTO user_demo_materials VALUES(?,?,?,?,?)',(cid,item['name'],fid,item['sha256'],item['origin']))
 return fid

def process_once():
 install();now=time.time();token=uuid.uuid4().hex
 with db() as c:
  c.execute('BEGIN IMMEDIATE');c.execute("UPDATE user_demo_jobs SET status='cancelled',lease_token=NULL,lease_until=0 WHERE status IN ('queued','importing','screening') AND EXISTS(SELECT 1 FROM deleted_cases WHERE case_id=user_demo_jobs.case_id)");row=c.execute("SELECT j.* FROM user_demo_jobs j WHERE j.status IN ('queued','importing','screening') AND j.lease_until<? AND NOT EXISTS(SELECT 1 FROM deleted_cases WHERE case_id=j.case_id) ORDER BY j.created_at LIMIT 1",(now,)).fetchone()
  if not row:return False
  job=dict(row);c.execute('UPDATE user_demo_jobs SET lease_token=?,lease_until=? WHERE id=?',(token,now+120,job['id']))
 started_screen=None
 context=_work_context.set(True)
 def save(**values):
  values['updated_at']=time.time();values['lease_until']=0;values['lease_token']=None
  with db() as c:c.execute('UPDATE user_demo_jobs SET '+','.join(k+'=?' for k in values)+' WHERE id=? AND lease_token=? AND status!=\'cancelled\'',(*values.values(),job['id'],token))
 try:
  m,fingerprint=catalog_data();resources()
  with db() as c:old=c.execute('SELECT manifest_hash FROM user_demo_cases WHERE case_id=?',(job['case_id'],)).fetchone()
  if not old or old[0]!=fingerprint:raise DemoError('changed')
  if job['status']=='screening':
   state=screening.get(job['case_id'],job['screen_id'])
   if state['status']=='completed' and not state['stale']:save(status='completed',error='')
   elif state['status'] in ('failed','cancelled','paused') or state['stale']:save(status='failed',error='screen')
   else:save(status='screening')
   return True
  from backend.api.routes import set_project_lot_scope
  set_project_lot_scope(job['case_id'],{'mode':'single','lot_id':'__whole_project__'})
  items=[i for i in m['files'] if (i['origin']=='synthetic_supplement')==(job['mode']=='supplement')]
  with db() as c:done={r[0] for r in c.execute('SELECT name FROM user_demo_materials WHERE case_id=?',(job['case_id'],))}
  item=next((i for i in items if i['name'] not in done),None)
  if item:
   asyncio.run(import_item(job['case_id'],item));save(status='importing',completed_files=sum(i['name'] in done or i['name']==item['name'] for i in items),error='')
  else:
   # Reuse or resume the same screening job after an interrupted step.
   sid=job['screen_id']
   if sid:
    try:
     old=screening.get(job['case_id'],sid)
     if old['status'] in ('failed','cancelled','paused') and not old['stale']:screening.resume(job['case_id'],sid)
     elif old['stale']:sid=None
    except LookupError:sid=None
   if not sid:
    candidate=screening.latest(job['case_id'])
    if candidate and candidate.get('id') and candidate.get('status')=='completed' and not candidate.get('stale'):sid=candidate['id']
    else:sid=screening.create(job['case_id'])
   started_screen=sid
   save(status='screening',screen_id=sid,completed_files=len(items),error='')
 except DemoError as exc:save(status='failed',error=str(exc) if str(exc) in ERRORS else 'failed')
 except Exception:save(status='failed',error='failed');logging.getLogger(__name__).error('Demo preparation step failed; task can be retried.')
 finally:
  with db() as c:
   current=c.execute('SELECT status FROM user_demo_jobs WHERE id=?',(job['id'],)).fetchone()
   c.execute('UPDATE user_demo_jobs SET lease_token=NULL,lease_until=0 WHERE id=? AND lease_token=?',(job['id'],token))
  if current and current[0]=='cancelled' and started_screen:
   try:screening.cancel(job['case_id'],started_screen)
   except (LookupError,ValueError):pass
  _work_context.reset(context)
 return True

class Worker:
 def __init__(self):self.event=threading.Event();self.thread=threading.Thread(target=self.loop,name='demo-prepare',daemon=True)
 def loop(self):
  while not self.event.is_set():
   try:process_once()
   except sqlite3.OperationalError:pass
   self.event.wait(.5)
 def start(self):self.thread.start()
 def stop(self):
  self.event.set();self.thread.join(10)
  if self.thread.is_alive():raise RuntimeError('Demo preparation worker did not stop')

def wake():pass # bounded polling, no additional compute pool

def start_worker():
 global _worker
 install()
 if _worker is None:_worker=Worker();_worker.start()
def stop_worker():
 global _worker
 if _worker:_worker.stop();_worker=None
