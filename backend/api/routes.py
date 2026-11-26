import os, io, json, hashlib, re, uuid, asyncio
from pathlib import Path
from datetime import datetime, timezone
from fastapi import APIRouter, UploadFile, File, HTTPException, Request, Query
from fastapi.responses import FileResponse, Response
from pypdf import PdfReader
from openpyxl import load_workbook
from backend.config import ROOT
from backend.db import db
from backend.db.findings import persist_findings
from backend.ingestion.structured import parse_structured

router = APIRouter()
from backend.ingestion.gate import ParseGate
parse_semaphore = ParseGate()

@router.get('/api/health')
def health():
 try:
  with db() as c: c.execute('SELECT 1').fetchone()
  from backend.tools.assessment_contract import VERSION as business_version
  from backend.s9.results import VERSION as result_version
  from backend.tools.screen_presentation import VERSION as summary_version
  return {'agent_engine_contract':'agent-queue-v3','operator_flow_contract':'operator-flow-v1','screen_summary_contract':summary_version,'business_contract':business_version,'result_contract':result_version,'status':'ok','database':'ok','model':'configured' if os.getenv('OPENAI_API_KEY') else 'not_configured'}
 except Exception:
  raise HTTPException(503,'数据库不可用')

@router.get('/api/cases/{case_id}/history')
def history(case_id:str):
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone(): raise HTTPException(404,'项目不存在')
  return {'findings':[dict(x) for x in c.execute('SELECT * FROM finding_history WHERE case_id=? ORDER BY event_id',(case_id,))], 'reviews':[dict(x) for x in c.execute('SELECT * FROM review_history WHERE case_id=? ORDER BY event_id',(case_id,))]}

@router.get('/')
def index():
 source=ROOT/'frontend/dist/index.html'
 return FileResponse(source if source.is_file() else ROOT/'static/index.html')
@router.get('/api/cases')
def cases():
 with db() as c:return [dict(x) for x in c.execute("SELECT cases.*,printf('WS-%04d',n.sequence) AS display_number FROM cases JOIN case_display_numbers n ON n.case_id=cases.id WHERE NOT EXISTS (SELECT 1 FROM deleted_cases d WHERE d.case_id=cases.id) ORDER BY cases.created DESC")]
@router.delete('/api/cases/{case_id}')
def delete_case(case_id:str):
 from backend.db.case_purge import delete
 try:delete(case_id)
 except LookupError as exc:raise HTTPException(404,str(exc)) from exc
 except RuntimeError as exc:raise HTTPException(409,str(exc)) from exc
 except (OSError,ValueError,sqlite3.Error) as exc:
  raise HTTPException(503,'项目清理未完成，请重试。') from exc
 return {'status':'deleted'}


@router.post('/api/cases')
def create(payload:dict):
 name=str(payload.get('name','')).strip()
 if not name: raise HTTPException(400,'请输入项目名称')
 from backend.db.cases import create as create_project
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  return create_project(c,name)
@router.get('/api/cases/{case_id}')
def case(case_id:str):
 with db() as c:
  item=c.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone()
  if not item:raise HTTPException(404,'项目不存在')
  from backend.ingestion.auto_label import LEGACY_RECOGNITION_NOTES
  from backend.ingestion.lot_scope import project_scope
  scope=project_scope(c,case_id)
  files=[dict(x) for x in c.execute('SELECT f.id,f.name,f.sha,f.kind,f.content,m.role,m.bidder_id,a.result_json auto_annotation,(SELECT lot_id FROM s8_document_lots l WHERE l.file_id=f.id ORDER BY id DESC LIMIT 1) AS lot_id,(SELECT basis FROM quote_basis_history q WHERE q.file_id=f.id ORDER BY id DESC LIMIT 1) AS quote_basis FROM files f LEFT JOIN document_metadata m ON m.file_id=f.id LEFT JOIN auto_annotations a ON a.file_id=f.id WHERE f.case_id=?',(case_id,))]
  for f in files:
   pages=json.loads(f.pop('content'));f['auto_annotation']=json.loads(f['auto_annotation']) if f['auto_annotation'] else None; f['parse_status']='extracted' if any(p.get('text','').strip() for p in pages) else 'no_text'; f['page_count']=len(pages)
   annotation=f['auto_annotation']
   f['manual_credit_code']=None
   if f['role']=='bid' and f['bidder_id']:
    row=c.execute('SELECT n.identifier,n.evidence_id FROM confirmed_bidder_identifiers n JOIN evidence_records e ON e.id=n.evidence_id WHERE n.case_id=? AND n.bidder_id=? AND e.file_id=? ORDER BY n.revision DESC LIMIT 1',(case_id,f['bidder_id'],f['id'])).fetchone()
    if row:
     from backend.agent.graph import verify_id
     if verify_id(case_id,row['evidence_id'],{}):f['manual_credit_code']=row['identifier']
   if annotation:
    stored_reasons=annotation.get('reasons',[])
    notes=annotation.get('recognition_notes',[])
    annotation['recognition_notes']=list(dict.fromkeys([*notes,*(x for x in stored_reasons if x in LEGACY_RECOGNITION_NOTES)]))
    reasons=[x for x in stored_reasons if x not in LEGACY_RECOGNITION_NOTES]
    if f['role']!='unconfirmed':reasons=[x for x in reasons if x not in ('材料类型未识别或存在冲突','未能自动识别材料类型，请手动选择') and not x.startswith('同时匹配到多种材料类型')]
    if f['bidder_id']:reasons=[x for x in reasons if x not in ('投标人未识别或存在冲突','未能自动识别投标人，请手动填写','识别到多个投标人候选，存在冲突，请手动确认')]
    reasons=[x for x in reasons if x!='标段未识别或存在冲突']
    if f['role'] in ('bid','quote'):
     if scope['mode']=='multi' and not f['lot_id']:reasons.append('请选择材料所属标段')
     if scope['mode']=='single' and f['lot_id'] and scope['lot_id'] not in ('__whole_project__',f['lot_id']):reasons.append('材料标段与项目标段不一致')
    if f['quote_basis']:reasons=[x for x in reasons if x!='报价口径未明确']
    if annotation.get('manual_confirmed'):reasons=[x for x in reasons if x!='投标人来自文件名，请核对']
    annotation['reasons']=reasons;annotation['needs_review']=bool(reasons)
  failures=[dict(x) for x in c.execute('SELECT id,name,reason,created_at FROM upload_failures WHERE case_id=? ORDER BY created_at DESC LIMIT 50',(case_id,))]
  jobs=[dict(x) for x in c.execute("SELECT j.id,j.name,j.status,j.pages_done,j.pages_total,u.cancel_requested, u.id IS NOT NULL AS cancellable FROM parse_jobs j LEFT JOIN parse_uploads u ON j.id=u.id WHERE j.case_id=? AND j.status IN ('queued','running','interrupted') ORDER BY j.created_at DESC LIMIT 20",(case_id,))]
  findings=[dict(x) for x in c.execute('SELECT f.* FROM findings f LEFT JOIN finding_lifecycle l ON l.finding_id=f.id WHERE f.case_id=? AND COALESCE(l.active,1)=1',(case_id,))]
  runs=[dict(x) for x in c.execute('SELECT * FROM runs WHERE case_id=? ORDER BY created DESC LIMIT 1',(case_id,))]
  for f in findings:f['evidence']=json.loads(f['evidence'])
  for r in runs:r['trace']=json.loads(r['trace'])
  return {'case':dict(item),'lot_scope':scope,'files':files,'findings':findings,'runs':runs,'model_ready':bool(os.getenv('OPENAI_API_KEY')),'file_failures':failures,'parse_jobs':jobs}
@router.put('/api/cases/{case_id}/lot-scope')
def set_project_lot_scope(case_id:str,payload:dict):
 from backend.demo.service import guard as guard_demo
 guard_demo(case_id)
 mode=payload.get('mode');lot=str(payload.get('lot_id','')).strip()
 if mode not in ('single','multi','unknown') or len(lot)>100:raise HTTPException(422,'标段范围无效')
 if mode!='single':lot=''
 if mode=='single' and not lot:lot='__whole_project__'
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  old=c.execute('SELECT mode,lot_id FROM project_lot_scope WHERE case_id=?',(case_id,)).fetchone()
  if not old or (old['mode'],old['lot_id'])!=(mode,lot):
   c.execute('INSERT INTO project_lot_scope(case_id,mode,lot_id) VALUES(?,?,?) ON CONFLICT(case_id) DO UPDATE SET mode=excluded.mode,lot_id=excluded.lot_id',(case_id,mode,lot))
   c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
 return {'mode':mode,'lot_id':lot}

@router.post('/api/cases/{case_id}/files')
async def upload(case_id:str,files:list[UploadFile]=File(...),background:bool=False):
 from backend.demo.service import guard as guard_demo
 from backend.ingestion import upload_jobs
 guard_demo(case_id)
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
 if background and len(files)!=1:raise HTTPException(422,'后台导入每次仅接收一份材料')
 results=[]
 for file in files:
  value=await upload_jobs.enqueue(case_id,file)
  if background or 'error' in value:results.append(value);continue
  await asyncio.to_thread(upload_jobs.process,value['task_id'])
  while True:
   state=upload_jobs.status(case_id,value['task_id'])
   if state['status'] in ('completed','failed','cancelled','interrupted'):break
   await asyncio.sleep(.2)
  results.append(state['result'])
 return results

@router.post('/api/cases/{case_id}/files/stream',status_code=202)
async def upload_stream(case_id:str,request:Request,name:str=Query(min_length=1,max_length=200)):
 from backend.demo.service import guard as guard_demo
 from backend.ingestion.upload_jobs import enqueue_stream
 guard_demo(case_id)
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
 return await enqueue_stream(case_id,name,request.stream())

@router.get('/api/cases/{case_id}/parse-jobs/{job_id}')
def parse_job(case_id:str,job_id:str):
 from backend.ingestion.upload_jobs import status
 try:return status(case_id,job_id)
 except LookupError:raise HTTPException(404,'解析任务不存在')

@router.post('/api/cases/{case_id}/parse-jobs/{job_id}/resume')
def resume_parse_job(case_id:str,job_id:str):
 from backend.ingestion.upload_jobs import resume
 try:return resume(case_id,job_id)
 except LookupError:raise HTTPException(404,'解析任务不存在')
 except ValueError as exc:raise HTTPException(409,str(exc))

@router.delete('/api/cases/{case_id}/parse-jobs/{job_id}')
def cancel_parse_job(case_id:str,job_id:str):
 from backend.ingestion.upload_jobs import cancel
 try:return cancel(case_id,job_id)
 except LookupError:raise HTTPException(404,'解析任务不存在')

@router.delete('/api/cases/{case_id}/failures/{failure_id}')
def delete_upload_failure(case_id:str,failure_id:str):
 from backend.demo.service import guard as guard_demo
 guard_demo(case_id)
 with db() as c:
  row=c.execute('SELECT id FROM upload_failures WHERE id=? AND case_id=?',(failure_id,case_id)).fetchone()
  if not row:raise HTTPException(404,'失败记录不存在')
  c.execute('DELETE FROM upload_failures WHERE id=? AND case_id=?',(failure_id,case_id))
 return {'ok':True,'id':failure_id}

@router.post('/api/files/{fid}/parse')
async def reparse_file(fid:str):
 if not re.fullmatch(r'[0-9a-f]{12}',fid):raise HTTPException(404,'文件不存在')
 with db() as c:
  row=c.execute('SELECT id,sha,kind,case_id,name FROM files WHERE id=?',(fid,)).fetchone()
  exists=c.execute('SELECT 1 FROM document_parses WHERE file_id=?',(fid,)).fetchone()
 if exists:raise HTTPException(409,'材料已有解析结果，不会覆盖')
 source=ROOT/'data'/fid
 if not row or source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to((ROOT/'data').resolve()):raise HTTPException(404,'文件不存在')
 from backend.ingestion.limits import file_hash
 if await asyncio.to_thread(file_hash,source)!=row['sha']:raise HTTPException(409,'原件哈希不匹配，无法重新解析')
 def parse():
  from backend.s9.jobs import _compute_lock
  from backend.ingestion.structured import parse_pdf
  with _compute_lock,parse_semaphore.lock:
   return parse_pdf(source) if row['kind']=='.pdf' else parse_structured(source.read_bytes(),row['kind'])
 try:
  parsed=await asyncio.to_thread(parse)
  with db() as c:
   c.execute('INSERT INTO document_parses VALUES(?,?,?,?,?)',(fid,'p2-structured-2-sourceboundaries',json.dumps(parsed['blocks'],ensure_ascii=False),json.dumps(parsed['cells'],ensure_ascii=False),json.dumps(parsed['quality_flags'],ensure_ascii=False)))
   c.execute('UPDATE files SET content=? WHERE id=?',(json.dumps(parsed['pages'],ensure_ascii=False),fid))
   c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(row['case_id'],))
  from backend.ingestion.auto_label import apply_labels,record_failure
  try:annotation=apply_labels(row['case_id'],fid,row['name'],parsed)
  except Exception:annotation=record_failure(row['case_id'],fid)
  return {'status':'ok','blocks':len(parsed['blocks']),'cells':len(parsed['cells']),'auto_annotation':annotation}
 except Exception:raise HTTPException(422,'解析失败，请检查材料格式')

@router.get('/api/files/{fid}/parse')
def file_parse(fid:str):
 if not re.fullmatch(r'[0-9a-f]{12}',fid):raise HTTPException(404,'文件不存在')
 with db() as c:r=c.execute('SELECT * FROM document_parses WHERE file_id=?',(fid,)).fetchone()
 if not r:raise HTTPException(404,'暂无结构化解析结果')
 return {'file_id':fid,'version':r['parser_version'],'blocks':json.loads(r['blocks_json']),'cells':json.loads(r['cells_json']),'quality_flags':json.loads(r['quality_json'])}

@router.delete('/api/cases/{case_id}/files/{file_id}')
def delete_file(case_id:str,file_id:str):
 from backend.demo.service import guard as guard_demo
 from backend.db import database
 from backend.db.case_purge import _open as _open_aux, _checkpoint as _wal_checkpoint, _unlink as _safe_unlink, _clean_auxiliary
 guard_demo(case_id)
 if not re.fullmatch(r'[0-9a-f]{12}',file_id):raise HTTPException(404,'文件不存在')
 data_root=Path(database.DATA_DIR).resolve()
 orphan_regions=set()
 agent_threads=set()
 with db() as c:
  c.execute('PRAGMA secure_delete=ON')
  c.execute('BEGIN IMMEDIATE')
  c.execute('PRAGMA defer_foreign_keys=ON')
  if not c.execute('SELECT 1 FROM files WHERE id=? AND case_id=?',(file_id,case_id)).fetchone():
   raise HTTPException(404,'文件不存在')
  existing_tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
  for table,states in (('s9_jobs',('queued','running','paused')),('agent_runs',('queued','running','waiting_input','recoverable')),('material_analysis_jobs',('queued','running')),('parse_jobs',('queued','running'))):
   if table in existing_tables:
    placeholders=','.join('?' for _ in states)
    if c.execute(f'SELECT 1 FROM "{table}" WHERE case_id=? AND status IN ({placeholders}) LIMIT 1',(case_id,*states)).fetchone():
     raise HTTPException(409,'当前项目有进行中的解析或调查任务，请等待完成或取消后再删除材料')
  if 'material_sources' in existing_tables:
   orphan_regions={r[0] for r in c.execute("SELECT DISTINCT json_extract(payload_json,'$.image_hash') FROM material_sources WHERE kind='region' AND case_id=? AND file_id=?",(case_id,file_id)) if r[0]}
  if 'agent_runs' in existing_tables:
   agent_threads={r[0] for r in c.execute('SELECT thread_id FROM agent_runs WHERE case_id=?',(case_id,)) if r[0]}
  ev_ids=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE case_id=? AND file_id=?',(case_id,file_id))] if 'evidence_records' in existing_tables else []
  if ev_ids:
   ph=','.join('?' for _ in ev_ids)
   for tbl in ('confirmed_bidder_names','confirmed_bidder_identifiers','auto_bidder_names','auto_bidder_identifiers','quote_counterevidence'):
    if tbl in existing_tables:c.execute(f'DELETE FROM "{tbl}" WHERE evidence_id IN ({ph})',ev_ids)
  for tbl in existing_tables:
   if tbl=='files':continue
   cols={r[1] for r in c.execute(f'PRAGMA table_info("{tbl}")')}
   if 'file_id' in cols:
    if 'case_id' in cols:c.execute(f'DELETE FROM "{tbl}" WHERE case_id=? AND file_id=?',(case_id,file_id))
    else:c.execute(f'DELETE FROM "{tbl}" WHERE file_id=?',(file_id,))
  for tbl in ('parse_page_checkpoints','parse_uploads','parse_jobs'):
   if tbl in existing_tables:
    col='job_id' if tbl=='parse_page_checkpoints' else 'id'
    c.execute(f'DELETE FROM "{tbl}" WHERE {col}=?',(file_id,))
  # Purge stale screening & deep-investigation snapshots for this case so no excerpts
  # or derived conclusions from the deleted file survive or affect future runs.
  for parent,key,children in (
   ('agent_runs','run_id',('agent_events','agent_task_queue','agent_tool_receipts','agent_model_receipts','agent_budget_batches','agent_budget_reservations','material_explorations')),
   ('s9_jobs','job_id',('s9_batches','s9_publications')),
   ('case_finding_versions','version_id',('finding_reviews',)),
   ('findings','finding_id',('finding_versions',)),
  ):
   if parent in existing_tables:
    for child in children:
     if child in existing_tables:
      c.execute(f'DELETE FROM "{child}" WHERE "{key}" IN (SELECT id FROM "{parent}" WHERE case_id=?)',(case_id,))
  for stale_tbl in ('findings','finding_lifecycle','finding_history','review_history','case_finding_versions','runs','s9_jobs','material_publications','material_analysis_jobs','material_index_versions','material_search_versions','investigation_assessments','investigation_assessment_history','agent_runs','case_reports'):
   if stale_tbl in existing_tables:
    cols={r[1] for r in c.execute(f'PRAGMA table_info("{stale_tbl}")')}
    if 'case_id' in cols:c.execute(f'DELETE FROM "{stale_tbl}" WHERE case_id=?',(case_id,))
  for cache in ('deterministic_cache','s9_pair_results','material_vectors'):
   if cache in existing_tables:c.execute(f'DELETE FROM "{cache}"')
  if 's9_text_objects' in existing_tables:
   if 's9_batches' in existing_tables:
    c.execute("""WITH RECURSIVE retained(id) AS (
     SELECT DISTINCT j.value FROM s9_batches b, json_tree(b.result_json) j WHERE j.key='$ref' AND j.type='text'
     UNION
     SELECT j.value FROM retained r JOIN s9_text_objects o ON o.id=r.id, json_tree(o.payload_json) j WHERE j.key='$ref' AND j.type='text'
    ) DELETE FROM s9_text_objects WHERE id NOT IN (SELECT id FROM retained)""")
   else:
    c.execute('DELETE FROM s9_text_objects')
  if 'material_sources' in existing_tables and orphan_regions:
   still_used={r[0] for r in c.execute("SELECT DISTINCT json_extract(payload_json,'$.image_hash') FROM material_sources WHERE kind='region'") if r[0]}
   orphan_regions-=still_used
  c.execute('DELETE FROM files WHERE id=? AND case_id=?',(file_id,case_id))
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
 with db() as c:
  try:_wal_checkpoint(c)
  except OSError:pass
 source=data_root/file_id
 if source.exists() and not source.is_symlink() and source.resolve().is_relative_to(data_root):
  source.unlink(missing_ok=True)
 staging=data_root/'parse-staging'/file_id
 if staging.exists() and not staging.is_symlink() and staging.resolve().is_relative_to(data_root):
  staging.unlink(missing_ok=True)
 if orphan_regions and (data_root/'material-regions').is_dir():
  _safe_unlink(data_root/'material-regions',orphan_regions,'[0-9a-f]{64}')
 for aux_name in ('s9-text-index.sqlite','agent-checkpoints.sqlite'):
  aux_path=data_root/aux_name
  if aux_path.is_file() and not aux_path.is_symlink():
   try:
    with _open_aux(aux_path) as ac:
     aux_tables={r[0] for r in ac.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    _clean_auxiliary(aux_path,aux_tables,agent_threads)
   except Exception:pass
 return {'status':'deleted','file_id':file_id}

@router.get('/api/files/{fid}')
def file(fid:str,download:bool=False):
 with db() as c:row=c.execute('SELECT name,kind FROM files WHERE id=?',(fid,)).fetchone()
 source = ROOT / 'data' / fid
 if not re.fullmatch(r'[0-9a-f]{12}',fid) or not row or source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to((ROOT / 'data').resolve()): raise HTTPException(404,'文件不存在')
 return FileResponse(source,media_type={'.pdf':'application/pdf','.doc':'application/msword','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.xls':'application/vnd.ms-excel','.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.bmp':'image/bmp','.tif':'image/tiff','.tiff':'image/tiff'}.get(row['kind'],'application/octet-stream'),filename=row['name'],content_disposition_type='attachment' if download else 'inline')

@router.get('/api/files/{fid}/image-preview')
def image_preview(fid:str):
 from backend.ingestion.structured import normalized_image,IMAGE_EXTENSIONS
 if not re.fullmatch(r'[0-9a-f]{12}',fid):raise HTTPException(404,'文件不存在')
 with db() as c:row=c.execute('SELECT sha,kind FROM files WHERE id=?',(fid,)).fetchone()
 path=ROOT/'data'/fid
 if not row or row['kind'] not in IMAGE_EXTENSIONS or path.is_symlink() or not path.is_file():raise HTTPException(404,'图片不存在')
 raw=path.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=row['sha']:raise HTTPException(409,'原件哈希不匹配')
 try:
  img,_=normalized_image(raw,row['kind']);buf=io.BytesIO();img.save(buf,format='PNG');img.close()
  return Response(content=buf.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})
 except ValueError:raise HTTPException(422,'图片无法解码')

@router.post('/api/cases/{case_id}/run',status_code=202)
def run(case_id:str):
 # Historical clients enter the same persistent queue as the current UI.
 from backend.api.agent import start
 return start(case_id)
@router.patch('/api/findings/{fid}')
def review(fid:str,payload:dict):
 status=payload.get('status')
 if status not in ['待复核','已确认','已排除']:raise HTTPException(400,'无效状态')
 with db() as c:
  if not c.execute('UPDATE findings SET status=? WHERE id=?',(status,fid)).rowcount:raise HTTPException(404,'线索不存在')
 return {'status':status}

@router.post('/api/cases/{case_id}/auto-annotate')
async def auto_annotate_existing(case_id:str,after:str=''):
 from backend.ingestion.auto_label import apply_labels,record_failure
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  rows=c.execute("SELECT f.id,f.name,f.sha,p.blocks_json,p.cells_json,p.quality_json FROM files f LEFT JOIN document_parses p ON p.file_id=f.id JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? AND f.id>? ORDER BY f.id LIMIT 101",(case_id,after)).fetchall()
 next_cursor=rows[99]['id'] if len(rows)>100 else None
 rows=rows[:100]
 results=[]
 from backend.ingestion.limits import file_valid
 for row in rows:
  path=ROOT/'data'/row['id']
  if not re.fullmatch('[0-9a-f]{12}',row['id']) or not file_valid(path,row['sha']):
   results.append({'file_id':row['id'],'needs_review':True,'reasons':['原件缺失或哈希不符']});continue
  if row['blocks_json'] is None:
   try:reparsed=await reparse_file(row['id']);annotation=reparsed['auto_annotation']
   except HTTPException:annotation=record_failure(case_id,row['id'])
   results.append({'file_id':row['id'],**annotation});continue
  parsed={'blocks':json.loads(row['blocks_json']),'cells':json.loads(row['cells_json']),'quality_flags':json.loads(row['quality_json'])}
  try:annotation=apply_labels(case_id,row['id'],row['name'],parsed)
  except Exception:annotation=record_failure(case_id,row['id'])
  results.append({'file_id':row['id'],**annotation})
 return {'results':results,'next_cursor':next_cursor}
