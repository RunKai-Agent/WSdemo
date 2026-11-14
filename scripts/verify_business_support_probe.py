"""Explicit additional authorization: one directed support probe, <=2 requests/8K tokens."""
import json,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),'tests']
from test_p4_agent import AgentTests
from backend.agent import store
import backend.agent.graph as graph
from backend.agent.tools import Action,execute
from backend.db import db
out=Path('artifacts/business-remediation/live-support-probe.json')
if out.exists():raise SystemExit('Authorized probe already recorded; refusing to repeat')
prior=json.loads(Path('artifacts/business-remediation/live-retest.json').read_text())['actual_tokens'];real=graph.call_json
case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp();rid=None;responses=[];error=None;result={}
try:
 case.client.put(f'/api/cases/{case.cid}/lot-scope',json={'mode':'single','lot_id':'L'})
 for bidder in ['甲','乙']:
  case.add(bidder+'.txt',f'投标人：{bidder}；标段：L；付款账户：123456789；付款户名：合成付款人；资金方向：支出；款项性质：投标保证金','bid',bidder)
 rid=store.create(case.cid);state=graph.load_screen({'run_id':rid});state['run_id']=rid
 checked=execute(rid,Action(tool='screen_deposit_sources',reason='定向核对合成回单的付款方向与性质'))
 state.update(counter_done=True,counter_evidence=checked['evidence_ids'])
 def directed(run,instruction,context):
  row=store.run_row(run)
  if row['model_calls']>=2 or row['input_tokens']+row['output_tokens']>=4500:raise RuntimeError('authorized_probe_budget')
  if '返回JSON：' in instruction:instruction+=' 本定向案例claims固定为空数组，仅在outcomes说明上传回单记载同一付款账户支出保证金这一事实，不认定违法，不宣称银行验真。逐字复制原文quote，不得改写。正常解释核查应区分付款账户与收款账户、支出与收入、保证金与其他款项；未能排除的业务合法性在reason中列为限制，不作违法推断。'
  value=real(run,instruction,context);responses.append({'phase':'review' if instruction.startswith('独立核对') else 'conclusion','response':value});return value
 graph.call_json=directed
 try:result=graph.final_node(state)
 except Exception as exc:error={'type':type(exc).__name__,'code':str(exc)[:100]}
 row=store.run_row(rid);used=row['input_tokens']+row['output_tokens'];assert used<=8000 and prior+used<=50000
 with db() as c:events=[{'type':r['type'],'payload':json.loads(r['payload'])} for r in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
 final=result.get('final');passed=error is None and bool(final) and any(h['status']=='supported' for h in final['hypotheses'])
 record={'result':'pass' if passed else 'fail','synthetic':True,'scope':'定向结论生成与独立复核；不冒充完整自主规划运行','authorized_model_requests':2,'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'probe_tokens':used,'aggregate_tokens':prior+used,'error':error,'final':final,'structured_responses':responses,'events':events}
 out.write_text(json.dumps(record,ensure_ascii=False,indent=2));print(json.dumps({k:record[k] for k in ['result','model_calls','tool_calls','probe_tokens','aggregate_tokens','error']},ensure_ascii=False))
finally:graph.call_json=real;case.tearDown()
