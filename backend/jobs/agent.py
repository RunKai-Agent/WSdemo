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
   if row['status']=='running':store.update(run_id,status='failed',error_code='incomplete');store.emit(run_id,'failed',{'reason':'调查未完成'})
 except InterruptedError as e:
  status='cancelled' if str(e)=='cancelled' else 'failed';code='cancelled' if status=='cancelled' else 'rules_changed' if str(e)=='rules_changed' else 'materials_changed'
  from backend.agent.user_result import save_partial
  save_partial(run_id,status,code)
  store.update(run_id,status=status,error_code=code);store.emit(run_id,status,{'reason':code})
 except Exception as e:
  from backend.agent.user_result import save_partial
  from backend.agent.budget import BudgetStop
  known={'model_quota_exhausted','context_budget','invalid_evidence_reference','invalid_model_output','invalid_final','untrusted_evidence_id','invalid_action','missing_hypothesis_outcome','model_output_truncated','unsupported_claim_content','screen_not_ready','context_limit','investigation_limit'}
  code=str(e) if str(e) in known else {'AuthenticationError':'model_authentication_failed','RateLimitError':'model_rate_limited','APITimeoutError':'model_timeout','APIConnectionError':'model_connection_failed','BadRequestError':'model_request_rejected','JSONDecodeError':'invalid_model_output'}.get(type(e).__name__,'execution_failed')
  if isinstance(e,BudgetStop) and str(e)=='planning_limit':code='investigation_limit'
  status='recoverable' if isinstance(e,BudgetStop) else 'failed'
  save_partial(run_id,status,code)
  store.update(run_id,status=status,error_code=code)
  with store.db() as c:c.execute('UPDATE agent_model_receipts SET error_code=? WHERE run_id=? AND response_json IS NULL',(code,run_id))
  store.emit(run_id,status,{'reason':code,'error_type':type(e).__name__,'started':bool((store.run_row(run_id) or {}).get('model_calls'))})

def mark_recoverable():
 with store.db() as c:
  rows=c.execute("SELECT id FROM agent_runs WHERE status IN ('running','queued')").fetchall()
  c.execute("UPDATE agent_runs SET status='recoverable',error_code='service_restarted' WHERE status IN ('running','queued')")
 for row in rows:store.emit(row['id'],'recoverable',{'reason':'service_restarted'})
