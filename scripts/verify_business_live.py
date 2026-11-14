"""Authorized: at most three isolated real-model cases and 50K aggregate tokens."""
import json,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),'tests']
from test_p4_agent import AgentTests
from backend.agent import store
import backend.agent.graph as graph
from backend.tools.service import screen_case,load_case
from backend.db import db
out=Path('artifacts/business-remediation/live-retest.json')
if out.exists():raise SystemExit('Refusing to repeat authorized cases: live.json already exists')
records=[];total=json.loads(Path('artifacts/business-remediation/live.json').read_text())['actual_tokens']
scenarios=[('normal','共同承诺：施工必须遵守招标要求并按指定进度提交验收材料。','请核实共同承诺是否由本项目招标模板明确指定，能解释时给出原文并标为explained。'),('supported','投标人：甲；标段：L；付款账户：123456789；付款户名：合成付款人；资金方向：支出；款项性质：投标保证金','请核查两份合成回单是否明确记载同一账户支出保证金，仅说明上传记录事实及未向银行验真的限制。'),('missing','项目经理：张三。仅有姓名，原文没有证件、授权或本次拟派标段。','请确认是否能仅凭这个姓名判定两家投标人使用同一项目经理；若不能，提出具体补证材料，标为needs_materials或如实未完成。')]
real=graph.call_json
try:
 for name,text,focus in scenarios:
  if total>=40000:records.append({'scenario':name,'status':'not_run_budget'});continue
  t=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');t.setUp();rid=None
  try:
   t.client.put(f'/api/cases/{t.cid}/lot-scope',json={'mode':'single','lot_id':'L'})
   if name=='normal':t.add('合成招标要求.txt',text,'tender_template')
   t.add('合成甲.txt',text,'bid','甲')
   if name=='supported':t.add('合成乙.txt',text.replace('投标人：甲','投标人：乙'),'bid','乙')
   screen=screen_case(t.cid);_,docs=load_case(t.cid)
   ids=[b['source'] for d in docs for b in d['blocks']]
   rid=store.create(t.cid,focus,ids[:20]);calls=[]
   def bounded(run,instruction,context):
    global total
    row=store.run_row(run)
    current=row['input_tokens']+row['output_tokens']
    if total+current>=40000:raise RuntimeError('authorized_total_budget')
    value=real(run,instruction,context)
    calls.append({'model_calls':store.run_row(run)['model_calls'],'phase':'semantic_review' if instruction.startswith('独立核对') else 'final' if '返回JSON：' in instruction else 'plan'})
    return value
   graph.call_json=bounded;error=None
   try:result=graph.run_graph(rid)
   except Exception as e:
    error={'type':type(e).__name__,'code':str(e)[:100]};result={}
   row=store.run_row(rid)
   if error:store.update(rid,status='partial',error_code=error['code'])
   elif result.get('__interrupt__'):store.update(rid,status='waiting_input')
   row=store.run_row(rid);total+=row['input_tokens']+row['output_tokens']
   with db() as c:events=[{'type':r['type'],'payload':json.loads(r['payload'])} for r in c.execute('SELECT type,payload FROM agent_events WHERE run_id=? ORDER BY seq',(rid,))]
   records.append({'scenario':name,'synthetic':True,'status':row['status'],'error':error,'waiting':bool(result.get('__interrupt__')),'model_calls':row['model_calls'],'tool_calls':row['tool_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'final':result.get('final'),'events':events,'calls':calls})
   out.write_text(json.dumps({'authorized_cases':6,'authorized_tokens':50000,'actual_tokens':total,'cases':records},ensure_ascii=False,indent=2))
  finally:
   graph.call_json=real;t.tearDown()
finally:
 out.write_text(json.dumps({'authorized_cases':6,'authorized_tokens':50000,'actual_tokens':total,'cases':records},ensure_ascii=False,indent=2))
print(json.dumps({'actual_tokens':total,'cases':[{'scenario':r['scenario'],'status':r['status'],'error':r.get('error'),'waiting':r.get('waiting')} for r in records]},ensure_ascii=False))
