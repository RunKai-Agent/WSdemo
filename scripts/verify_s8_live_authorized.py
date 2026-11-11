"""One bounded, isolated real-model run on explicitly synthetic S8 platform records."""
import json,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),'tests']
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.graph import run_graph
from backend.db.database import db
case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp()
try:
 case.add('合成甲.txt','合成甲方材料，施工安排按甲方方案执行。','bid','A')
 case.add('合成乙.txt','合成乙方材料，设备保养按乙方要求进行。','bid','B')
 for bidder in ('A','B'):
  r=case.client.post(f'/api/cases/{case.cid}/business-bidders',json={'lot_id':'L','bidder_id':bidder,'source_system':'s8-synthetic'})
  if r.status_code!=200:raise RuntimeError('bidder_registration_failed')
 base={'case_id':case.cid,'lot_id':'L','source_system':'s8-synthetic','kind':'member','source_ref':'合成成员记录','occurred_at':'2026-01-01T00:00:00Z','synthetic':True,'subject_id':'synthetic-person','subject_type':'person','name':'合成人员','role':'project_manager'}
 payload={'records':[{**base,'bidder_id':'A','external_record_id':'A'},{**base,'bidder_id':'B','external_record_id':'B','role':'safety_officer'}]}
 result=case.client.post(f'/api/cases/{case.cid}/s8-platform-records',json=payload)
 if result.status_code!=200:raise RuntimeError('synthetic_ingestion_failed')
 rid=store.create(case.cid);result={};error=None
 try:
  result=run_graph(rid)
  if result.get('__interrupt__'):result=run_graph(rid,resume={'note':'合成平台成员记录已在本案导入，请继续按现有来源核查。'})
 except Exception as e:error={'type':type(e).__name__,'code':str(e) if str(e) in ('invalid_action','context_budget','model_budget','invalid_evidence_reference','tool_budget') else 'other'}
 row=store.run_row(rid)
 with db() as c:events=[{'type':e['type'],'payload':json.loads(e['payload'])} for e in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
 out={'case':'s8_synthetic_platform_members','status':row['status'],'error':error,'waiting':bool(result.get('__interrupt__')),'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'counterchecks':[e['payload']['tool'] for e in events if e['type']=='counterchecked'],'decisions':[e['payload'] for e in events if e['type']=='decision'],'skills':[e['payload'] for e in events if e['type']=='skill_loaded'],'claims':len((result.get('final') or {}).get('claims',[]))}
 Path('artifacts/acceptance/s8-live.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False))
finally:case.tearDown()
