"""Authenticated business DTOs and same-form reviews for multimodal evidence."""
import json
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from backend.db import db
from backend.material_analysis import jobs,store,index
from backend.material_analysis.presentation import prose
router=APIRouter()
LABELS={'none':'尚未执行多维核查','queued':'等待多维核查','running':'正在检查材料','completed':'多维核查完成','failed':'部分检查未完成','cancelled':'多维核查已取消'}
KINDS={'semantic':'语义对应','visual':'图像对应','special':'共同特殊对应','discovery':'跨附件调查'}
def view(cid,offset=0,limit=10,snapshot_ref=None):
 from backend.material_analysis.verification import session
 from backend.material_analysis.batch import session as prepared
 with db() as c:revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(cid,)).fetchone()
 if not revision:raise HTTPException(404,'项目不存在')
 try:
  with session(),prepared(cid,revision[0],allow_missing=True):return _view(cid,offset,limit,snapshot_ref)
 except ValueError:raise HTTPException(409,'材料来源已变化，请重新检查')

def _view(cid,offset=0,limit=10,snapshot_ref=None):
 from backend.overview.service import stamp
 from backend.material_analysis import adjudication
 from backend.api.p3 import latest_screen
 from backend.api.reviews import case_findings
 key=store.digest(store.manifest(cid));before=stamp(cid);token=store.digest([key,before])
 if snapshot_ref and snapshot_ref!=token:raise HTTPException(409,'材料或核查结果已变化，请刷新结果后继续分页')
 job=jobs.get(cid);screen_state=latest_screen(cid);screen=(screen_state.get('result') or {});records=[];counts={'explained':0,'insufficient':0,'incomplete':0};risk_keys=set();seen={};origins={}
 for row in store.current(cid,key):
  d=adjudication.row_decision(cid,row);records.append((row,d));origins[row['id']]='Agent自动研判' if row['origin']=='agent' else '规则自动识别'
 for item in case_findings(cid)['findings']:
  if item.get('stale'):continue
  d=adjudication.legacy_decision(cid,item,screen)
  row={'id':item['id'],'stable_key':item['finding_id'],'payload':item['detail'],'reviews':item['reviews'],'evidence_ids':item['evidence_ids'],'kind':'legacy'};records.append((row,d));origins[row['id']]='规则与调查研判'
 reviewed=[]
 for row,d in records:
  if row['reviews'] and row['reviews'][-1]['decision']=='excluded':reviewed.append({'id':row['id'],'finding_id':row['stable_key'],'title':prose(d['title']),'note':prose(row['reviews'][-1]['note']),'evidence_ids':row['evidence_ids']})
 excluded={d['fact_key'] for row,d in records if row['reviews'] and row['reviews'][-1]['decision']=='excluded'}
 safe=[]
 for row,d in records:
  state=d['decision']
  if state not in ('risk','needs_materials'):
   if state in counts:counts[state]+=1
   continue
  if d['fact_key'] in excluded:counts['explained']+=1;continue
  fact=d['fact_key']
  if fact in seen:
   existing=seen[fact];existing['evidence_ids']=list(dict.fromkeys(existing['evidence_ids']+row['evidence_ids']));continue
  p=row['payload'];item={'id':row['id'],'finding_id':row['stable_key'],'title':prose(d['title']),'kind':'围串标风险线索' if state=='risk' else '必要补充材料','state':state,'label':'发现风险线索' if state=='risk' else '需要补充材料','reason':prose(d['reason']),'evidence_ids':d.get('evidence_ids') or row['evidence_ids'],'remaining':[prose(v) for v in d.get('missing',[])],'limitations':[],'origin':origins[row['id']],'reviews':row['reviews'],'invalid_source':False,'rule_id':d.get('rule_id'),'judgment_version':adjudication.VERSION}
  safe.append(item);seen[fact]=item
  if state=='risk':risk_keys.add(fact)
 pending=[]
 for task in (screen.get('presentation') or {}).get('tasks',[]):
  if not task.get('resolved_input') and task.get('file_ids') and task.get('action') not in ('retry',):pending.append({'title':prose(task['summary']),'file_ids':task['file_ids']})
 with __import__('backend.db',fromlist=['db']).db() as c:
  run=c.execute('SELECT status,screen_json,final_json FROM agent_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(cid,before[0])).fetchone()
 from backend.agent.graph import ENGINE_VERSION
 specified=[]
 if run and json.loads(run['screen_json'] or '{}').get('agent_engine_version')==ENGINE_VERSION:
  for task in json.loads(run['final_json'] or '{}').get('hypotheses',[]):
   if task.get('task_kind')=='request' and task.get('status') in ('supported','explained'):
    from backend.agent.graph import verify_id
    refs=list(dict.fromkeys(task.get('support',[])+task.get('counterevidence',[])))
    if refs and all(verify_id(cid,e,{}) for e in refs):specified.append({'title':prose(task['statement']),'reason':prose(task['stop_reason']),'evidence_ids':refs})
   if task.get('task_kind')=='request' and task.get('status')=='needs_materials':
    pending.extend({'title':prose(m),'file_ids':[]} for m in task.get('unresolved',[]))
 from backend.agent.presentation import snapshot as investigation_snapshot
 investigation=investigation_snapshot(case_id=cid);deep=investigation['status'] if investigation['run_id'] else 'not_started'
 if investigation.get('published') and not investigation.get('historical') and deep=='completed':
  investigation['summary']+=' '+(f'现有材料支持{len(risk_keys)}项风险线索。' if risk_keys else '在已检查范围内，未形成有充分依据的围串标风险线索。')
  if pending:investigation['summary']+=f'仍有{len(pending)}项材料需要补充或确认。'
 if job.get('stale') or job['status'] in ('none','failed','cancelled','queued','running'):summary='当前材料的自动核查'+('正在执行。' if job['status'] in ('queued','running') else '尚未完成。')
 else:summary=f"发现{len(risk_keys)}项围串标风险线索，{sum(r['state']=='needs_materials' for r in safe)+len(pending)}项需要补充或确认材料。"
 if counts['incomplete']:summary+='部分来源暂不可核验，相应内容未作判断。'
 if deep=='not_started':summary+='深度研判尚未执行。'
 elif deep in ('queued','running'):summary+='深度研判正在进行，未完成部分尚不能作结论。'
 elif deep in ('failed','recoverable','partial','cancelled'):summary+='深度研判尚未完成，已有有效结果保留。'
 from backend.tools.screen_conclusion import conclusion
 from backend.s9.jobs import latest as latest_job
 base=latest_job(cid)
 screening_conclusion=conclusion(screen,job,base.get('status') if base else 'none',len(risk_keys),sum(r['state']=='needs_materials' for r in safe)+len(pending),counts['incomplete'],screen_state.get('stale',False))
 if stamp(cid)!=before:raise HTTPException(409,'材料或判断已更新，请刷新')
 return {'screening_conclusion':screening_conclusion,'pending_clue_count':screening_conclusion['pending_clue_count'],'snapshot_ref':token,'judgment_version':adjudication.VERSION,'extended_count':sum(r['state']=='risk' and r['origin']!='规则与调查研判' for r in safe),'label':'调查结论','status':job['status'],'summary':summary,'investigation':investigation,'deep_status':deep,'stale':job.get('stale',False),'progress':job.get('progress',0),'coverage':{k:v for k,v in job['coverage'].items() if k in ('warnings','text_chunks','regions','semantic_scope','visual_scope')},'notice':'文字语义核查暂不可用，其他检查结果已保留。请联系管理员后重试。' if job.get('error')=='semantic_model_not_ready' else '未完成的检查尚不能作出结论。' if job['status']=='failed' else '', 'specified_results':specified,'reviewed_exclusions':reviewed,'items':safe[offset:offset+limit],'total':len(safe),'active_count':len(risk_keys),'material_count':sum(r['state']=='needs_materials' for r in safe)+len(pending),'material_requests':pending,'checks_summary':counts,'offset':offset,'next_offset':offset+limit if offset+limit<len(safe) else None,'scope_notice':'结论仅限已检查的上传材料，不直接作违法或废标认定。'}
@router.get('/api/cases/{cid}/material-analysis')
def overview(cid:str,offset:int=0,snapshot_ref:str|None=None):
 if offset<0:raise HTTPException(422,'分页无效')
 try:return view(cid,offset,snapshot_ref=snapshot_ref)
 except LookupError:raise HTTPException(404,'项目不存在')
@router.post('/api/cases/{cid}/material-analysis/jobs',status_code=202)
def create(cid:str):
 from backend.demo.service import guard
 guard(cid)
 try:return {'id':jobs.create(cid),'status':'queued'}
 except LookupError:raise HTTPException(404,'项目不存在')
@router.post('/api/cases/{cid}/material-analysis/cancel')
def cancel(cid:str):
 with db() as c:c.execute("UPDATE material_analysis_jobs SET status='cancelled' WHERE case_id=? AND status IN ('queued','running')",(cid,))
 return {'label':'多维核查已取消，已完成结果保留'}
@router.get('/api/cases/{cid}/material-regions/{ident}')
def region(cid:str,ident:str):
 try:
  value=store.read_source(cid,'material:'+ident)
  if value['kind']!='region':raise LookupError()
  path=index.regions_dir()/value['payload']['image_hash']
  import hashlib
  if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=value['payload']['image_hash']:raise ValueError()
  return FileResponse(path,media_type='image/png',headers={'Cache-Control':'no-store'})
 except (LookupError,ValueError,OSError):raise HTTPException(404,'区域来源暂不可用，请核对原件')
