"""Explicit synthetic-only live acceptance. Not included in deployment package."""
import argparse,json,os,sys
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'tests')]
from test_material_intelligence import IntelligenceTests
from backend.agent import graph,store,budget
from backend.agent.user_result import build
from backend.db import db
from backend.jobs.agent import _worker
OUT=Path(__file__).resolve().parents[1]/'artifacts/investigation-closure/live';OUT.mkdir(parents=True,exist_ok=True)
LEDGER=OUT/'live-budget.json'
def ledger():return json.loads(LEDGER.read_text()) if LEDGER.exists() else {'cap':20000,'calls':{},'extensions':[],'authorization':'User authorized necessary extensions for this investigation-closure task, 2026-11-17'}
def save(v):LEDGER.write_text(json.dumps(v,indent=2))
reserve_original=budget.reserve;settle_original=budget.settle

def reserve(rid,bound,**kwargs):
 value=ledger();used=sum(v['charged'] for v in value['calls'].values())
 if used+bound+budget.OUTPUT_LIMIT>value['cap']:
  previous=value['cap'];value['cap']=((used+bound+budget.OUTPUT_LIMIT+19999)//20000)*20000;value['extensions'].append({'from':previous,'to':value['cap'],'reason':'complete approved live acceptance, including prior usage'});save(value)
 ident=reserve_original(rid,bound,**kwargs);value['calls'][ident]={'charged':bound+budget.OUTPUT_LIMIT,'known':False};save(value);return ident

def settle(ident,metadata):
 settle_original(ident,metadata)
 if metadata and all(isinstance(metadata.get(k),int) for k in ('input_tokens','output_tokens')):
  value=ledger();value['calls'][ident]={'charged':metadata['input_tokens']+metadata['output_tokens'],'known':True};save(value)

def record(x,rid,label):
 r=store.run_row(rid)
 with db() as c:
  tasks=[json.loads(v[0]) for v in c.execute('SELECT payload_json FROM agent_task_queue WHERE run_id=? ORDER BY ordinal',(rid,))]
  receipts=[dict(v) for v in c.execute('SELECT phase,response_json,error_code,input_tokens,output_tokens FROM agent_model_receipts WHERE run_id=?',(rid,))]
  for v in receipts:
   if v['response_json']:v['response']=json.loads(v.pop('response_json'))
 from backend.material_analysis import store as materials,jobs
 result={'label':label,'status':r['status'],'error_code':r['error_code'],'model_calls':r['model_calls'],'input_tokens':r['input_tokens'],'output_tokens':r['output_tokens'],'business':build(r,tasks),'publications':materials.current(x.cid),'receipts':receipts}
 (OUT/((os.getenv('MATERIAL_LIVE_TAG') or label)+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2));return r

def main(scenario):
 x=IntelligenceTests('test_zero_initial_clue_autonomous_discovery_publish_review_report');x.setUp()
 try:
  if scenario=='discovery':
   x.add('本次编制人员附件甲.txt','投标人：合成甲公司；姓名：合成甲明；别名：合成乙名；证件编号：110101199001011237；本次职责：编制本标段投标文件。','supplement')
   x.add('本次编制人员附件乙.txt','投标人：合成乙公司；人员：合成乙名；证件编号：110101199001011237；本次职责：编制本标段投标文件。','supplement')
   screened=x.client.post(f'/api/cases/{x.cid}/screen').json();assert screened['presentation']['clue_count']==0
   rid=store.create(x.cid)
  elif scenario=='normal':
   text='本项目施工现场采用喷雾装置抑制扬尘，并对运料车辆实行覆盖管理。'
   x.add('共同招标要求.txt',text,'tender_template');x.add('甲响应.txt',text,'bid','甲');x.add('乙响应.txt',text,'bid','乙');rid=store.create(x.cid)
  elif scenario=='fact':
   x.add('人员甲.txt','投标人：合成甲公司；人员姓名：王明；仅记载姓名，不含证件编号及本次岗位。','supplement')
   x.add('人员乙.txt','投标人：合成乙公司；人员姓名：王明；仅记载姓名，不含证件编号及本次岗位。','supplement')
   rid=store.create(x.cid,'核对两份上传记录是否都记载人员姓名王明；仅核对姓名字段，不推断同一身份或围串标。')
  else:
   x.add('合成付款记录.txt','合成付款记录。本页未列明付款方名称。仅核对上传记录字段，不作银行真实性判断。','supplement');rid=store.create(x.cid,'核对上传的合成付款记录是否列明付款方名称；如未列明，说明具体缺项，不认定异常或违法。')
  with patch.object(budget,'reserve',side_effect=reserve),patch.object(budget,'settle',side_effect=settle):
   _worker(rid,None,False);r=record(x,rid,scenario)
   if scenario=='supplement':
    assert r['status']=='waiting_input',r['status']
   if scenario=='supplement' and r['status']=='waiting_input':
    x.add('合成付款方补充说明.txt','合成补充说明：对应合成付款记录，付款方名称：合成甲公司。仅说明该上传记录字段，不作银行真实性鉴定。','supplement')
    with patch('backend.api.agent.submit'):
     response=x.client.post('/api/runs/'+rid+'/resume',json={'note':'已新增合成付款方补充说明，请核对补充材料明示字段'});assert response.status_code==202,response.text;new=response.json()['run_id']
    _worker(new,None,False);r=record(x,new,'supplement-after')
    assert r['status']=='completed',r['status']
    report=x.client.post(f'/api/cases/{x.cid}/reports',json={'synthetic':True});assert report.status_code==201,report.text
    html=x.client.get('/api/reports/'+report.json()['id']+'/html').text;(OUT/'supplement-after-report.html').write_text(html)
    assert '合成甲公司' in html
    (OUT/'supplement-after-overview.json').write_text(json.dumps(x.client.get(f'/api/cases/{x.cid}/overview').json(),ensure_ascii=False,indent=2))
  from backend.api.material_analysis import view
  public=view(x.cid)
  (OUT/(scenario+'-view.json')).write_text(json.dumps(public,ensure_ascii=False,indent=2))
  if scenario=='discovery':
   assert store.run_row(rid)['status']=='completed'
   assert public['active_count']>0,public
   assert any(i['rule_id']=='R01' for i in public['items']),public
  if scenario in ('normal','fact','supplement'):
   assert public['active_count']==0,public
   assert public['material_count']==0,public
  if scenario=='fact':
   assert r['status']=='completed',r['status']
   assert public['specified_results'],public
  if scenario=='normal':assert not build(r)['items'],build(r)
  public=x.client.get('/api/runs/'+r['id']).json();assert public['investigation']['status']=='completed',public['investigation'];assert public['investigation']['published'];assert public['investigation']['summary']==x.client.get(f'/api/cases/{x.cid}/material-analysis').json()['investigation']['summary']
  assert all(v['known'] for v in ledger()['calls'].values()),'uncertain charges retained; inspect before declaring success'
  value=ledger();print(json.dumps({'scenario':scenario,'status':r['status'],'spent':sum(v['charged'] for v in value['calls'].values()),'cap':value['cap']},ensure_ascii=False))
 finally:x.tearDown();x.doCleanups()
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('scenario',choices=['discovery','normal','fact','supplement']);main(p.parse_args().scenario)
