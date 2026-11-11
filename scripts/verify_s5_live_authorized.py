"""Authorized bounded Qwen acceptance on isolated synthetic data; never emits credentials."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()));sys.path.insert(0,'tests')
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.graph import run_graph
from backend.db.database import db


def run(kind):
 case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp();rid=None;result={};error=None
 try:
  root=Path('fixtures/demo/p3')
  if kind=='mixed':
   for name,role,bidder in [('招标模板.txt','tender_template',''),('甲投标文件.txt','bid','甲'),('乙投标文件.txt','bid','乙'),('甲报价.csv','quote','甲'),('乙报价.csv','quote','乙'),('history.csv','history','')]:case.add(name,(root/name).read_text(),role,bidder)
  elif kind=='quote':
   header='清单编码,规格,单位,报价,币种,税口径,类别\n'
   for bidder,factor in [('甲',100),('乙',102)]:case.add(bidder+'.csv',header+''.join(f'{i},规格,项,{i*factor},CNY,含税,普通\n' for i in range(1,7)),'quote',bidder)
  elif kind=='business':
   base=f'/api/cases/{case.cid}'
   actions=[('/business-bidders',{'lot_id':'L1','bidder_id':'A','source_system':'demo'}),('/business-controls',{'lot_id':'L1','amount':'100','currency':'CNY','tax_basis':'含税','price_basis':'total','source_ref':'synthetic:control'}),('/business-events',{'source_system':'demo','external_event_id':'quote-1','case_id':case.cid,'lot_id':'L1','bidder_id':'A','event_type':'quote_submitted','occurred_at':'2026-01-01T00:00:00Z','payload':{'amount':'110','currency':'CNY','tax_basis':'含税','price_basis':'total'},'source_ref':'synthetic:quote'})]
   for endpoint,payload in actions:
    response=case.client.post(base+endpoint,json=payload)
    if response.status_code!=200:raise RuntimeError('fixture_setup_failed')
   response=case.client.put(base+'/business-scope',json={'lot_id':'L1','bidder_id':'A','start':'2025-01-01T00:00:00Z','end':'2026-11-01T00:00:00Z'})
   if response.status_code!=200:raise RuntimeError('fixture_scope_failed')
  rid=store.create(case.cid)
  try:result=run_graph(rid)
  except Exception as exc:error={'type':type(exc).__name__,'code':str(exc) if str(exc) in ('invalid_action','context_budget','model_budget','invalid_evidence_reference','tool_budget','countercheck_incomplete') else 'other'}
  row=store.run_row(rid)
  with db() as c:events=[{'type':r['type'],'payload':json.loads(r['payload'])} for r in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
  return {'case':kind,'status':row['status'],'error':error,'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'decisions':[e['payload'] for e in events if e['type']=='decision'],'counterchecks':[e['payload']['tool'] for e in events if e['type']=='counterchecked'],'loaded_skills':[e['payload'] for e in events if e['type']=='skill_loaded'],'tool_results':[e['payload'] for e in events if e['type'] in ('tool_result','tool_cached')],'claims':len((result.get('final') or {}).get('claims',[])),'waiting':bool(result.get('__interrupt__'))}
 finally:case.tearDown()

if __name__=='__main__':
 results=[];out=Path('artifacts/acceptance/s5-authorized-live.json');out.parent.mkdir(parents=True,exist_ok=True)
 for kind in ('business','quote','mixed'):
  item=run(kind);results.append(item);out.write_text(json.dumps(results,ensure_ascii=False,indent=2));print(json.dumps(item,ensure_ascii=False),flush=True)
