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

def public(run):
 if not run:raise HTTPException(404,'调查不存在')
 from backend.s9.jobs import rules_key
 bound=json.loads(run.get('screen_json') or '{}').get('input_rules_key')
 with db() as c:current=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(run['case_id'],)).fetchone()
 stale=not current or current[0]!=run['material_revision'] or bool(bound and bound!=rules_key())
 return {k:run[k] for k in ('id','case_id','material_revision','status','model_calls','tool_calls','input_tokens','output_tokens','error_code','created_at','updated_at','parent_run_id')} | {'stale':stale,'final':json.loads(run['final_json']) if run.get('final_json') else None}

class InvestigationRequest(BaseModel):
 focus:str=Field(default='',max_length=500)
 evidence_ids:list[str]=Field(default_factory=list,max_length=20)

@router.post('/api/cases/{case_id}/runs',status_code=202)
def start(case_id:str,body:InvestigationRequest|None=None):
 body=body or InvestigationRequest()
 from backend.agent.graph import verify_id
 if any(not verify_id(case_id,eid,{}) for eid in body.evidence_ids):raise HTTPException(422,'指定证据无效或不属于本项目')
 try:rid=store.create(case_id,body.focus,body.evidence_ids)
 except LookupError:raise HTTPException(404,'项目不存在')
 except sqlite3.IntegrityError:raise HTTPException(409,'当前项目已有未结束的调查')
 submit(rid);return {'run_id':rid,'status':'queued'}

@router.get('/api/cases/{case_id}/runs/latest')
def latest(case_id:str):
 with db() as c:r=c.execute('SELECT id FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
 return public(store.run_row(r['id'])) if r else {'status':'none'}

@router.get('/api/runs/{run_id}')
def get(run_id:str):return public(store.run_row(run_id))

@router.get('/api/runs/{run_id}/tools/{request_key}')
def tool_receipt(run_id:str,request_key:str):
 with db() as c:
  row=c.execute('SELECT tool_name,args_json,result_json FROM agent_tool_receipts WHERE run_id=? AND request_key=?',(run_id,request_key)).fetchone()
 if not row:raise HTTPException(404,'工具记录不存在')
 return {'tool':row['tool_name'],'arguments':json.loads(row['args_json']) if row['args_json'] else {},'result':json.loads(row['result_json'])}

@router.post('/api/runs/{run_id}/resume',status_code=202)
def resume(run_id:str,body:Resume):
 row=store.run_row(run_id)
 if not row:raise HTTPException(404,'调查不存在')
 if row['status'] not in ('waiting_input','recoverable'):raise HTTPException(409,'当前状态不可恢复')
 try:store.check_run(run_id)
 except InterruptedError:
  store.update(run_id,status='partial',error_code='materials_changed');store.emit(run_id,'partial',{'reason':'materials_changed'})
  raise HTTPException(409,'材料版本已变化，请发起新调查')
 # Claim the run before submitting so duplicate clicks cannot enqueue it twice.
 with db() as c:
  changed=c.execute("UPDATE agent_runs SET status='queued' WHERE id=? AND status=?",(run_id,row['status'])).rowcount
  if not changed:raise HTTPException(409,'调查已在恢复')
 submit(run_id,resume={'note':body.note} if row['status']=='waiting_input' else None,recover=row['status']=='recoverable')
 return {'run_id':run_id,'status':'queued'}

@router.post('/api/runs/{run_id}/cancel')
def cancel(run_id:str):
 row=store.run_row(run_id)
 if not row:raise HTTPException(404,'调查不存在')
 if row['status'] in ('waiting_input','recoverable','queued'):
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
   with db() as c: rows=c.execute('SELECT seq,type,payload FROM agent_events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 100',(run_id,cursor)).fetchall()
   for row in rows:
    cursor=row['seq'];yield f"id: {cursor}\nevent: {row['type']}\ndata: {row['payload']}\n\n"
   run=store.run_row(run_id)
   if run['status'] in ('completed','partial','failed','cancelled','waiting_input','recoverable') and len(rows)<100:break
   await asyncio.sleep(1)
 return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
