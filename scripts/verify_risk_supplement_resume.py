"""Replay a previously paid, validated missing-field response; pay only for new input.
A cache replay is explicitly labeled, never counted as a new live response.
"""
import copy,json,os,shutil
from unittest.mock import patch
from pathlib import Path
from verify_risk_live import IntelligenceTests,store,budget,reserve,settle,record,OUT,ledger,_worker
from backend.agent import graph
from backend.db import db
saved=json.loads((OUT/'supplement.json').read_text())
previous=next(r['response'] for r in saved['receipts'] if r['phase']=='conclusion')
x=IntelligenceTests('test_zero_initial_clue_autonomous_discovery_publish_review_report');x.setUp();success=False
try:
 x.add('合成付款记录.txt','合成付款记录。本页未列明付款方名称。仅核对上传记录字段，不作银行真实性判断。','supplement');rid=store.create(x.cid,'核对上传的合成付款记录是否列明付款方名称；如未列明，说明具体缺项，不认定异常或违法。')
 def cached(rid,instruction,ctx):
  if ctx.get('phase')=='conclusion':
   value=copy.deepcopy(previous);out=value['outcomes'][0];out['hypothesis_id']=ctx['hypotheses'][0]['id'];eid=next(e for e,t in ctx['source_excerpts'].items() if '本页未列明付款方名称' in t)
   def replace(v):
    if isinstance(v,dict):return {k:eid if k=='evidence_id' else replace(w) for k,w in v.items()}
    if isinstance(v,list):return [replace(w) for w in v]
    return v
   return replace(value)
  return {'tool':'finish','reason':'使用已付费核实的原文和缺项返回，不重新付费。'}
 with patch.object(graph,'call_json',side_effect=cached),patch('backend.agent.model.call_json',side_effect=cached):_worker(rid,None,False)
 assert store.run_row(rid)['status']=='waiting_input';(OUT/'supplement-cache-replay.json').write_text(json.dumps({'basis':'previous live missing-field response, IDs rebound and literal quotes revalidated','status':'waiting_input','new_live_calls':0},ensure_ascii=False,indent=2))
 x.add('合成付款方补充说明.txt','合成补充说明：对应合成付款记录，付款方名称：合成甲公司。仅说明该上传记录字段，不作银行真实性鉴定。','supplement')
 with patch('backend.api.agent.submit'):
  response=x.client.post('/api/runs/'+rid+'/resume',json={'note':'已新增合成付款方补充说明，请核对补充材料明示字段'});assert response.status_code==202,response.text;new=response.json()['run_id']
 with patch.object(budget,'reserve',side_effect=reserve),patch.object(budget,'settle',side_effect=settle):_worker(new,None,False)
 r=record(x,new,'supplement-resume-live');assert r['status']=='completed',r['status']
 public=x.client.get(f'/api/cases/{x.cid}/material-analysis').json();assert public['active_count']==0 and public['material_count']==0,public;assert public['specified_results'];report=x.client.post(f'/api/cases/{x.cid}/reports',json={'synthetic':True});assert report.status_code==201,report.text
 html=x.client.get('/api/reports/'+report.json()['id']+'/html').text;assert '合成甲公司' in html;(OUT/'supplement-resume-report.html').write_text(html);(OUT/'supplement-resume-view.json').write_text(json.dumps(public,ensure_ascii=False,indent=2));success=True
 print(json.dumps({'status':r['status'],'first_half':'previous paid live response replay','new_source_and_final_independent_review':'live','charged_total':sum(v['charged'] for v in ledger()['calls'].values()),'cap':ledger()['cap']},ensure_ascii=False))
finally:
 if not success:
  target=OUT/'synthetic-resume-checkpoint';shutil.rmtree(target,ignore_errors=True);shutil.copytree(x.root,target)
 x.tearDown();x.doCleanups()
