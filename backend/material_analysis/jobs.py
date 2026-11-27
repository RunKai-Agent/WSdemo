"""One bounded compute worker; durable phases, idempotent publications and cancellation."""
import json,os,threading,time,uuid
from backend.db import db
from backend.material_analysis import store,index,checks,adjudication
_worker=None

def enabled():return os.getenv('BIAOZHENG_MATERIAL_ANALYSIS','1')=='1'
def create(cid):
 store.install();m=store.manifest(cid);key=store.digest(m);now=time.time()
 with db() as c:
  c.execute('BEGIN IMMEDIATE');old=c.execute("SELECT * FROM material_analysis_jobs WHERE case_id=? AND input_key=? ORDER BY created DESC LIMIT 1",(cid,key)).fetchone()
  if old:
   if old['status'] in ('failed','cancelled'):c.execute("UPDATE material_analysis_jobs SET status='queued',error=NULL,updated=? WHERE id=?",(now,old['id']))
   return old['id']
  c.execute("UPDATE material_analysis_jobs SET status='failed',error='materials_changed' WHERE case_id=? AND status IN ('running','queued')",(cid,))
  ident=uuid.uuid4().hex;c.execute('INSERT INTO material_analysis_jobs(id,case_id,revision,input_key,manifest_json,status,created,updated) VALUES(?,?,?,?,?,?,?,?)',(ident,cid,m['revision'],key,store.dumps(m),'queued',now,now))
 return ident

def get(cid,ident=None):
 store.install();current_key=store.digest(store.manifest(cid))
 with db() as c:
  row=c.execute('SELECT * FROM material_analysis_jobs WHERE case_id=? '+('AND id=? ' if ident else '')+'ORDER BY (input_key=?) DESC,created DESC LIMIT 1',(cid,ident,current_key) if ident else (cid,current_key)).fetchone()
 if not row:return {'status':'none','coverage':{},'stale':False}
 value=dict(row);value['coverage']=json.loads(value.pop('coverage_json'));value.pop('manifest_json');value['stale']=current_key!=value['input_key'];return value

def work(ident,stop=None,caller_check=None):
 from backend.s9.jobs import _compute_lock
 with _compute_lock:
  with db() as c:
   if not c.execute("UPDATE material_analysis_jobs SET status='running',updated=? WHERE id=? AND status='queued'",(time.time(),ident)).rowcount:return
   row=dict(c.execute('SELECT * FROM material_analysis_jobs WHERE id=?',(ident,)).fetchone())
  coverage=json.loads(row['coverage_json'])
  last_manifest_check=[0.]
  def check(force=False):
   if caller_check:
    try:caller_check()
    except InterruptedError:raise InterruptedError('caller_stopped')
   if stop and stop.is_set():raise InterruptedError('service_stopped')
   with db() as c:current=c.execute('SELECT status FROM material_analysis_jobs WHERE id=?',(ident,)).fetchone()
   if not current or current[0]!='running':raise InterruptedError('cancelled')
   if force or time.monotonic()-last_manifest_check[0]>.2:
    last_manifest_check[0]=time.monotonic()
    if store.digest(store.manifest(row['case_id']))!=row['input_key']:raise InterruptedError('materials_changed')
  try:
   stages=[('index',lambda:index.build(row['case_id'],check)),('semantic',lambda:checks.text_checks(row,check)),('visual',lambda:checks.visual_checks(row,check)),('special',lambda:checks.common_checks(row,check)),('judgment',lambda:adjudication.scan(row,check))]
   start=next((n for n,(name,_) in enumerate(stages) if name==row['phase']),0)
   for n,(name,action) in enumerate(stages[start:],start):
    check(True)
    try:
     from .batch import session as publication_batch
     with publication_batch(row['case_id'],row['revision'],prepare_templates=name!='index'):coverage.update(action())
     coverage.pop('semantic_unavailable',None) if name=='semantic' else None
    except RuntimeError as exc:
     if name!='semantic' or str(exc)!='semantic_model_not_ready':raise
     coverage['semantic_scope']='语义模型尚未准备，文字语义部分未评估；其他能力独立执行。';coverage['semantic_unavailable']=True
    check(True)
    with db() as c:c.execute('UPDATE material_analysis_jobs SET phase=?,progress=?,coverage_json=?,updated=? WHERE id=?',((stages[n+1][0] if n+1<len(stages) else 'ready'),(n+1)*20,store.dumps(coverage),time.time(),ident))
   with db() as c:c.execute("UPDATE material_analysis_jobs SET status=?,error=?,updated=? WHERE id=? AND status='running'",('failed' if coverage.get('semantic_unavailable') else 'completed','semantic_model_not_ready' if coverage.get('semantic_unavailable') else None,time.time(),ident))
  except Exception as exc:
   code=str(exc) if str(exc) in ('semantic_model_not_ready','materials_changed','cancelled','service_stopped','caller_stopped','invalid_evidence_reference') else 'analysis_failed'
   if code=='analysis_failed':
    import logging
    logging.getLogger(__name__).exception('material_analysis_failed job=%s case=%s phase=%s',ident,row['case_id'],row['phase'])
   with db() as c:c.execute("UPDATE material_analysis_jobs SET status=?,error=?,coverage_json=?,updated=? WHERE id=? AND status='running'",('queued' if code in ('service_stopped','caller_stopped') else 'failed',code,store.dumps(coverage),time.time(),ident))

def run_sync(cid,check=lambda:None):
 ident=create(cid)
 for _ in range(1500):
  check();value=get(cid,ident)
  if value['status']=='completed':return value
  if value['status'] in ('failed','cancelled'):raise RuntimeError(value.get('error') or 'analysis_failed')
  if value['status']=='queued':work(ident,caller_check=check)
  else:time.sleep(.2)
 raise RuntimeError('analysis_not_ready')

def start_worker():
 global _worker
 store.install()
 if _worker:return
 stop=threading.Event()
 with db() as c:c.execute("UPDATE material_analysis_jobs SET status='queued' WHERE status='running'")
 def loop():
  while not stop.wait(.4):
   try:
    with db() as c:row=c.execute("SELECT id FROM material_analysis_jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
    if row:work(row[0],stop)
   except Exception:stop.wait(1)
 thread=threading.Thread(target=loop,daemon=True,name='material-analysis');_worker=(stop,thread);thread.start()
def stop_worker():
 global _worker
 if _worker:
  stop,thread=_worker;stop.set();thread.join(15)
  if thread.is_alive():raise RuntimeError('材料核查任务尚未停止')
  _worker=None
