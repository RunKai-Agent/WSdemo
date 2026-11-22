"""Authenticated business DTOs and same-form reviews for multimodal evidence."""
import json
from collections import OrderedDict
from threading import Lock
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse,Response
from backend.db import db
from backend.material_analysis import jobs,store,index
from backend.material_analysis.presentation import prose
router=APIRouter()
LABELS={'none':'尚未执行多维核查','queued':'等待多维核查','running':'正在检查材料','completed':'多维核查完成','failed':'部分检查未完成','cancelled':'多维核查已取消'}
KINDS={'semantic':'语义对应','visual':'图像对应','special':'共同特殊对应','discovery':'跨附件调查'}
def view(cid,offset=0,limit=10,snapshot_ref=None):
 from backend.material_analysis.verification import session
 from backend.material_analysis.batch import session as prepared
 from backend.tools.source_verification import session as source_session
 with db() as c:revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(cid,)).fetchone()
 if not revision:raise HTTPException(404,'项目不存在')
 try:
  with session(),source_session(),prepared(cid,revision[0],allow_missing=True):return _view(cid,offset,limit,snapshot_ref)
 except ValueError:raise HTTPException(409,'材料来源已变化，请重新检查')

def _view(cid,offset=0,limit=10,snapshot_ref=None):
 from backend.overview.service import stamp
 from backend.material_analysis import adjudication
 from backend.api.p3 import read_screen
 from backend.api.reviews import _case_findings
 key=store.digest(store.manifest(cid));before=stamp(cid);token=store.digest([key,before])
 if snapshot_ref and snapshot_ref!=token:raise HTTPException(409,'材料或核查结果已变化，请刷新结果后继续分页')
 job=jobs.get(cid);screen_state=read_screen(cid,reuse_presentation=True);screen=(screen_state.get('result') or {});records=[];counts={'explained':0,'insufficient':0,'incomplete':0};risk_keys=set();seen={}
 screening_risks=store.screening_risk_keys(cid,before[0],key)
 display_key=job.get('input_key') if job.get('stale') and job.get('revision')==before[0] else key
 for row in store.current(cid,display_key):
  d=adjudication.row_decision(cid,row);records.append((row,d))
 for item in _case_findings(cid,current_result=screen)['findings']:
  if item.get('stale'):continue
  if item['detail'].get('manual_author_review'):
   from backend.agent.graph import verify_id
   valid=all(verify_id(cid,ref,{}) for ref in item['evidence_ids'])
   d=adjudication.result('insufficient' if valid else 'incomplete',item['detail'].get('interpretation',''),[{'ref':ref} for ref in item['evidence_ids']])
   d['title']=item['detail']['title']
  else:d=adjudication.legacy_decision(cid,item,screen)
  from backend.tools.assessment_contract import digest
  detail=item['detail']
  originated_in_agent=any(detail.get('id')==digest(['investigated',cid,oid]) for oid in detail.get('observation_ids',[]))
  row={'origin':'agent' if originated_in_agent else 'screen','id':item['id'],'stable_key':item['finding_id'],'payload':item['detail'],'reviews':item['reviews'],'evidence_ids':item['evidence_ids'],'kind':'legacy','legacy_kind':item['kind']};records.append((row,d))
 coordination_pending={}
 reviewed=[]
 for row,d in records:
  if row['reviews'] and row['reviews'][-1]['decision']=='excluded':reviewed.append({'id':row['id'],'finding_id':row['stable_key'],'title':prose(d['title']),'note':prose(row['reviews'][-1]['note']),'evidence_ids':row['evidence_ids']})
 excluded={d['fact_key'] for row,d in records if row['reviews'] and row['reviews'][-1]['decision']=='excluded'}
 safe=[]
 for row,d in records:
  state=d['decision']
  if row['payload'].get('manual_author_review') or row['payload'].get('manual_calculation_review'):
   if state=='insufficient' and d['fact_key'] not in excluded:
    detail=row['payload']
    coordination_pending[d['fact_key']]={'id':row['id'],'finding_id':row['stable_key'],'title':prose(detail['title']),
     'reason':prose(detail.get('interpretation') or detail.get('reason','')),'next_check':'核对原件与对应记录，保存人工复核意见。',
     'manual_author_review':bool(detail.get('manual_author_review')),'manual_review_required':True,'source_facts':detail.get('facts',[]),'reviews':row['reviews'],'evidence_ids':row['evidence_ids']}
   if state=='incomplete':counts['incomplete']+=1
   continue
  if row['payload'].get('coordination') and row.get('origin')=='screen' and state=='insufficient' and d['fact_key'] not in excluded:
   candidate=row['payload']['coordination']
   parties='、'.join(candidate['subjects'])
   coordination_pending[d['fact_key']]={'title':parties+'的投标前报价安排待调查',
    'reason':prose(candidate['reason']),
    'next_check':'核对双方往来与正式投标资料，并检查是否存在统一计价或合法共同服务等解释。',
    'evidence_ids':candidate['evidence_ids']}
  if state not in ('risk','needs_materials'):
   if state in counts:counts[state]+=1
   continue
  if d['fact_key'] in excluded:counts['explained']+=1;continue
  fact=d['fact_key']
  from_initial_rules=fact in screening_risks or row.get('origin')!='agent'
  if state=='risk' and from_initial_rules:screening_risks.add(fact)
  if fact in seen:
   existing=seen[fact]
   existing['evidence_ids']=list(dict.fromkeys(existing['evidence_ids']+(d.get('evidence_ids') or row['evidence_ids'])))
   existing['matched_facts']=list({(f.get('evidence_id'),f.get('start')):f for f in existing.get('matched_facts',[])+d.get('source_facts',[])}.values())
   if from_initial_rules:existing.update(origin='规则初筛发现',investigation_result=False)
   continue
  item={'id':row['id'],'finding_id':row['stable_key'],'title':prose(d['title']),'kind':'围串标风险线索' if state=='risk' else '必要补充材料','state':state,'label':'发现风险线索' if state=='risk' else '需要补充材料','reason':prose(d['reason']),'evidence_ids':d.get('evidence_ids') or row['evidence_ids'],'remaining':[prose(v) for v in d.get('missing',[])],'limitations':[],'origin':'规则初筛发现' if from_initial_rules else 'Agent自动研判','reviews':row['reviews'],'invalid_source':False,'rule_id':d.get('rule_id'),'investigation_result':not from_initial_rules,'fact_key':fact,'extended':row['kind']!='legacy','judgment_version':adjudication.VERSION}
  item['matched_facts']=d.get('source_facts',[])
  if d.get('calculation'):item['calculation']=d['calculation']
  safe.append(item);seen[fact]=item
  if state=='risk':risk_keys.add(fact)
 pending_items=list(coordination_pending.values())
 resolved_refs=[set(item['evidence_ids']) for item in safe if item['state']=='risk']
 resolved_refs.extend(set(row['evidence_ids']) for row,d in records
                      if row.get('legacy_kind')=='analyze_quote_pattern' and d['decision']=='explained')
 presentation=screen.get('presentation') or {}
 for clue in presentation.get('clues',[]):
  refs=set(clue.get('evidence_ids',[]))
  if clue.get('fact_key') in risk_keys or refs and any(refs<=resolved for resolved in resolved_refs):continue
  pending_items.append({'title':prose(clue['summary']),'reason':prose(clue.get('reason','')),
    'next_check':prose(clue.get('next_check','核对原文、适用范围和正常解释。')),
    'evidence_ids':clue.get('evidence_ids',[])})
 if job.get('stale') or screen_state.get('stale'):pending_items=[]
 pending=[]
 for task in (screen.get('presentation') or {}).get('tasks',[]):
  if not task.get('resolved_input') and task.get('file_ids') and task.get('action') not in ('retry',):pending.append({'title':prose(task['summary']),'file_ids':task['file_ids']})
 with db() as c:
  run=c.execute('SELECT status,screen_json,final_json FROM agent_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(cid,before[0])).fetchone()
  quote_materials_present=c.execute("""SELECT 1 FROM files f LEFT JOIN document_metadata m ON m.file_id=f.id
      WHERE f.case_id=? AND (m.role IN ('quote','unconfirmed') OR m.role IS NULL) LIMIT 1""",(cid,)).fetchone() is not None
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
 investigation=investigation_snapshot(case_id=cid,screening_risks=screening_risks-excluded);deep=investigation['status'] if investigation['run_id'] else 'not_started'
 from backend.api.evidence_preview import descriptors
 visible=[*safe[offset:offset+limit],*pending_items,*specified,*investigation.get('conclusions',[])]
 by_source={f['id']:f for f in descriptors(cid,list(dict.fromkeys(e for item in visible for e in item.get('evidence_ids',[]))),include_excerpt=True)}
 for item in visible:
  facts=[by_source[ref] for ref in item.get('evidence_ids',[]) if ref in by_source]
  direct=[f for f in facts if f['file_id'] and f['role']!='tender_template' and f.get('kind')!='relation']
  parties=sorted({f['bidder_id'] for f in direct if f['bidder_id']})
  if parties and not all(p in item.get('title','') for p in parties):
   item['title']='、'.join(parties)+'：'+item.get('title','材料核查')
  actual=item.get('matched_facts') or item.get('source_facts') or []
  by_id={f.get('evidence_id'):f for f in actual}
  item['source_facts']=[{**f,**by_id.get(f['id'],{}),'evidence_id':f['id']} for f in direct]
  if item.get('calculation') and actual:
   # A formula may be cited by several overlapping fragments. Keep one
   # excerpt per file and original page (or table location) on the card.
   excerpts={}
   for f in item['source_facts']:
    if f['id'] not in by_id:continue
    location=f['location']
    position={k:v for k,v in location.items() if k!='line'} if location.get('page') else location
    excerpts.setdefault((f['file_id'],json.dumps(position,sort_keys=True)),f)
   item['source_facts']=list(excerpts.values())
   if excerpts:item['preview_evidence_ids']=[f['id'] for f in excerpts.values()]
 if investigation.get('published') and not investigation.get('historical') and deep=='completed':
  investigation['summary']+=' '+(f'现有材料支持{len(risk_keys)}项风险线索。' if risk_keys else '在已检查范围内，未形成有充分依据的围串标风险线索。')
  if pending:investigation['summary']+=f'仍有{len(pending)}项材料需要补充或确认。'
 if job.get('stale') or job['status'] in ('none','failed','cancelled','queued','running'):summary='当前材料的自动核查'+('正在执行。' if job['status'] in ('queued','running') else '尚未完成。')
 else:summary=f"发现{len(risk_keys)}项围串标风险线索，{sum(r['state']=='needs_materials' for r in safe)+len(pending)}项需要补充或确认材料。"
 if pending_items:summary+=f'另有{len(pending_items)}项待人工复核或深度调查。'
 if counts['incomplete']:summary+='部分来源暂不可核验，相应内容未作判断。'
 if deep=='not_started':summary+='深度研判尚未执行。'
 elif deep in ('queued','running'):summary+='深度研判正在进行，未完成部分尚不能作结论。'
 elif deep in ('failed','recoverable','partial','cancelled'):summary+='深度研判尚未完成，已有有效结果保留。'
 from backend.tools.screen_conclusion import conclusion
 from backend.s9.jobs import latest as latest_job
 base=latest_job(cid)
 screening_conclusion=conclusion(screen,job,base.get('status') if base else 'none',len(risk_keys),sum(r['state']=='needs_materials' for r in safe)+len(pending),counts['incomplete'],screen_state.get('stale',False),pending_count=len(pending_items),quote_materials_present=quote_materials_present)
 if stamp(cid)!=before:raise HTTPException(409,'材料或判断已更新，请刷新')
 return {'screening_conclusion':screening_conclusion,'pending_clue_count':screening_conclusion['pending_clue_count'],'snapshot_ref':token,'judgment_version':adjudication.VERSION,'extended_count':sum(r['state']=='risk' and r['extended'] for r in safe),'label':'调查结论','status':job['status'],'summary':summary,'investigation':investigation,'deep_status':deep,'stale':job.get('stale',False),'progress':job.get('progress',0),'coverage':{k:v for k,v in job['coverage'].items() if k in ('warnings','text_chunks','regions','semantic_scope','visual_scope')},'notice':'文字语义核查暂不可用，其他检查结果已保留。请联系管理员后重试。' if job.get('error')=='semantic_model_not_ready' else '未完成的检查尚不能作出结论。' if job['status']=='failed' else '', 'specified_results':specified,'reviewed_exclusions':reviewed,'pending_items':pending_items,'items':safe[offset:offset+limit],'total':len(safe),'active_count':len(risk_keys),'material_count':sum(r['state']=='needs_materials' for r in safe)+len(pending),'material_requests':pending,'checks_summary':counts,'offset':offset,'next_offset':offset+limit if offset+limit<len(safe) else None,'scope_notice':'结论仅限已检查的上传材料，不直接作违法或废标认定。'}
_summary_cache=OrderedDict()
_summary_lock=Lock()

def _summary_identity(cid):
 from backend.overview.service import stamp
 from backend.db import database
 state=stamp(cid)
 with db() as c:
  states=tuple(tuple(r) if r else () for r in (
   c.execute("SELECT id,status,phase,progress FROM material_analysis_jobs WHERE case_id=? ORDER BY created DESC LIMIT 1",(cid,)).fetchone(),
   c.execute("SELECT id,status,completed_batches,total_batches FROM s9_jobs WHERE case_id=? ORDER BY rowid DESC LIMIT 1",(cid,)).fetchone(),
   c.execute("SELECT id,status,updated_at,model_calls,tool_calls,(SELECT MAX(seq) FROM agent_events WHERE run_id=agent_runs.id) FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1",(cid,)).fetchone()))
  files=[r[0] for r in c.execute("SELECT id FROM files WHERE case_id=? ORDER BY id",(cid,))]
 originals=[]
 for fid in files:
  path=database.DATA_DIR/fid
  try:
   stat=path.lstat()
   originals.append((fid,stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
  except OSError:originals.append((fid,None))
 return (str(database.DB_PATH),cid,state,states,tuple(originals),store.segment_profile())

@router.get('/api/cases/{cid}/material-analysis')
def overview(cid:str,offset:int=0,snapshot_ref:str|None=None):
 if offset<0:raise HTTPException(422,'分页无效')
 try:
  if offset or snapshot_ref:return view(cid,offset,snapshot_ref=snapshot_ref)
  identity=_summary_identity(cid)
  with _summary_lock:
   payload=_summary_cache.get(identity)
   if payload is not None:_summary_cache.move_to_end(identity)
  if payload is not None:return Response(payload,media_type='application/json')
  result=view(cid)
  if _summary_identity(cid)==identity:
   result['summary_token']=store.digest(identity)
  payload=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode()
  if len(payload)<=500_000 and result.get('summary_token'):
   with _summary_lock:
    _summary_cache[identity]=payload
    while len(_summary_cache)>12:_summary_cache.popitem(last=False)
  return Response(payload,media_type='application/json')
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
