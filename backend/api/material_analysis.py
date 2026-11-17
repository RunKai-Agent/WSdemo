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
 from backend.overview.service import stamp
 key=store.digest(store.manifest(cid));before=stamp(cid);token=store.digest([key,before])
 if snapshot_ref and snapshot_ref!=token:raise HTTPException(409,'材料或核查结果已变化，请刷新结果后继续分页')
 job=jobs.get(cid);all_items=store.current(cid,key);safe=[]
 for row in all_items:
  refs=row['evidence_ids'];invalid=not all(store.verify(cid,e) if e.startswith('material:') else __import__('backend.agent.graph',fromlist=['verify_id']).verify_id(cid,e,{}) for e in refs)
  p=row['payload'];safe.append({'id':row['id'],'finding_id':row['stable_key'],'title':p.get('title','材料核查'),'kind':KINDS.get(row['kind'],'材料核查'),'state':row['state'],'label':{'clue':'待核查','supported':'有依据的判断','explained':'已有合理解释','needs_materials':'待补材料','incomplete':'尚未完成'}.get(row['state'],'待核查'),'reason':p.get('reason',''),'evidence_ids':refs,'remaining':p.get('remaining',[]),'limitations':p.get('limitations',[]),'origin':'Agent补充核查' if row['origin']=='agent' else '材料多维检查','reviews':row['reviews'],'invalid_source':invalid})
 extended_ids={r['id'] for r in safe}
 from backend.api.p3 import latest_screen
 screening=latest_screen(cid).get('result') or {};categories=(screening.get('presentation') or {}).get('candidate_records',[])
 from backend.api.reviews import case_findings
 legacy=case_findings(cid)['findings']
 for item in legacy:
  if item.get('stale'):continue
  payload=item['detail'];state=payload.get('investigation_status') or item['status']
  if item.get('observation_only'):
   category=next((r['category'] for r in categories if set(r.get('evidence_ids',[]))==set(item['evidence_ids'])),None)
   state={'general':'general','clue':'clue','issue':'supported','explained':'explained','excluded':'excluded'}.get(category,'observation')
  if state in ('excluded','superseded'):continue
  safe.append({'id':item['id'],'finding_id':item['finding_id'],'title':payload.get('title') or {'compare_documents':'原规则文本对应','analyze_quote_pattern':'原规则报价核查'}.get(item['kind'],'原规则材料检查'),'kind':'规则核查','state':state,'label':{'supported':'有依据的判断','explained':'已有合理解释','needs_materials':'待补材料','general':'一般重复','observation':'观察记录'}.get(state,'待核查'),'reason':payload.get('investigation_reason') or (payload.get('reason') if isinstance(payload.get('reason'),str) else '请对照原文和原规则检查范围核实。'),'evidence_ids':item['evidence_ids'],'limitations':[],'origin':'规则初筛与调查核查','reviews':item['reviews'],'invalid_source':item.get('invalid_source',False)})
 for item in safe:
  for field in ('title','reason'):item[field]=prose(item[field])
  item['limitations']=[prose(v) for v in item['limitations']];item['remaining']=[prose(v) for v in item.get('remaining',[])]
 active=[r for r in safe if r['state'] not in ('explained','general','observation') and not r['invalid_source'] and not(r['reviews'] and r['reviews'][-1]['decision']=='excluded')]
 if store.digest(store.manifest(cid))!=key or stamp(cid)!=before:raise HTTPException(409,'材料已变化，请刷新当前结果')
 def group(row):
  if row['kind'] in ('语义对应','图像对应','共同特殊对应') or row['title']=='原规则文本对应':
   files=set()
   with db() as c:
    for eid in row['evidence_ids']:
     if eid.startswith('material:'):fid=store.read_source(cid,eid)['file_id']
     else:
      original=c.execute('SELECT file_id FROM evidence_records WHERE id=? AND case_id=?',(eid,cid)).fetchone();fid=original[0] if original else ''
     if fid:
      owner=c.execute('SELECT role FROM document_metadata WHERE file_id=?',(fid,)).fetchone()
      if owner and owner[0]!='tender_template':files.add(fid)
   if files:return 'document-origin:'+','.join(sorted(files))
  return row['finding_id']
 new_groups={group(r) for r in active if r['id'] in extended_ids};base_groups={group(r) for r in active if r['id'] not in extended_ids}
 return {'snapshot_ref':token,'extended_count':len(new_groups-base_groups),'label':LABELS.get(job['status'],'状态暂不可用'),'status':job['status'],'stale':job.get('stale',False),'progress':job.get('progress',0),'coverage':{k:v for k,v in job['coverage'].items() if k in ('warnings','text_chunks','regions','semantic_scope','visual_scope')},'notice':'文字语义核查暂不可用，其他检查结果已保留。请联系管理员后重试。' if job.get('error')=='semantic_model_not_ready' else '已有完成范围保留，请重试未完成检查。' if job['status']=='failed' else '', 'items':safe[offset:offset+limit],'total':len(safe),'active_count':len(new_groups|base_groups),'offset':offset,'next_offset':offset+limit if offset+limit<len(safe) else None,'scope_notice':'这里展示材料比较与补充调查的发现。请结合双方原文和正常解释逐项核实。'}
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
