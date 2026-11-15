import hashlib,json
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from backend.db import db
from backend.reports.service import create,render_html,render_pdf
router=APIRouter()
class ReportRequest(BaseModel):
 synthetic:bool=False
@router.post('/api/cases/{case_id}/reports',status_code=201)
def generate(case_id:str,body:ReportRequest):
 try:return create(case_id,body.synthetic)
 except LookupError as e:raise HTTPException(404,str(e))
 except ValueError as e:raise HTTPException(409,str(e))
 except RuntimeError as e:raise HTTPException(503,str(e))
@router.get('/api/cases/{case_id}/reports')
def list_reports(case_id:str):
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  return [dict(x) for x in c.execute('SELECT id,material_revision,review_revision,snapshot_hash,created_at FROM report_snapshots WHERE case_id=? ORDER BY rowid DESC',(case_id,))]
@router.get('/api/reports/{report_id}/{format}')
def get_report(report_id:str,format:str,view:str='reading'):
 if format not in ('html','pdf','snapshot'):raise HTTPException(404,'格式不存在')
 if view not in ('reading','original'):raise HTTPException(422,'报告视图不存在')
 with db() as c:r=c.execute('SELECT * FROM report_snapshots WHERE id=?',(report_id,)).fetchone()
 if not r:raise HTTPException(404,'报告不存在')
 if hashlib.sha256(r['snapshot_json'].encode()).hexdigest()!=r['snapshot_hash']:raise HTTPException(409,'报告快照校验失败')
 if format=='snapshot':return json.loads(r['snapshot_json'])
 if view=='original':content=r['html_blob'] if format=='html' else r['pdf_blob']
 else:
  snapshot=json.loads(r['snapshot_json'])
  content=render_html(snapshot,r['snapshot_hash'],report_id) if format=='html' else render_pdf(snapshot,r['snapshot_hash'])
 return Response(content=content,media_type='text/html; charset=utf-8' if format=='html' else 'application/pdf',headers={'Content-Disposition':f'inline; filename="report-{report_id}.{format}"','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'"})
