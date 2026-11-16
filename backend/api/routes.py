import os, io, json, hashlib, re, uuid, asyncio
from pathlib import Path
from datetime import datetime, timezone
from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, Response
from pypdf import PdfReader
from openpyxl import load_workbook
from backend.config import ROOT
from backend.db import db
from backend.db.findings import persist_findings
from backend.agent.legacy_graph import graph
from backend.ingestion.structured import parse_structured

router = APIRouter()
parse_semaphore = asyncio.Semaphore(1)

@router.get('/api/health')
def health():
 try:
  with db() as c: c.execute('SELECT 1').fetchone()
  from backend.tools.assessment_contract import VERSION as business_version
  from backend.s9.results import VERSION as result_version
  return {'business_contract':business_version,'result_contract':result_version,'status':'ok','database':'ok','model':'configured' if os.getenv('OPENAI_API_KEY') else 'not_configured'}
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
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if c.execute("SELECT 1 FROM s9_jobs WHERE case_id=? AND status IN ('queued','running','paused')",(case_id,)).fetchone():raise HTTPException(409,'项目有活动初筛任务，请先取消')
  if not c.execute('SELECT 1 FROM cases WHERE id=? AND NOT EXISTS (SELECT 1 FROM deleted_cases WHERE case_id=?)',(case_id,case_id)).fetchone():raise HTTPException(404,'项目不存在')
  if c.execute("SELECT 1 FROM agent_runs WHERE case_id=? AND status IN ('queued','running','waiting_input','recoverable')",(case_id,)).fetchone():raise HTTPException(409,'项目有未结束的调查，请先取消调查')
  if c.execute("SELECT 1 FROM parse_jobs WHERE case_id=? AND status IN ('queued','running')",(case_id,)).fetchone():raise HTTPException(409,'项目材料正在导入，请等待处理完成')
  c.execute('INSERT INTO deleted_cases(case_id) VALUES(?)',(case_id,))
 return {'status':'deleted','retained_locally':True}

@router.post('/api/cases')
def create(payload:dict):
 name=str(payload.get('name','')).strip()
 if not name: raise HTTPException(400,'请输入项目名称')
 id=uuid.uuid4().hex[:12]
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  c.execute('INSERT INTO cases VALUES(?,?,?)',(id,name,datetime.now(timezone.utc).isoformat()))
  c.execute('INSERT INTO case_display_numbers(case_id) VALUES(?)',(id,))
  seq=c.execute('SELECT sequence FROM case_display_numbers WHERE case_id=?',(id,)).fetchone()['sequence']
 return {'id':id,'name':name,'display_number':f'WS-{seq:04d}'}
@router.get('/api/cases/{case_id}')
def case(case_id:str):
 with db() as c:
  item=c.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone()
  if not item:raise HTTPException(404,'项目不存在')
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
    reasons=annotation.get('reasons',[])
    if f['role']!='unconfirmed':reasons=[x for x in reasons if x!='材料类型未识别或存在冲突']
    if f['bidder_id']:reasons=[x for x in reasons if x!='投标人未识别或存在冲突']
    reasons=[x for x in reasons if x!='报价表明确表头']
    reasons=[x for x in reasons if x!='标段未识别或存在冲突']
    if f['role'] in ('bid','quote'):
     if scope['mode']=='multi' and not f['lot_id']:reasons.append('请选择材料所属标段')
     if scope['mode']=='single' and f['lot_id'] and scope['lot_id'] not in ('__whole_project__',f['lot_id']):reasons.append('材料标段与项目标段不一致')
    if f['quote_basis']:reasons=[x for x in reasons if x!='报价口径未明确']
    if annotation.get('manual_confirmed'):reasons=[x for x in reasons if x!='投标人来自文件名，请核对']
    annotation['reasons']=reasons;annotation['needs_review']=any(x!='报价表明确表头' for x in reasons)
  failures=[dict(x) for x in c.execute('SELECT id,name,reason,created_at FROM upload_failures WHERE case_id=? ORDER BY created_at DESC LIMIT 50',(case_id,))]
  jobs=[dict(x) for x in c.execute("SELECT id,name,status,pages_done,pages_total FROM parse_jobs WHERE case_id=? AND status IN ('queued','running','interrupted') ORDER BY created_at DESC LIMIT 20",(case_id,))]
  findings=[dict(x) for x in c.execute('SELECT f.* FROM findings f LEFT JOIN finding_lifecycle l ON l.finding_id=f.id WHERE f.case_id=? AND COALESCE(l.active,1)=1',(case_id,))]
  runs=[dict(x) for x in c.execute('SELECT * FROM runs WHERE case_id=? ORDER BY created DESC LIMIT 1',(case_id,))]
  for f in findings:f['evidence']=json.loads(f['evidence'])
  for r in runs:r['trace']=json.loads(r['trace'])
  return {'case':dict(item),'lot_scope':scope,'files':files,'findings':findings,'runs':runs,'model_ready':bool(os.getenv('OPENAI_API_KEY')),'file_failures':failures,'parse_jobs':jobs}
@router.put('/api/cases/{case_id}/lot-scope')
def set_project_lot_scope(case_id:str,payload:dict):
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
async def upload(case_id:str,files:list[UploadFile]=File(...)):
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
 results=[]
 def failed(name,reason):
  with db() as c: c.execute('INSERT INTO upload_failures(id,case_id,name,reason) VALUES(?,?,?,?)',(uuid.uuid4().hex[:12],case_id,name[:200],reason))
  results.append({'name':name,'error':reason})
 for f in files:
  raw=await f.read(15*1024*1024+1)
  if len(raw)>15*1024*1024:failed(f.filename,'文件超过 15 MB');continue
  ext=Path(f.filename).suffix.lower(); pages=[]
  job_id=uuid.uuid4().hex[:12]
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if c.execute('SELECT 1 FROM deleted_cases WHERE case_id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
   c.execute('INSERT INTO parse_jobs(id,case_id,name,status) VALUES(?,?,?,?)',(job_id,case_id,f.filename[:200],'queued'))
  def progress(done,total):
   with db() as c:c.execute('UPDATE parse_jobs SET pages_done=?,pages_total=? WHERE id=?',(done,total,job_id))
  try:
   if ext=='.pdf':
    try: incoming_pages=len(PdfReader(io.BytesIO(raw)).pages)
    except Exception: raise ValueError('PDF 无法读取或已加密')
    with db() as c:
     existing=c.execute("SELECT content FROM files WHERE case_id=? AND kind='.pdf'",(case_id,)).fetchall()
    total=sum(len(json.loads(r['content'])) for r in existing)
    if total+incoming_pages>300: raise ValueError('项目 PDF 总页数超过 300 页')
   async with parse_semaphore:
    with db() as c:c.execute("UPDATE parse_jobs SET status='running' WHERE id=?",(job_id,))
    parsed=await asyncio.to_thread(parse_structured,raw,ext,progress)
   pages=parsed['pages']
   with db() as c:
    existing=c.execute("SELECT content FROM files WHERE case_id=? AND kind='.pdf'",(case_id,)).fetchall()
   total=sum(len(json.loads(r['content'])) for r in existing)
   if ext=='.pdf' and total+len(pages)>300: raise ValueError('项目 PDF 总页数超过 300 页')
   sha=hashlib.sha256(raw).hexdigest(); fid=uuid.uuid4().hex[:12]
   path=ROOT/'data'/fid
   with db() as c: duplicate=c.execute('SELECT id FROM files WHERE sha=? LIMIT 1',(sha,)).fetchone()
   previous=ROOT/'data'/duplicate['id'] if duplicate and re.fullmatch(r'[0-9a-f]{12}',duplicate['id']) else None
   if previous and not previous.is_symlink() and previous.is_file() and hashlib.sha256(previous.read_bytes()).hexdigest()==sha: os.link(previous,path)
   else: path.write_bytes(raw)
   try:
    with db() as c:
     c.execute('INSERT INTO files VALUES(?,?,?,?,?,?)',(fid,case_id,f.filename,sha,json.dumps(pages,ensure_ascii=False),ext))
     c.execute('INSERT INTO document_parses VALUES(?,?,?,?,?)',(fid,'p2-structured-2-sourceboundaries',json.dumps(parsed['blocks'],ensure_ascii=False),json.dumps(parsed['cells'],ensure_ascii=False),json.dumps(parsed['quality_flags'],ensure_ascii=False)))
     c.execute("UPDATE parse_jobs SET status='completed' WHERE id=?",(job_id,))
   except Exception:
    path.unlink(missing_ok=True);raise
   from backend.ingestion.auto_label import apply_labels,record_failure
   try:annotation=apply_labels(case_id,fid,f.filename,parsed)
   except Exception:annotation=record_failure(case_id,fid)
   results.append({'name':f.filename,'pages':len(pages),'auto_annotation':annotation,'warning':'未识别到文本，请检查扫描清晰度' if not any(x['text'].strip() for x in pages) else None})
  except ValueError as e:
   with db() as c:c.execute("UPDATE parse_jobs SET status='failed' WHERE id=?",(job_id,))
   failed(f.filename,str(e))
  except Exception:
   with db() as c:c.execute("UPDATE parse_jobs SET status='failed' WHERE id=?",(job_id,))
   failed(f.filename,'文件解析失败，请检查文件格式')
 return results
@router.post('/api/files/{fid}/parse')
async def reparse_file(fid:str):
 if not re.fullmatch(r'[0-9a-f]{12}',fid):raise HTTPException(404,'文件不存在')
 with db() as c:
  row=c.execute('SELECT id,sha,kind,case_id,name FROM files WHERE id=?',(fid,)).fetchone()
  exists=c.execute('SELECT 1 FROM document_parses WHERE file_id=?',(fid,)).fetchone()
 if exists:raise HTTPException(409,'材料已有解析结果，不会覆盖')
 source=ROOT/'data'/fid
 if not row or source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to((ROOT/'data').resolve()):raise HTTPException(404,'文件不存在')
 raw=await asyncio.to_thread(source.read_bytes)
 if hashlib.sha256(raw).hexdigest()!=row['sha']:raise HTTPException(409,'原件哈希不匹配，无法重新解析')
 try:
  async with parse_semaphore:parsed=await asyncio.to_thread(parse_structured,raw,row['kind'])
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

@router.get('/api/files/{fid}')
def file(fid:str):
 with db() as c:row=c.execute('SELECT name,kind FROM files WHERE id=?',(fid,)).fetchone()
 source = ROOT / 'data' / fid
 if not re.fullmatch(r'[0-9a-f]{12}',fid) or not row or source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to((ROOT / 'data').resolve()): raise HTTPException(404,'文件不存在')
 return FileResponse(source,media_type={'.pdf':'application/pdf','.doc':'application/msword','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg'}.get(row['kind'],'application/octet-stream'),filename=row['name'],content_disposition_type='inline')

@router.get('/api/files/{fid}/image-preview')
def image_preview(fid:str):
 from backend.ingestion.structured import normalized_image
 if not re.fullmatch(r'[0-9a-f]{12}',fid):raise HTTPException(404,'文件不存在')
 with db() as c:row=c.execute('SELECT sha,kind FROM files WHERE id=?',(fid,)).fetchone()
 path=ROOT/'data'/fid
 if not row or row['kind'] not in ('.png','.jpg','.jpeg') or path.is_symlink() or not path.is_file():raise HTTPException(404,'图片不存在')
 raw=path.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=row['sha']:raise HTTPException(409,'原件哈希不匹配')
 try:
  img,_=normalized_image(raw,row['kind']);buf=io.BytesIO();img.save(buf,format='PNG');img.close()
  return Response(content=buf.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})
 except ValueError:raise HTTPException(422,'图片无法解码')

@router.post('/api/cases/{case_id}/run')
def run(case_id:str):
 with db() as c:files=[dict(x) for x in c.execute('SELECT * FROM files WHERE case_id=?',(case_id,))]
 if len(files)<2:raise HTTPException(400,'请至少上传两个文件')
 try:result=graph.invoke({'case_id':case_id,'files':files})
 except Exception:raise HTTPException(502,'模型调用或分析失败，请检查服务配置与网络')
 status='Agent 已研判' if result.get('decision') else ('无相似线索' if os.getenv('OPENAI_API_KEY') else '规则分析完成，未配置模型')
 run_id=uuid.uuid4().hex[:12]
 with db() as c:
  c.execute('INSERT INTO runs VALUES(?,?,?,?,?)',(run_id,case_id,status,json.dumps(result['trace'],ensure_ascii=False),datetime.now(timezone.utc).isoformat()))
  persist_findings(c,case_id,run_id,result['findings'])
 return {'status':status,'count':len(result['findings'])}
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
 for row in rows:
  path=ROOT/'data'/row['id']
  if not re.fullmatch('[0-9a-f]{12}',row['id']) or path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha']:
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
