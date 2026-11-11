"""Real-model check of human-confirmed synthetic photo quotes."""
import json,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),'tests']
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.graph import run_graph
from backend.db.database import db
case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp()
try:
 raw=Path('fixtures/demo/s4/合成报价.png').read_bytes()
 for name,bidder in [('甲照片.png','甲'),('乙照片.png','乙')]:
  res=case.client.post(f'/api/cases/{case.cid}/files',files={'files':(name,raw,'image/png')})
  if res.json()[0].get('error'):raise RuntimeError('synthetic_upload_failed')
  fid=next(x['id'] for x in case.client.get(f'/api/cases/{case.cid}').json()['files'] if x['name']==name)
  case.client.put(f'/api/cases/{case.cid}/files/{fid}/role',json={'role':'quote','bidder_id':bidder})
  sources=case.client.get(f'/api/cases/{case.cid}/files/{fid}/ocr-quote-sources').json()['sources']
  if len(sources)<5:raise RuntimeError('synthetic_ocr_missing')
  for i in range(1,6):
   values={'code':f'{i:02d}','spec':'规格','unit':'项','quantity':'1','amount':str(i*100),'currency':'CNY','tax_basis':'含税','price_basis':'unit_price'}
   body={'row_id':str(i),'status':'confirmed','fields':{k:{'value':v,'evidence_id':sources[i-1]['evidence_id']} for k,v in values.items()}}
   r=case.client.post(f'/api/cases/{case.cid}/files/{fid}/ocr-quote-reviews',json=body)
   if r.status_code!=200:raise RuntimeError('synthetic_review_failed')
 rid=store.create(case.cid);result={};error=None
 try:result=run_graph(rid)
 except Exception as e:error={'type':type(e).__name__,'code':str(e) if str(e) in ('invalid_action','context_budget','model_budget','invalid_evidence_reference','tool_budget') else 'other'}
 row=store.run_row(rid)
 with db() as c:events=[{'type':x['type'],'payload':json.loads(x['payload'])} for x in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
 out={'case':'photo_quote_confirmed','status':row['status'],'error':error,'waiting':bool(result.get('__interrupt__')),'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'counterchecks':[e['payload']['tool'] for e in events if e['type']=='counterchecked'],'decisions':[e['payload'] for e in events if e['type']=='decision'],'claims':len((result.get('final') or {}).get('claims',[]))}
 Path('artifacts/acceptance/s4-photo-live.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False))
finally:case.tearDown()
