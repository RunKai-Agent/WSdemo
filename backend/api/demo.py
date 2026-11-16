from pathlib import Path
import hashlib
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from backend.demo import service
router=APIRouter()
def invoke(fn,*args):
 try:return fn(*args)
 except service.DemoError as exc:raise HTTPException(409,service.ERRORS.get(str(exc),'演示暂不可用，请稍后重试。')) from None
 except LookupError:raise HTTPException(404,'演示项目或任务不存在。') from None
 except HTTPException:raise
 except Exception:raise HTTPException(503,'演示暂不可用，请稍后重试。') from None
@router.get('/api/demo/catalog')
def catalog():return invoke(service.catalog)
@router.post('/api/demo/import',status_code=202)
def create():return invoke(service.status,invoke(service.start))
@router.get('/api/demo/jobs/{ident}')
def status(ident:str):return invoke(service.status,ident)
@router.post('/api/demo/jobs/{ident}/retry',status_code=202)
def retry(ident:str):return invoke(service.status,invoke(service.retry,ident))
@router.post('/api/demo/jobs/{ident}/cancel')
def cancel(ident:str):return invoke(service.cancel,ident)
@router.post('/api/cases/{case_id}/demo/supplement',status_code=202)
def supplement(case_id:str):return invoke(service.status,invoke(service.start,'supplement',case_id))
@router.get('/api/cases/{case_id}/demo')
def case_demo(case_id:str):
 service.install()
 with service.db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在。')
  demo=c.execute('SELECT 1 FROM user_demo_cases WHERE case_id=?',(case_id,)).fetchone()
  task=c.execute('SELECT id FROM user_demo_jobs WHERE case_id=? ORDER BY updated_at DESC LIMIT 1',(case_id,)).fetchone() if demo else None
 return {'is_demo':bool(demo),'job':invoke(service.status,task[0]) if task else None}
@router.get('/api/demo/download/{kind}')
def download(kind:str):
 if kind not in ('docx','text','explanation'):raise HTTPException(404,'演示文件不存在。')
 m,_=invoke(service.catalog_data)
 if kind=='explanation':p=service.ASSETS/'演示材料处理说明.txt'
 else:p=service.ASSETS/m['exports'][kind]['name']
 if p.is_symlink() or not p.is_file():raise HTTPException(503,'演示文件暂不可用。')
 return FileResponse(p,filename=p.name,media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document' if kind=='docx' else 'text/plain; charset=utf-8',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
