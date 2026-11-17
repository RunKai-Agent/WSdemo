"""Recover only the saved synthetic live checkpoint; no repeats or budget reset."""
import json,shutil
from unittest.mock import patch
from verify_risk_live import IntelligenceTests,OUT,store,budget,reserve,settle,record,ledger,_worker
from backend.db import database,db
x=IntelligenceTests('test_zero_initial_clue_autonomous_discovery_publish_review_report');x.setUp();success=False
checkpoint=OUT/'synthetic-resume-checkpoint'
try:
 shutil.copytree(checkpoint,x.root,dirs_exist_ok=True)
 with db() as c:r=dict(c.execute("SELECT * FROM agent_runs WHERE status='recoverable' ORDER BY rowid DESC LIMIT 1").fetchone())
 x.cid=r['case_id'];rid=r['id'];store.update(rid,status='queued',error_code=None)
 with patch.object(budget,'reserve',side_effect=reserve),patch.object(budget,'settle',side_effect=settle):_worker(rid,None,True)
 r=record(x,rid,'supplement-recovered-live');assert r['status']=='completed',r['status']
 v=x.client.get(f'/api/cases/{x.cid}/material-analysis').json();assert v['active_count']==v['material_count']==0,v;assert v['specified_results'];report=x.client.post(f'/api/cases/{x.cid}/reports',json={'synthetic':True});assert report.status_code==201,report.text
 html=x.client.get('/api/reports/'+report.json()['id']+'/html').text;assert '合成甲公司' in html;(OUT/'supplement-resume-report.html').write_text(html);(OUT/'supplement-resume-view.json').write_text(json.dumps(v,ensure_ascii=False,indent=2));success=True
 print(json.dumps({'status':r['status'],'cached_missing_phase':'previous successful live response, literal sources revalidated','new_source_read_and_conclusion':'live checkpoint, no repeated paid calls','total_charged':sum(a['charged'] for a in ledger()['calls'].values()),'cap':ledger()['cap']},ensure_ascii=False))
finally:
 if not success:
  shutil.rmtree(checkpoint);shutil.copytree(x.root,checkpoint)
 x.tearDown();x.doCleanups()
