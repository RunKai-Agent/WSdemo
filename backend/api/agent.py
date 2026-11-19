"""Investigation run API and resumable, cursor-based events."""
import asyncio,json,sqlite3
from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel,Field
from backend.db import db
from backend.agent import store
from backend.jobs.agent import submit

router=APIRouter()
class Resume(BaseModel):
 note:str=Field(default='',max_length=300)
 continue_budget:bool=False
 continuation_key:str=Field(default='',max_length=100)

def public(run,_attempt=0):
 if not run:raise HTTPException(404,'调查不存在')
 from backend.agent.presentation import snapshot
 investigation=snapshot(run);stale=investigation['stale']
 with db() as c:tasks=[json.loads(r[0]) for r in c.execute('SELECT payload_json FROM agent_task_queue WHERE run_id=? ORDER BY ordinal',(run['id'],))]
 active_tasks=[t for t in tasks if t.get('status')!='superseded']
 progress={**investigation['progress'],'waiting':sum(t['status']=='needs_materials' for t in active_tasks),'tasks':[{'id':t['id'],'statement':t['statement'],'status':t['status'],'reason':t.get('stop_reason','')} for t in active_tasks]}
 from backend.agent.user_result import build
 business=build(run,tasks if tasks else None)
 business.update(label='调查未启动' if run['status'] in ('failed','partial') and not run['model_calls'] and not run['tool_calls'] else investigation['label'],notice=investigation.get('notice',''));investigation['summary']=business['summary']
 label='调查未启动' if run['status'] in ('failed','partial') and not run['model_calls'] and not run['tool_calls'] else investigation['label']
 from backend.security import enabled
 legacy={k:run[k] for k in ('model_calls','tool_calls','input_tokens','output_tokens','error_code')} if not enabled() else {}
 result={k:run[k] for k in ('id','case_id','material_revision','status','created_at','updated_at','parent_run_id','cancel_requested')}
 final=json.loads(run['final_json']) if run.get('final_json') else {}
 final['user_result']=business
 if enabled():final={'user_result':business}
 with db() as c:
  fresh=c.execute('SELECT * FROM agent_runs WHERE id=?',(run['id'],)).fetchone()
  seq=c.execute('SELECT COALESCE(MAX(seq),0) FROM agent_events WHERE run_id=?',(run['id'],)).fetchone()[0]
  revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(run['case_id'],)).fetchone()
 keys=('status','screen_json','final_json','updated_at','cancel_requested','model_calls','tool_calls')
 if fresh and (any(fresh[k]!=run[k] for k in keys) or seq!=investigation['version'] or (revision[0] if revision else None)!=investigation.get('scope_revision')):
  if _attempt<2:return public(dict(fresh),_attempt+1)
  raise HTTPException(409,'调查状态正在更新，请稍后获取')
 return result | legacy | {'investigation':investigation,'stale':stale,'display_status':label,'progress':progress,'business':business,'final':final}


def status_view(run):
 if not run:raise HTTPException(404,'调查不存在')
 from backend.agent.presentation import snapshot
 from backend.tools.source_verification import session
 with session():state=snapshot(run)
 return {'id':state['run_id'],'status':state['status'],'stale':state['stale'],
         'investigation':state,'progress':state['progress'],
         'business':{'can_continue':state['can_continue'],'continuation_key':state['continuation_key']}}


class InvestigationRequest(BaseModel):
 focus:str=Field(default='',max_length=500)
 evidence_ids:list[str]=Field(default_factory=list,max_length=20)

@router.post('/api/cases/{case_id}/runs',status_code=202)
def start(case_id:str,body:InvestigationRequest|None=None):
 from backend.demo.service import guard as guard_demo
 guard_demo(case_id)
 body=body or InvestigationRequest()
 from backend.agent.graph import verify_id
 if any(not verify_id(case_id,eid,{}) for eid in body.evidence_ids):raise HTTPException(422,'指定证据无效或不属于本项目')
 with db() as c:
  previous=c.execute('SELECT * FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  current=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if previous and current and previous['material_revision']==current[0] and previous['status'] in ('failed','cancelled','recoverable'):
   old=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='investigation_request' ORDER BY seq DESC LIMIT 1",(previous['id'],)).fetchone()
   focus=json.loads(old[0]) if old else {}
   from backend.agent.user_result import effective_error
   error=effective_error(dict(previous))
   if error=='context_limit' and focus.get('focus','')==body.focus:
    raise HTTPException(409,'请继续当前调查，系统将重新整理证据并保留已有进度。')
   if error in ('context_limit','context_budget'):
    if not body.focus.strip() or focus.get('focus','')==body.focus:raise HTTPException(409,'单次材料内容过长，请调整指定调查疑点以缩小范围后重新调查。')
    store.update(previous['id'],status='cancelled');store.emit(previous['id'],'scope_adjusted',{'reason':'用户指定新的调查范围，原结果与用量保留'})
   elif focus.get('focus','')==body.focus:raise HTTPException(409,'当前材料已有未完成的深度调查，请继续当前任务，保留原进度。')
 try:rid=store.create(case_id,body.focus,body.evidence_ids)
 except LookupError:raise HTTPException(404,'项目不存在')
 except sqlite3.IntegrityError:raise HTTPException(409,'当前项目已有未结束的调查')
 submit(rid);return {'run_id':rid,'status':'queued'}

@router.get('/api/cases/{case_id}/runs/latest')
def latest(case_id:str,summary_only:bool=False):
 with db() as c:r=c.execute('SELECT id FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
 if not r:return {'status':'none'}
 run=store.run_row(r['id'])
 return status_view(run) if summary_only else public(run)

@router.get('/api/runs/{run_id}')
def get(run_id:str,summary_only:bool=False):
 run=store.run_row(run_id)
 return status_view(run) if summary_only else public(run)

@router.get('/api/runs/{run_id}/tools/{request_key}')
def tool_receipt(run_id:str,request_key:str):
 with db() as c:
  row=c.execute('SELECT tool_name,args_json,result_json FROM agent_tool_receipts WHERE run_id=? AND request_key=?',(run_id,request_key)).fetchone()
 if not row:raise HTTPException(404,'工具记录不存在')
 return {'tool':row['tool_name'],'arguments':json.loads(row['args_json']) if row['args_json'] else {},'result':json.loads(row['result_json'])}

@router.get('/api/runs/{run_id}/models/{request_key}')
def model_receipt(run_id:str,request_key:str):
 with db() as c:r=c.execute('SELECT phase,model,context_json,instruction,response_json,error_code,input_tokens,output_tokens FROM agent_model_receipts WHERE run_id=? AND request_key=?',(run_id,request_key)).fetchone()
 if not r:raise HTTPException(404,'模型请求记录不存在')
 return {'phase':r['phase'],'model':r['model'],'context':json.loads(r['context_json']),'instruction':r['instruction'],'response':json.loads(r['response_json']) if r['response_json'] else None,'error_code':r['error_code'],'input_tokens':r['input_tokens'],'output_tokens':r['output_tokens']}

@router.post('/api/runs/{run_id}/resume',status_code=202)
def resume(run_id:str,body:Resume):
 row=store.run_row(run_id)
 if not row:raise HTTPException(404,'调查不存在')
 from backend.agent.presentation import snapshot
 state=snapshot(row)
 resumable=row['status'] in ('waiting_input','recoverable','failed','cancelled') or state.get('needs_recovery') or row['status']=='completed' and state['stale'] or row['status']=='partial' and row['error_code'] in ('materials_changed','rules_changed','investigation_limit')
 if not resumable:raise HTTPException(409,'当前状态不可恢复')
 from backend.agent.user_result import effective_error
 if effective_error(row)=='context_budget':raise HTTPException(409,'单次材料内容过长，不能直接重复同一请求。请调整指定调查疑点后重新调查。')
 if row['status']=='completed' and state['stale']:
  with db() as c:old=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='investigation_request' ORDER BY seq DESC LIMIT 1",(run_id,)).fetchone()
  focus=json.loads(old[0]) if old else {};rid=store.create(row['case_id'],focus.get('focus',''))
  submit(rid);return {'run_id':rid,'status':'queued','previous_run_id':run_id}
 try:store.check_run(run_id,ignore_cancel=row['status']=='cancelled')
 except InterruptedError:
  with db() as c:request=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='investigation_request' ORDER BY seq DESC LIMIT 1",(run_id,)).fetchone()
  focus=json.loads(request[0]) if request else {}
  store.update(run_id,status='failed',error_code='materials_changed')
  from backend.agent.graph import verify_id
  refs=[eid for eid in focus.get('evidence_ids',[]) if verify_id(row['case_id'],eid,{})]
  rid=store.create(row['case_id'],focus.get('focus',''),refs)
  if body.note and focus.get('focus'):store.emit(rid,'investigation_request',{'focus':focus['focus']+'；补充核查说明：'+body.note,'evidence_ids':refs})
  submit(rid)
  return {'run_id':rid,'status':'queued','previous_run_id':run_id}
 # Claim the run before submitting so duplicate clicks cannot enqueue it twice.
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  from backend.agent.user_result import effective_error,continuation_key
  if effective_error(row)=='investigation_limit':
   if not body.continue_budget or body.continuation_key!=continuation_key(row):raise HTTPException(409,'请确认继续未完成核查。')
   from backend.agent.budget import extend
   if not extend(c,run_id,body.continuation_key):raise HTTPException(409,'该次继续请求已处理，请刷新。')
  if c.execute("SELECT 1 FROM agent_runs WHERE case_id=? AND id<>? AND status IN ('queued','running','waiting_input','recoverable')",(row['case_id'],run_id)).fetchone():raise HTTPException(409,'当前项目已有其他未结束的调查')
  changed=c.execute("UPDATE agent_runs SET status='queued',error_code=NULL,cancel_requested=0 WHERE id=? AND status=?",(run_id,row['status'])).rowcount
  if not changed:raise HTTPException(409,'调查已在恢复')
 submit(run_id,resume={'note':body.note} if row['status'] in ('waiting_input','cancelled') else None,recover=row['status'] in ('recoverable','failed','cancelled','partial','completed'))
 return {'run_id':run_id,'status':'queued'}

@router.post('/api/runs/{run_id}/cancel')
def cancel(run_id:str):
 row=store.run_row(run_id)
 if not row:raise HTTPException(404,'调查不存在')
 if row['status'] in ('waiting_input','recoverable','queued'):
  from backend.agent.user_result import save_partial
  save_partial(run_id,'cancelled','cancelled')
  store.update(run_id,status='cancelled',cancel_requested=1);store.emit(run_id,'cancelled',{'reason':'user'})
 elif row['status']=='running':store.update(run_id,cancel_requested=1)
 else:raise HTTPException(409,'调查已结束')
 return {'status':'cancel_requested'}

@router.get('/api/runs/{run_id}/events')
async def events(run_id:str,request:Request):
 if not store.run_row(run_id):raise HTTPException(404,'调查不存在')
 raw=request.headers.get('last-event-id','0')
 try:after=max(0,int(raw))
 except ValueError:raise HTTPException(400,'事件游标无效')
 async def stream():
  cursor=after
  while not await request.is_disconnected():
   from backend.security import enabled,session
   secured=enabled()
   if secured and not session(request):break
   run=store.run_row(run_id)
   if not run:break
   with db() as c:rows=c.execute('SELECT seq,type,payload FROM agent_events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 100',(run_id,cursor)).fetchall()
   progress_snapshot=None
   visible={'status','task_started','task_completed','waiting_input','resumed','completed','failed','cancelled','recoverable','screen','partial'}
   for row in rows:
    cursor=row['seq']
    if secured and row['type'] not in visible and row['type'] not in ('model_request','tool_result','tool_cached'):continue
    payload=json.loads(row['payload'])
    if secured:
     allowed={'completed','total','material_revision','investigation_count','general_count','candidate_count'}
     payload={k:v for k,v in payload.items() if k in allowed}
     from backend.agent.user_result import LABELS
     payload['label']=LABELS.get(run['status'],'状态暂不可用')
    event_type=row['type']
    if secured and event_type in ('model_request','tool_result','tool_cached'):
     from backend.agent.presentation import snapshot
     if progress_snapshot is None:progress_snapshot=snapshot(run,include_conclusions=False)
     payload={'phase':progress_snapshot['phase'],'label':progress_snapshot['label']};event_type='progress'
    yield f"id: {cursor}\nevent: {event_type}\ndata: {json.dumps(payload,ensure_ascii=False)}\n\n"
   if run['status'] in ('completed','partial','failed','cancelled','waiting_input','recoverable') and len(rows)<100:break
   await asyncio.sleep(1)
 return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
