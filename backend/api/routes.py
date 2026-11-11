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
  return {'status':'ok','database':'ok','model':'configured' if os.getenv('OPENAI_API_KEY') else 'not_configured'}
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
 with db() as c:return [dict(x) for x in c.execute('SELECT * FROM cases ORDER BY created DESC')]
@router.post('/api/cases')
def create(payload:dict):
 name=str(payload.get('name','')).strip()
 if not name: raise HTTPException(400,'请输入项目名称')
 id=uuid.uuid4().hex[:12]
 with db() as c:c.execute('INSERT INTO cases VALUES(?,?,?)',(id,name,datetime.now(timezone.utc).isoformat()))
 return {'id':id,'name':name}
@router.get('/api/cases/{case_id}')
def case(case_id:str):
 with db() as c:
  item=c.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone()
  if not item:raise HTTPException(404,'项目不存在')
  files=[dict(x) for x in c.execute('SELECT f.id,f.name,f.sha,f.kind,f.content,m.role,m.bidder_id,(SELECT basis FROM quote_basis_history q WHERE q.file_id=f.id ORDER BY id DESC LIMIT 1) AS quote_basis FROM files f LEFT JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=?',(case_id,))]
  for f in files:
   pages=json.loads(f.pop('content')); f['parse_status']='extracted' if any(p.get('text','').strip() for p in pages) else 'no_text'; f['page_count']=len(pages)
  failures=[dict(x) for x in c.execute('SELECT id,name,reason,created_at FROM upload_failures WHERE case_id=? ORDER BY created_at DESC LIMIT 50',(case_id,))]
  jobs=[dict(x) for x in c.execute("SELECT id,name,status,pages_done,pages_total FROM parse_jobs WHERE case_id=? AND status IN ('queued','running','interrupted') ORDER BY created_at DESC LIMIT 20",(case_id,))]
  findings=[dict(x) for x in c.execute('SELECT f.* FROM findings f LEFT JOIN finding_lifecycle l ON l.finding_id=f.id WHERE f.case_id=? AND COALESCE(l.active,1)=1',(case_id,))]
  runs=[dict(x) for x in c.execute('SELECT * FROM runs WHERE case_id=? ORDER BY created DESC LIMIT 1',(case_id,))]
  for f in findings:f['evidence']=json.loads(f['evidence'])
  for r in runs:r['trace']=json.loads(r['trace'])
  return {'case':dict(item),'files':files,'findings':findings,'runs':runs,'model_ready':bool(os.getenv('OPENAI_API_KEY')),'file_failures':failures,'parse_jobs':jobs}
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
  with db() as c:c.execute('INSERT INTO parse_jobs(id,case_id,name,status) VALUES(?,?,?,?)',(job_id,case_id,f.filename[:200],'queued'))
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
     c.execute('INSERT INTO document_parses VALUES(?,?,?,?,?)',(fid,'p2-structured-1',json.dumps(parsed['blocks'],ensure_ascii=False),json.dumps(parsed['cells'],ensure_ascii=False),json.dumps(parsed['quality_flags'],ensure_ascii=False)))
     c.execute("UPDATE parse_jobs SET status='completed' WHERE id=?",(job_id,))
   except Exception:
    path.unlink(missing_ok=True);raise
   results.append({'name':f.filename,'pages':len(pages),'warning':'未识别到文本，请检查扫描清晰度' if not any(x['text'].strip() for x in pages) else None})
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
  row=c.execute('SELECT id,sha,kind FROM files WHERE id=?',(fid,)).fetchone()
  exists=c.execute('SELECT 1 FROM document_parses WHERE file_id=?',(fid,)).fetchone()
 if exists:raise HTTPException(409,'材料已有解析结果，不会覆盖')
 source=ROOT/'data'/fid
 if not row or source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to((ROOT/'data').resolve()):raise HTTPException(404,'文件不存在')
 raw=await asyncio.to_thread(source.read_bytes)
 if hashlib.sha256(raw).hexdigest()!=row['sha']:raise HTTPException(409,'原件哈希不匹配，无法重新解析')
 try:
  async with parse_semaphore:parsed=await asyncio.to_thread(parse_structured,raw,row['kind'])
  with db() as c:c.execute('INSERT INTO document_parses VALUES(?,?,?,?,?)',(fid,'p2-structured-1',json.dumps(parsed['blocks'],ensure_ascii=False),json.dumps(parsed['cells'],ensure_ascii=False),json.dumps(parsed['quality_flags'],ensure_ascii=False)))
  return {'status':'ok','blocks':len(parsed['blocks']),'cells':len(parsed['cells'])}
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
 return FileResponse(source,media_type={'.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg'}.get(row['kind'],'application/octet-stream'),filename=row['name'],content_disposition_type='inline')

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
