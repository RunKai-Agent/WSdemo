"""Isolated authenticated acceptance host; never production files or model calls."""
import os,json,sqlite3,shutil,hashlib
from pathlib import Path
os.environ['BIAOZHENG_TESTING']='1'
os.environ['BIAOZHENG_FORCE_AUTH']='1'
port=int(os.environ.get('OVERVIEW_TEST_PORT','18825'))
os.environ['BIAOZHENG_PUBLIC_ORIGIN']=f'http://127.0.0.1:{port}'
os.environ['BIAOZHENG_ALLOW_HTTP_LOCAL']='1'
root=Path(os.environ['OVERVIEW_TEST_ROOT']);root.mkdir(exist_ok=True);data=root/'data';data.mkdir(exist_ok=True)
source=os.environ.get('OVERVIEW_BASELINE_ROOT')
if source and not (data/'cases.db').exists():
 src=Path(source);a=sqlite3.connect('file:'+str(src/'data/cases.db')+'?mode=ro',uri=True);b=sqlite3.connect(data/'cases.db');a.backup(b);b.close()
 for fid,sha in a.execute('SELECT id,sha FROM files'):
  p=src/'data'/fid
  if p.is_file():
   assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
   shutil.copy2(p,data/fid)
 a.close()
import uvicorn
from backend.main import app
from backend.db import database
import backend.api.routes as routes
import backend.tools.service as tools
import backend.ingestion.lot_scope as lots
import backend.agent.graph as graph
from backend.agent.store import initialize_agent
from backend.security import password_hash

database.DATA_DIR=data;database.DB_PATH=data/'cases.db';routes.ROOT=root;tools.ROOT=root;lots.ROOT=root;graph.DATA_DIR=data
(root/'frontend').mkdir(exist_ok=True)
if not (root/'frontend/dist').exists():(root/'frontend/dist').symlink_to(Path(__file__).resolve().parent.parent/'frontend/dist')
def forbid(*args,**kwargs):raise AssertionError('Acceptance must not call a model')
graph.call_json=forbid
import backend.agent.model as agent_model
agent_model.call_json=forbid
database.initialize();initialize_agent()
p=data/'demo-auth.json';p.write_text(json.dumps({'username':'acceptance','password_hash':password_hash('acceptance-password-123'),'generation':'acceptance-only'}));p.chmod(0o600)
from backend.demo import service as demo
original_step=demo.process_once
def controlled_step():return False if (root/'pause-demo').exists() else original_step()
demo.process_once=controlled_step
from backend.agent import store
from fastapi import Request
@app.post('/api/acceptance/run')
async def fixture(request:Request):
 body=await request.json();cid=body['case_id'];mode=body['mode']
 from backend.tools.service import screen_case
 screen_case(cid)
 with database.db() as c:
  c.execute("UPDATE agent_runs SET status='failed' WHERE case_id=?",(cid,))
  refs=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE case_id=? LIMIT 1',(cid,))]
 rid=store.create(cid)
 tasks=[{'id':'acceptance-fact','status':'supported','scope':'uploaded_record_fact','statement':'核对合成材料中的计划工期','stop_reason':'合成原文明示计划工期为90日历天，仅核实该字段。','support':refs,'counterevidence':refs,'unresolved':[]},{'id':'acceptance-gap','status':'needs_materials','statement':'核对付款方','stop_reason':'现有合成记录未列出付款方字段。','support':[],'counterevidence':[],'unresolved':['补充注明付款方的对应材料']}]
 if mode=='empty':tasks=[]
 status={'completed':'completed','partial':'cancelled','limit':'recoverable','legacy_limit':'recoverable','running':'running','failed':'failed','empty':'failed'}[mode]
 store.save_tasks(rid,tasks)
 store.update(rid,status=status,error_code='investigation_limit' if mode=='limit' else None,final_json=json.dumps({'hypotheses':tasks,'claims':[],'missing':['补充注明付款方的对应材料']}))
 if mode=='legacy_limit':
  store.update(rid,status='recoverable',error_code='execution_failed',screen_json=json.dumps({'agent_engine_version':'agent-queue-v3'}))
  with database.db() as c:c.execute('UPDATE agent_runs SET model_calls=6,input_tokens=85478,output_tokens=1064 WHERE id=?',(rid,))
  store.emit(rid,'recoverable',{'reason':'execution_failed','error_type':'BudgetStop'})
 if mode=='limit':
  from backend.agent import budget
  for _ in range(20):budget.settle(budget.reserve(rid,10),{'input_tokens':10,'output_tokens':1})
 return {'run_id':rid,'source_count':len(refs)}
# The UI recovery test validates API claims without invoking a paid model.
import backend.api.agent as agent_api
agent_api.submit=lambda *args,**kwargs:None
@app.post('/api/acceptance/closure')
async def closure_fixture(request:Request):
 body=await request.json();cid=body['case_id'];mode=body['mode']
 from backend.tools.service import screen_case
 from backend.agent.graph import ENGINE_VERSION
 screen=screen_case(cid)
 if mode=='none':return {'status':'ready'}
 rid=body.get('run_id') or store.create(cid);screen['agent_engine_version']='agent-queue-v3' if mode=='old_completed' else ENGINE_VERSION
 with database.db() as c:refs=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE case_id=? LIMIT 1',(cid,))]
 done=mode in ('completed','old_completed','publishing')
 task={'id':'closure-request','task_kind':'request','status':'explained' if done else 'pending','statement':'核对上传说明中的付款方名称','stop_reason':'上传说明已记载付款方名称为合成甲公司，缺项已有合理解释。','support':refs if done else [],'counterevidence':[],'unresolved':[] if done else ['核对付款方名称'],'scope':'uploaded_record_fact','risk':{'decision':'insufficient'}}
 store.save_tasks(rid,[task]);status='completed' if mode in ('completed','old_completed') else 'recoverable' if mode=='quota' else 'cancelled' if mode=='cancelled' else 'failed' if mode=='failed' else 'running'
 final={'hypotheses':[task],'result_published':mode in ('completed','old_completed'),'investigation_status':status,'basis':'investigation','counterchecked':done}
 store.update(rid,status=status,screen_json=json.dumps(screen),final_json=json.dumps(final),error_code='investigation_limit' if mode=='quota' else 'model_connection_failed' if mode=='failed' else None,cancel_requested=0)
 if mode in ('concluding','reviewing','investigating'):store.emit(rid,'model_request',{'phase':{'concluding':'conclusion','reviewing':'independent_review','investigating':'planning'}[mode]})
 else:store.emit(rid,'status' if status=='running' else status,{'status':status,'stage':'publishing' if mode=='publishing' else 'preparing'})
 return {'run_id':rid,'source_count':len(refs)}

uvicorn.run(app,host='127.0.0.1',port=port,log_level='error',access_log=False)
