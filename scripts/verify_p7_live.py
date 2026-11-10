"""One bounded live acceptance run using only the project's synthetic fixture."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,'tests')
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.graph import run_graph
from backend.db.database import db

case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence')
case.setUp()
try:
 root=Path('fixtures/demo/p3')
 for name,role,bidder in [('招标模板.txt','tender_template',''),('甲投标文件.txt','bid','甲'),('乙投标文件.txt','bid','乙'),('甲报价.csv','quote','甲'),('乙报价.csv','quote','乙'),('history.csv','history','')]:
  case.add(name,(root/name).read_text(),role,bidder)
 rid=store.create(case.cid);result={};error=None
 try:result=run_graph(rid)
 except Exception as exc:error={'type':type(exc).__name__,'code':str(exc) if str(exc) in ('invalid_action','context_budget','model_budget','invalid_evidence_reference','tool_budget') else 'other'}
 row=store.run_row(rid)
 with db() as c:events=[{'type':r['type'],'payload':json.loads(r['payload'])} for r in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
 checks=[e['payload']['tool'] for e in events if e['type']=='counterchecked']
 output={'fixture':'fixtures/demo/p3','status':row['status'],'error':error,'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'decisions':[e['payload'] for e in events if e['type']=='decision'],'counterchecks':checks,'tool_results':[e['payload'] for e in events if e['type'] in ('tool_result','tool_cached')],'retries':sum(e['type']=='model_retry' for e in events),'claims':len((result.get('final') or {}).get('claims',[])),'waiting':bool(result.get('__interrupt__'))}
 Path('artifacts/acceptance').mkdir(parents=True,exist_ok=True)
 Path('artifacts/acceptance/p7-live.json').write_text(json.dumps(output,ensure_ascii=False,indent=2))
 print(json.dumps(output,ensure_ascii=False))
 required={'check_template_overlap','analyze_quote_pattern','extract_and_link_entities','screen_history'}
 if row['status']!='completed' or not required.issubset(checks):raise SystemExit(1)
finally:case.tearDown()
