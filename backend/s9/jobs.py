"""Revision-bound screening jobs; one compute worker, transactional publication."""
import hashlib,itertools,json,sqlite3,threading,time,uuid
from backend.db import db
from backend.s9 import checkpoints as cp
from backend.s9.control import controlled,check
from backend.s9.payloads import dumps_snapshot,loads_snapshot

# Allow bounded JSON/checkpoint writes on a small cloud CPU; cooperative
# cancellation/heartbeats still run every 50/500 ms and tokens fence late writes.
LEASE_SECONDS=30
_compute_lock=threading.RLock()
_worker=None


def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def rules_key():
 from backend.tools.text_sources import VERSION as normalization
 from backend.tools.text_fingerprints import VERSION as fingerprints
 from backend.tools.text_catalog import VERSION as exact
 from backend.tools.pricing import rule_config
 from backend.tools.participation import THRESHOLD
 from backend.tools.assessment_contract import VERSION as business_version
 from backend.tools.history_patterns import VERSION as history_version
 from backend.tools.s8_identity import VERSION as identity_version
 from backend.ingestion.file_metadata import METADATA_VERSION
 return digest([business_version,history_version,identity_version,METADATA_VERSION,'s9-jobs-v10-doc-author-codepage',normalization,fingerprints,exact,rule_config(),str(THRESHOLD)])

def snapshot(c,case_id):
 if not c.execute('SELECT 1 FROM cases WHERE id=? AND NOT EXISTS (SELECT 1 FROM deleted_cases WHERE case_id=?)',(case_id,case_id)).fetchone():raise LookupError('项目不存在')
 from backend.ingestion.lot_scope import project_scope
 scope=project_scope(c,case_id)
 revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()[0]
 files=[]
 for row in c.execute('''SELECT f.id,f.sha,f.kind,f.name,m.role,m.bidder_id,m.version,p.parser_version,
 (SELECT lot_id FROM s8_document_lots l WHERE l.case_id=f.case_id AND l.file_id=f.id ORDER BY id DESC LIMIT 1) AS lot_id
 FROM files f JOIN document_metadata m ON m.file_id=f.id LEFT JOIN document_parses p ON p.file_id=f.id WHERE f.case_id=? ORDER BY f.id''',(case_id,)).fetchall():
  item=dict(row);item['lot_id']=item['lot_id'] or (scope['lot_id'] if scope['mode']=='single' and item['role'] in ('bid','quote') else '')
  files.append(item)
 return {'case_id':case_id,'revision':revision,'rules':rules_key(),'scope':scope,'files':files}

def create(case_id):
 from backend.demo.service import guard as guard_demo
 guard_demo(case_id)
 with db() as c:
  c.execute('PRAGMA busy_timeout=250')
  c.execute('BEGIN IMMEDIATE');snap=snapshot(c,case_id);key=digest(snap)
  old=c.execute("SELECT id,input_key,status FROM s9_jobs WHERE case_id=? AND status IN ('queued','running','paused')",(case_id,)).fetchone()
  # The material stage belongs to the existing screen. Repeated starts with
  # identical inputs join it instead of queueing behind its own compute lock.
  from backend.material_analysis import jobs as materials
  if materials.enabled():
   done=c.execute("SELECT id FROM s9_jobs WHERE case_id=? AND input_key=? AND status='completed' ORDER BY rowid DESC LIMIT 1",(case_id,key)).fetchone()
   if done and c.execute("SELECT 1 FROM sqlite_master WHERE name='material_analysis_jobs'").fetchone():
    pending=c.execute("SELECT manifest_json FROM material_analysis_jobs WHERE case_id=? AND status IN ('queued','running') ORDER BY created DESC LIMIT 1",(case_id,)).fetchone()
    manifest=json.loads(pending[0]) if pending else {}
    if pending and all(manifest.get(k)==v for k,v in snap.items()) and (not old or old['status']=='queued'):
     if old:c.execute("UPDATE s9_jobs SET status='cancelled',error='duplicate_inflight',cancel_requested=1,lease_token=NULL,lease_until=NULL WHERE id=?",(old['id'],))
     return done['id']
  if old:
   if old['input_key']==key:return old['id']
   c.execute("UPDATE s9_jobs SET status='failed',error='materials_changed',lease_token=NULL,lease_until=NULL WHERE id=?",(old['id'],))
  job=uuid.uuid4().hex;now=time.time()
  c.execute('INSERT INTO s9_jobs(id,case_id,material_revision,input_key,status,total_batches,created_at,updated_at,rules_key,manifest_json) VALUES(?,?,?,?,?,?,?,?,?,?)',(job,case_id,snap['revision'],key,'queued',1,now,now,snap['rules'],json.dumps(snap,ensure_ascii=False)))
  c.execute('INSERT INTO s9_batches(job_id,batch_no,input_json) VALUES(?,0,?)',(job,json.dumps({'kind':'plan'})))
 wake();return job

def get(case_id,job_id,include_result=False):
 with db() as c:
  row=c.execute('SELECT * FROM s9_jobs WHERE id=? AND case_id=?',(job_id,case_id)).fetchone()
  if not row:raise LookupError('初筛任务不存在')
  if row['error']=='duplicate_inflight':
   joined=c.execute("SELECT * FROM s9_jobs WHERE case_id=? AND input_key=? AND status='completed' ORDER BY rowid DESC LIMIT 1",(case_id,row['input_key'])).fetchone()
   if joined:row=joined
  current=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  result={k:row[k] for k in ('id','case_id','material_revision','status','total_batches','completed_batches','error','created_at','updated_at')}
  from backend.s9.results import describe
  state={'queued':'partial' if row['completed_batches'] else 'not_executed','running':'running','failed':'failed','cancelled':'partial','paused':'partial','completed':'completed_empty'}[row['status']]
  provisional={'tool':'screen','status':'partial','inputs':{},'findings_candidates':[]}
  result['contract']=describe(provisional,revision=row['material_revision'],progress={'processed_batches':row['completed_batches'],'total_batches':row['total_batches']},lifecycle=state)
  if row['status']=='completed' and row['result_json']:
   from backend.s9.results import summary
   envelope=json.loads(row['result_json'])
   if envelope.get('snapshot_encoding') and not include_result and envelope.get('result_summary'):
    result['contract'].update(envelope['result_summary'])
   else:
    value=loads_snapshot(row['result_json']);groups=value.get('results',[]);states=[summary(g) for g in groups]
    complete=all(s['candidate_count'] is not None for s in states)
    count=len(value.get('text_content_groups',[]))+sum(summary(g)['candidate_count'] for g in groups if g.get('tool')!='compare_documents') if complete else None
    result['contract'].update(state=('completed_candidates' if count else 'completed_empty') if complete else 'partial',candidate_count=count)
  result['stale']=not current or current[0]!=row['material_revision'] or row['rules_key']!=rules_key()
  from backend.s9.results import LABELS
  result['contract']['label']=LABELS[result['contract']['state']]
  if result['stale']:result['contract'].update(state='partial',label=LABELS['partial'],candidate_count=None)
  result['result_available']=row['status']=='completed' and not result['stale']
  if row['status']=='queued' and c.execute("SELECT 1 FROM sqlite_master WHERE name='material_analysis_jobs'").fetchone() and c.execute("SELECT 1 FROM material_analysis_jobs WHERE status='running' LIMIT 1").fetchone():result['queue_reason']='正在完成上一轮材料检查，本任务等待共用计算资源。'
  if include_result and row['result_json']:result['result']=value if row['status']=='completed' else loads_snapshot(row['result_json'])
  return result

def latest(case_id):
 with db() as c:
  row=c.execute('SELECT id FROM s9_jobs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
 return get(case_id,row['id']) if row else None

def cancel(case_id,job_id):
 get(case_id,job_id)
 with db() as c:cp.cancel(c,job_id,terminal=True)
 wake();return get(case_id,job_id)

def resume(case_id,job_id):
 row=get(case_id,job_id)
 if row['stale']:raise ValueError('材料或规则已变化，请重新初筛')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  existing=c.execute("SELECT id FROM s9_jobs WHERE case_id=? AND id<>? AND status IN ('queued','running','paused')",(case_id,job_id)).fetchone()
  if existing:raise ValueError('已有活动初筛任务')
  current=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  bound=c.execute('SELECT material_revision,rules_key FROM s9_jobs WHERE id=?',(job_id,)).fetchone()
  if not current or current[0]!=bound['material_revision'] or bound['rules_key']!=rules_key():raise ValueError('材料或规则已变化，请重新初筛')
  if row['status'] in ('cancelled','paused','failed'):
   c.execute("UPDATE s9_jobs SET status='queued',cancel_requested=0,error=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE id=? AND status IN ('cancelled','paused','failed')",(time.time(),job_id))
 wake();return get(case_id,job_id)

class Stopping(Exception):pass

class Guard:
 def __init__(self,job,token,stop=None):self.job=job;self.token=token;self.stop=stop;self.checked=0;self.beat=0
 def __call__(self,force=False):
  now=time.monotonic()
  if not force and now-self.checked<.05:return
  self.checked=now
  if self.stop and self.stop.is_set():raise Stopping()
  with db() as c:
   row=c.execute('SELECT j.*,r.revision FROM s9_jobs j JOIN case_revisions r ON r.case_id=j.case_id WHERE j.id=?',(self.job,)).fetchone()
   if not row or row['revision']!=row['material_revision'] or row['rules_key']!=rules_key():raise cp.StaleRevision(self.job)
   if row['status']!='running' or row['lease_token']!=self.token or row['cancel_requested']:raise cp.LeaseLost(self.job)
   if now-self.beat>=.5:cp.heartbeat(c,self.job,self.token,lease_seconds=LEASE_SECONDS);self.beat=now

def check_transaction(c,job,token,lightweight=False):
 now=time.time()
 row=c.execute("SELECT * FROM s9_jobs WHERE id=? AND status='running' AND lease_token=? AND lease_until>=? AND cancel_requested=0",(job,token,now)).fetchone()
 if not row:raise cp.LeaseLost(job)
 if lightweight:
  revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(row['case_id'],)).fetchone()
  if not revision or revision[0]!=row['material_revision'] or row['rules_key']!=rules_key():raise cp.StaleRevision(job)
  return row,None
 snap=snapshot(c,row['case_id'])
 if snap['revision']!=row['material_revision'] or digest(snap)!=row['input_key'] or snap['rules']!=row['rules_key']:raise cp.StaleRevision(job)
 return row,snap

def plan(job,token):
 with db() as c:
  c.execute('BEGIN IMMEDIATE');row,snap=check_transaction(c,job,token)
  bids=[f for f in snap['files'] if f['role']=='bid' and f['bidder_id']]
  templates=[f for f in snap['files'] if f['role']=='tender_template']
  batches=[]
  if len(bids)<2:batches.append({'kind':'missing_text'})
  for a,b in itertools.combinations(bids,2):
   if a['bidder_id']==b['bidder_id']:continue
   dependency=digest(['text-pair-v1',snap['rules'],a,b,templates])
   batches.append({'kind':'text','a':a['id'],'b':b['id'],'templates':[f['id'] for f in templates],'dependency':dependency,'comparable':bool(a['lot_id'] and a['lot_id']==b['lot_id'])})
  batches.append({'kind':'assemble'})
  c.execute('UPDATE s9_jobs SET total_batches=? WHERE id=?',(len(batches)+1,job))
  inserts=[];reused=0
  for n,value in enumerate(batches):
   cached=c.execute('SELECT result_json FROM s9_pair_results WHERE dependency_key=?',(value['dependency'],)).fetchone() if value.get('dependency') and value.get('comparable') else None
   if cached:
    result=json.loads(cached[0]);result['material_revision']=row['material_revision'];result.get('metrics',{}).pop('index_cache_hits',None)
    inserts.append((job,n+1,json.dumps(value),'done',json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':')),json.dumps(cp.batch_summary(result),ensure_ascii=False)));reused+=1
   else:inserts.append((job,n+1,json.dumps(value),'queued',None,None))
  c.executemany('INSERT INTO s9_batches(job_id,batch_no,input_json,status,result_json,summary_json) VALUES(?,?,?,?,?,?)',inserts)
  c.execute('UPDATE s9_jobs SET completed_batches=completed_batches+? WHERE id=?',(reused,job))
  cp.finish_batch(c,job,token,0,{'planned':len(batches)},row['material_revision'],auto_complete=False)

def execute_text(case_id,revision,batch):
 from backend.tools.contracts import ToolResult
 if batch['kind']=='missing_text':return ToolResult(status='needs_input',tool='compare_documents',material_revision=revision,warnings=['至少需要两份绑定投标人的投标文件']).model_dump()
 if not batch['comparable']:return ToolResult(status='needs_input',tool='compare_documents',material_revision=revision,inputs={'a':batch['a'],'b':batch['b']},warnings=['材料标段未确认或不一致，未进行跨材料比较']).model_dump()
 with db() as c:cached=c.execute('SELECT result_json FROM s9_pair_results WHERE dependency_key=?',(batch['dependency'],)).fetchone()
 if cached:
  result=json.loads(cached[0]);result['material_revision']=revision;result.get('metrics',{}).pop('index_cache_hits',None);return result
 from backend.tools import service
 ids={batch['a'],batch['b'],*batch['templates']};got,docs=service.load_case(case_id,ids)
 if got!=revision:raise cp.StaleRevision(case_id)
 files={d['id']:d for d in docs};templates=[b for d in docs if d['role']=='tender_template' for b in d['blocks']]
 result=service.compare_documents(files[batch['a']]['blocks'],files[batch['b']]['blocks'],templates,revision)
 result.inputs={'a':batch['a'],'b':batch['b']};result.metrics.pop('index_cache_hits',None);return result.model_dump()

def publish(job,token,number,result):
 # Verify source hashes before publication, with one hash read per file.
 from backend.agent.graph import verify_id
 hashes={}
 from backend.tools.source_verification import session as verification_session
 with verification_session():
  for group in result['results']:
   valid=True
   for eid in group.get('evidence_ids',[]):
    check()
    if not verify_id(result['case_id'],eid,hashes):valid=False;break
   if not valid:
    group.update(status='error',metrics={},findings_candidates=[],exclusions=[],evidence_ids=[],evidence_summaries=[],coverage={'complete':False,'source_validation_failed':True})
    group.setdefault('warnings',[]).append('原件或来源校验失败，本组候选未被采用，请核对材料后重跑')
 from backend.db.reviews import insert_snapshot,prepare_snapshot
 with db() as c:
  c.execute('BEGIN IMMEDIATE');row,_=check_transaction(c,job,token)
  cp.finish_batch(c,job,token,number,{'assembled':True},row['material_revision'],auto_complete=False)
 # All publication writes are fenced in a fresh single transaction; a crash
 # after the assembled checkpoint can safely repeat publication on recovery.
 # Preparing source maps can take longer than a heartbeat; do it before
 # taking the publication write lock, then fence the immutable inputs again.
 from backend.s9.results import finish
 finish(result,json.loads(row['manifest_json'] or '{}'),{'processed_batches':row['total_batches'],'total_batches':row['total_batches']})
 with db() as preparation:prepared_findings=prepare_snapshot(preparation,result)
 payload=dumps_snapshot(result)
 with db() as c:
  c.execute('BEGIN IMMEDIATE');row,_=check_transaction(c,job,token)
  lookup={(json.loads(b['input_json']).get('a'),json.loads(b['input_json']).get('b')):b['batch_no'] for b in c.execute("SELECT batch_no,input_json FROM s9_batches WHERE job_id=? AND json_extract(input_json,'$.kind') IN ('text','missing_text')",(job,))}
  for group in result['results']:
   if group['tool']=='compare_documents':
    pair=(group.get('inputs',{}).get('a'),group.get('inputs',{}).get('b'))
    if pair in lookup:c.execute('UPDATE s9_batches SET summary_json=? WHERE job_id=? AND batch_no=?',(json.dumps(cp.batch_summary(group),ensure_ascii=False),job,lookup[pair]))
  if not c.execute('SELECT 1 FROM s9_publications WHERE job_id=?',(job,)).fetchone():
   screen_id=uuid.uuid4().hex;insert_snapshot(c,result,prepared=prepared_findings)
   c.execute('INSERT INTO screen_runs(id,case_id,material_revision,result_json,snapshot_key) VALUES(?,?,?,?,?)',(screen_id,row['case_id'],row['material_revision'],payload,result['snapshot_key']))
   c.execute('INSERT INTO s9_publications VALUES(?,?)',(job,screen_id))
  c.execute("UPDATE s9_jobs SET status='completed',result_json=?,lease_token=NULL,lease_until=NULL,error=NULL,updated_at=? WHERE id=?",(payload,time.time(),job))

def work(job,stop=None,max_batches=None):
 """Claim and execute in the calling compute thread. max_batches is a test hook."""
 with _compute_lock:
  with db() as c:token=cp.claim(c,job,lease_seconds=LEASE_SECONDS)
  if not token:return False
  guard=Guard(job,token,stop);count=0
  try:
   with controlled(guard), __import__('backend.tools.text_session',fromlist=['session']).session():
    while True:
     guard(True)
     with db() as c:
      row=c.execute('SELECT * FROM s9_jobs WHERE id=?',(job,)).fetchone();item=cp.next_batch(c,job,token)
      # Final checkpoint may have committed just before a process interruption.
      if item is None:
       last=c.execute("SELECT batch_no FROM s9_batches WHERE job_id=? AND json_extract(input_json,'$.kind')='assemble'",(job,)).fetchone()
       item=(last[0],{'kind':'assemble'}) if last else None
     if not item:raise ValueError('missing_batch')
     number,batch=item
     if batch['kind']=='plan':plan(job,token)
     elif batch['kind']=='assemble':
      from backend.tools.service import assemble_screen
      with db() as c:rows=c.execute("SELECT result_json FROM s9_batches WHERE job_id=? AND status='done' AND json_extract(input_json,'$.kind') IN ('text','missing_text') ORDER BY batch_no",(job,)).fetchall()
      result=assemble_screen(row['case_id'],[json.loads(r[0]) for r in rows]);del rows;
      from backend.s9.payloads import closure
      with db() as objects_db:closure(objects_db,result)
      guard(True);publish(job,token,number,result)
      from backend.material_analysis import jobs as materials
      if materials.enabled():materials.create(row['case_id'])
      return True
     else:
      result=execute_text(row['case_id'],row['material_revision'],batch);guard(True)
      with db() as c:
       c.execute('BEGIN IMMEDIATE');check_transaction(c,job,token,lightweight=True)
       from backend.s9.payloads import pack_group
       pack_group(c,result)
       if batch.get('dependency'):c.execute('INSERT OR IGNORE INTO s9_pair_results VALUES(?,?,?)',(batch['dependency'],json.dumps(result,ensure_ascii=False),time.time()))
       cp.finish_batch(c,job,token,number,result,row['material_revision'],auto_complete=False)
     count+=1
     if max_batches is not None and count>=max_batches:raise Stopping()
  except (Stopping,sqlite3.OperationalError):
   with db() as c:c.execute("UPDATE s9_jobs SET status='queued',lease_token=NULL,lease_until=NULL WHERE id=? AND lease_token=?",(job,token))
  except cp.LeaseLost:pass
  except Exception as exc:
   code='materials_changed' if isinstance(exc,cp.StaleRevision) else 'invalid_evidence_reference' if str(exc)=='invalid_evidence_reference' else 'execution_failed'
   with db() as c:c.execute("UPDATE s9_jobs SET status='failed',error=?,lease_token=NULL,lease_until=NULL WHERE id=? AND lease_token=?",(code,job,token))
  return True

def run_sync(case_id):
 job=create(case_id)
 while True:
  row=get(case_id,job,include_result=True)
  if row['status']=='completed' and not row['stale']:return row['result']
  if row['status'] in ('failed','cancelled','paused') or row['stale']:raise InterruptedError(row['error'] or row['status'])
  if not work(job):time.sleep(.05)

class Worker:
 def __init__(self):self.stop_event=threading.Event();self.wake_event=threading.Event();self.thread=threading.Thread(target=self.loop,name='s9-screen',daemon=True)
 def start(self):self.thread.start()
 def stop(self):
  self.stop_event.set();self.wake_event.set();self.thread.join(10)
  if self.thread.is_alive():raise RuntimeError('screen worker did not stop')
 def loop(self):
  while not self.stop_event.is_set():
   try:
    with db() as c:row=c.execute("SELECT id FROM s9_jobs WHERE status='queued' OR (status='running' AND lease_until<?) ORDER BY created_at LIMIT 1",(time.time(),)).fetchone()
    if row:work(row[0],self.stop_event);continue
   except sqlite3.OperationalError:pass
   self.wake_event.wait(.25);self.wake_event.clear()

def wake():
 if _worker:_worker.wake_event.set()

def start_worker():
 global _worker
 if _worker is None:_worker=Worker();_worker.start()

def stop_worker():
 global _worker
 if _worker:_worker.stop();_worker=None


def groups_progress(case_id,job_id,offset=0,limit=50):
 if offset<0 or not 1<=limit<=100:raise ValueError('分页范围无效')
 state=get(case_id,job_id)
 from backend.s9.results import describe
 with db() as c:
  row=c.execute('SELECT manifest_json FROM s9_jobs WHERE id=? AND case_id=?',(job_id,case_id)).fetchone();manifest=json.loads(row[0] or '{}')
  first=c.execute("SELECT MIN(batch_no) FROM s9_batches WHERE job_id=? AND status='queued'",(job_id,)).fetchone()[0]
  rows=c.execute("SELECT batch_no,input_json,status,summary_json FROM s9_batches WHERE job_id=? AND json_extract(input_json,'$.kind') IN ('text','missing_text') ORDER BY batch_no LIMIT ? OFFSET ?",(job_id,limit+1,offset)).fetchall()
 items=[]
 for batch in rows[:limit]:
  value=json.loads(batch['input_json']);group=json.loads(batch['summary_json']) if batch['summary_json'] else {'tool':'compare_documents','inputs':{k:value[k] for k in ('a','b') if k in value},'status':'partial','_progress_stub':True}
  lifecycle=None
  if batch['status']!='done':lifecycle='failed' if state['status']=='failed' else 'partial' if state['status'] in ('cancelled','paused') else 'running' if state['status']=='running' and batch['batch_no']==first else 'not_executed'
  elif not batch['summary_json']:lifecycle='legacy'
  contract=describe(group,manifest.get('files',[]),state['material_revision'],{'processed_batches':int(batch['status']=='done'),'total_batches':1},lifecycle)
  if state['stale']:contract.update(state='partial',label='材料或规则已变化',candidate_count=None)
  items.append({'batch_no':batch['batch_no'],'contract':contract})
 return {'items':items,'next_offset':offset+limit if len(rows)>limit else None,'stale':state['stale']}
