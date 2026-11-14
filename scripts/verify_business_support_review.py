"""Final separately authorized one-request review of a saved real-model conclusion."""
import json,sys,copy,hashlib
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),'tests']
from test_p4_agent import AgentTests
from backend.agent import store
import backend.agent.graph as graph
from backend.agent.tools import Action,execute
from backend.agent.claim_validation import source_text
out=Path('artifacts/business-remediation/live-support-review.json')
if out.exists():raise SystemExit('Authorized one-request review already recorded')
original_path=Path('artifacts/business-remediation/live-support-probe.json');original=json.loads(original_path.read_text());prior=original['aggregate_tokens'];cached=copy.deepcopy(original['structured_responses'][0]['response']);real=graph.call_json
case=AgentTests('test_graph_executes_tools_countercheck_and_validates_evidence');case.setUp();result={};error=None;responses=[]
try:
 case.client.put(f'/api/cases/{case.cid}/lot-scope',json={'mode':'single','lot_id':'L'})
 for bidder in ['甲','乙']:case.add(bidder+'.txt',f'投标人：{bidder}；标段：L；付款账户：123456789；付款户名：合成付款人；资金方向：支出；款项性质：投标保证金','bid',bidder)
 rid=store.create(case.cid);state=graph.load_screen({'run_id':rid});state['run_id']=rid;task=state['hypotheses'][0]
 checked=execute(rid,Action(tool='screen_deposit_sources',reason='定向重建相同内容的合成回单，重新校验来源'))
 state.update(counter_done=True,counter_evidence=checked['evidence_ids'])
 quotes={source_text(case.cid,eid):eid for eid in checked['evidence_ids']};mapping={f['evidence_id']:quotes[f['quote']] for o in cached['outcomes'] for f in o['facts']}
 for o in cached['outcomes']:
  o['hypothesis_id']=task['id']
  for f in o['facts']+o['normal_checks']:f['evidence_id']=mapping[f['evidence_id']]
 def review_only(run,instruction,context):
  if '返回JSON：' in instruction:
   store.emit(run,'model_conclusion_reused',{'source':'live-support-probe.json','sha256':hashlib.sha256(original_path.read_bytes()).hexdigest(),'new_model_request':False});return cached
  if not instruction.startswith('独立核对') or store.run_row(run)['model_calls']>=1:raise RuntimeError('authorized_review_budget')
  value=real(run,instruction,context);responses.append(value);return value
 graph.call_json=review_only
 try:result=graph.final_node(state)
 except Exception as exc:error={'type':type(exc).__name__,'code':str(exc)[:100]}
 row=store.run_row(rid);used=row['input_tokens']+row['output_tokens'];assert used<=3000 and prior+used<=50000
 passed=error is None and any(h['status']=='supported' for h in result.get('final',{}).get('hypotheses',[]))
 record={'result':'pass' if passed else 'fail','scope':'复用已保存的真实模型结论；重新登记并校验相同合成原文，仅调用一次独立复核模型','conclusion_origin_sha256':hashlib.sha256(original_path.read_bytes()).hexdigest(),'source_id_remapping':mapping,'synthetic':True,'new_model_calls':row['model_calls'],'input_tokens':row['input_tokens'],'output_tokens':row['output_tokens'],'review_tokens':used,'aggregate_tokens':prior+used,'error':error,'final':result.get('final'),'independent_review':responses}
 out.write_text(json.dumps(record,ensure_ascii=False,indent=2));print(json.dumps({k:record[k] for k in ['result','new_model_calls','review_tokens','aggregate_tokens','error']},ensure_ascii=False))
finally:graph.call_json=real;case.tearDown()
