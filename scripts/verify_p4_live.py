"""Bounded live Qwen acceptance on isolated synthetic cases."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,'tests')
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.graph import run_graph
from backend.db.database import db

def run(kind):
 case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp()
 try:
  if kind=='text':case.seed()
  else:
   header='清单编码,规格,单位,报价,币种,税口径,类别\n'
   for bidder,factor in [('甲',100),('乙',102)]:case.add(bidder+'.csv',header+''.join(f'{i},规格,项,{i*factor},CNY,含税,普通\n' for i in range(1,7)),'quote',bidder)
  rid=store.create(case.cid)
  try:
   result=run_graph(rid);row=store.run_row(rid)
   with db() as c:events=[dict(x) for x in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
   actions=[json.loads(e['payload']).get('tool') for e in events if e['type']=='decision']
   return {'case':kind,'status':row['status'],'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'actions':actions,'counterchecked':any(e['type']=='counterchecked' for e in events),'claims':len((result.get('final') or {}).get('claims',[])),'waiting':bool(result.get('__interrupt__'))}
  except Exception as e:
   row=store.run_row(rid);return {'case':kind,'status':'error','error_type':type(e).__name__,'error_code':str(e) if str(e) in ('invalid_action','context_budget','model_budget','invalid_evidence_reference','tool_budget') else 'other','model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens']}
 finally:case.tearDown()

if __name__=='__main__':
 results=[run('text'),run('quote')]
 Path('artifacts/acceptance').mkdir(parents=True,exist_ok=True)
 Path('artifacts/acceptance/p4-live.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
 for item in results:print(json.dumps(item,ensure_ascii=False))
 good=all(x.get('status')=='completed' and x.get('counterchecked') for x in results)
 good=good and any(x in results[0].get('actions',[]) for x in ('compare_documents','check_template_overlap')) and 'analyze_quote_pattern' in results[1].get('actions',[])
 if not good:raise SystemExit(1)
