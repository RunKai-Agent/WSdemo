"""Single worker and restart-safe lifecycle for investigation jobs."""
import json,sqlite3
from concurrent.futures import ThreadPoolExecutor
from backend.agent import store
from backend.agent.graph import run_graph

_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='investigation')

def submit(run_id,resume=None,recover=False):
 _executor.submit(_worker,run_id,resume,recover)

def _worker(run_id,resume,recover):
 try:
  store.check_run(run_id);store.update(run_id,status='running');store.emit(run_id,'status',{'status':'running'})
  result=run_graph(run_id,resume=resume,recover=recover)
  if result.get('__interrupt__'):
   payload=result['__interrupt__'][0].value
   store.update(run_id,status='waiting_input');store.emit(run_id,'waiting_input',payload)
  else:
   row=store.run_row(run_id)
   if row['status']=='running':store.update(run_id,status='partial',error_code='incomplete');store.emit(run_id,'partial',{'reason':'调查未完成'})
 except InterruptedError as e:
  status='cancelled' if str(e)=='cancelled' else 'partial';code='cancelled' if status=='cancelled' else 'rules_changed' if str(e)=='rules_changed' else 'materials_changed'
  store.update(run_id,status=status,error_code=code);store.emit(run_id,status,{'reason':code})
 except Exception as e:
  code=str(e) if str(e) in {'model_budget','tool_budget','context_budget','invalid_evidence_reference','invalid_model_output','invalid_final','untrusted_evidence_id','invalid_action'} else 'execution_failed'
  status='partial' if code!='execution_failed' else 'failed';store.update(run_id,status=status,error_code=code);store.emit(run_id,status,{'reason':code,'error_type':type(e).__name__})

def mark_recoverable():
 with store.db() as c:
  rows=c.execute("SELECT id FROM agent_runs WHERE status IN ('running','queued')").fetchall()
  c.execute("UPDATE agent_runs SET status='recoverable',error_code='service_restarted' WHERE status IN ('running','queued')")
 for row in rows:store.emit(row['id'],'recoverable',{'reason':'service_restarted'})
