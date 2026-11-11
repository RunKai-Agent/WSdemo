"""Bounded real Qwen validation of synthetic company and metadata findings."""
import json,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),'tests']
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.graph import run_graph
from backend.db.database import db
case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp()
try:
 root=Path('fixtures/demo/s7')
 for name,role,bidder in [('甲投标.txt','bid','甲'),('乙投标.txt','bid','乙')]:case.add(name,(root/name).read_text(),role,bidder)
 for name,bidder in [('甲元数据.pdf','甲'),('乙元数据.pdf','乙')]:
  r=case.client.post(f'/api/cases/{case.cid}/files',files={'files':(name,(root/name).read_bytes(),'application/pdf')})
  if r.json()[0].get('error'):raise RuntimeError('synthetic_upload_failed')
  fid=next(f['id'] for f in case.client.get(f'/api/cases/{case.cid}').json()['files'] if f['name']==name)
  if case.client.put(f'/api/cases/{case.cid}/files/{fid}/role',json={'role':'bid','bidder_id':bidder}).status_code!=200:raise RuntimeError('synthetic_role_failed')
 case.client.post(f'/api/cases/{case.cid}/screen')
 with db() as c:r=c.execute("SELECT e.id FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE f.case_id=? AND f.name=? AND e.excerpt LIKE ?",(case.cid,'乙投标.txt','%北京乙方建设有限公司%')).fetchone()
 if not r:raise RuntimeError('synthetic_name_evidence_missing')
 confirmed=case.client.post(f'/api/cases/{case.cid}/confirmed-bidder-names',json={'bidder_id':'乙','name':'北京乙方建设有限公司','evidence_id':r['id']})
 if confirmed.status_code!=200:raise RuntimeError('synthetic_name_confirmation_failed')
 rid=store.create(case.cid);result={};error=None
 try:result=run_graph(rid)
 except Exception as e:error={'type':type(e).__name__,'code':str(e) if str(e) in ('invalid_action','context_budget','model_budget','invalid_evidence_reference','tool_budget') else 'other'}
 row=store.run_row(rid)
 with db() as c:events=[{'type':e['type'],'payload':json.loads(e['payload'])} for e in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
 out={'case':'s7_synthetic_company_metadata','status':row['status'],'error':error,'waiting':bool(result.get('__interrupt__')),'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'counterchecks':[e['payload']['tool'] for e in events if e['type']=='counterchecked'],'decisions':[e['payload'] for e in events if e['type']=='decision'],'skills':[e['payload'] for e in events if e['type']=='skill_loaded'],'claims':len((result.get('final') or {}).get('claims',[]))}
 Path('artifacts/acceptance/s7-live.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False))
finally:case.tearDown()
