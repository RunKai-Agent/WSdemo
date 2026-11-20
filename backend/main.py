"""Application entry point."""
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from backend.config import ROOT
from backend.db import initialize, db
from backend.api.routes import router
from backend.api.p3 import router as p3_router
from backend.api.agent import router as agent_router
from backend.api.reviews import router as reviews_router
from backend.api.reports import router as reports_router
from backend.api.business_records import router as business_records_router
from backend.api.quote_review import router as quote_review_router
from backend.api.s8_records import router as s8_records_router
from backend.api.s8_platform import router as s8_platform_router
from backend.agent.store import initialize_agent
from backend.jobs.agent import mark_recoverable

if os.getenv('BIAOZHENG_DEPLOYMENT')=='1' and os.getenv('BIAOZHENG_TESTING')=='1':
    raise RuntimeError('部署环境禁止测试模式')

if os.environ.get("BIAOZHENG_TESTING") != "1":
    initialize()
    initialize_agent()
    from backend.material_analysis.store import install as initialize_materials
    initialize_materials()
    mark_recoverable()
    with db() as c:
        c.execute("UPDATE parse_jobs SET status='interrupted' WHERE status IN ('queued','running') AND id NOT IN (SELECT id FROM parse_uploads)")
from backend.api.s9_jobs import router as s9_jobs_router
from backend.s9.jobs import start_worker,stop_worker

@asynccontextmanager
async def lifespan(app):
    from backend.security import initialize as initialize_security
    initialize_security()
    from backend.db.case_purge import purge_pending
    purge_pending()
    from backend.demo.service import start_worker as start_demo,stop_worker as stop_demo
    from backend.material_analysis.jobs import start_worker as start_materials,stop_worker as stop_materials
    from backend.ingestion.upload_jobs import start_worker as start_uploads,stop_worker as stop_uploads
    start_worker();start_demo();start_materials();start_uploads()
    try:yield
    finally:stop_materials();stop_demo();stop_worker();stop_uploads()

app = FastAPI(title='围串标识别',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
from backend.security import router as security_router,protect
app.include_router(security_router)
app.include_router(s9_jobs_router)
from backend.api.s9_results import router as s9_results_router
app.include_router(s9_results_router)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
if (ROOT / 'frontend' / 'dist').is_dir():
    app.mount('/workspace', StaticFiles(directory=ROOT / 'frontend' / 'dist'), name='workspace')
app.include_router(router)
app.include_router(p3_router)
app.include_router(agent_router)
app.include_router(reviews_router)
app.include_router(reports_router)
app.include_router(business_records_router)
app.include_router(quote_review_router)
app.include_router(s8_records_router)
app.include_router(s8_platform_router)
from backend.api.overview import router as overview_router
app.include_router(overview_router)
from backend.api.material_analysis import router as materials_router
app.include_router(materials_router)
from backend.api.demo import router as demo_router
app.include_router(demo_router)
from backend.api.evidence_preview import router as evidence_preview_router
app.include_router(evidence_preview_router)

@app.middleware('http')
async def hide_deleted_cases(request:Request,call_next):
    parts=request.url.path.strip('/').split('/')
    case_id=None
    deleting=request.method=='DELETE' and len(parts)==3 and parts[:2]==['api','cases']
    with db() as c:
        if len(parts)>=3 and parts[:2]==['api','cases']:
            case_id=parts[2]
        elif len(parts)>=3 and parts[0]=='api' and parts[1] in _case_children:
            table,key=_case_children[parts[1]]
            row=c.execute(f'SELECT case_id FROM {table} WHERE {key}=?',(parts[2],)).fetchone()
            case_id=row['case_id'] if row else None
        elif len(parts)>=4 and parts[:3]==['api','demo','jobs']:
            row=c.execute('SELECT case_id FROM user_demo_jobs WHERE id=?',(parts[3],)).fetchone()
            case_id=row['case_id'] if row else None
        if case_id and not deleting and (
            case_id in _deleting or c.execute('SELECT 1 FROM deleted_cases WHERE case_id=?',(case_id,)).fetchone()
        ):
            return JSONResponse(status_code=404,content={'detail':'项目不存在'})
    if not case_id or request.method in ('GET','HEAD','OPTIONS'):
        return await call_next(request)
    if deleting:
        if _case_writes.get(case_id) or case_id in _deleting:
            return JSONResponse(status_code=409,content={'detail':'项目正在处理，请稍后重试。'})
        _deleting.add(case_id)
        try:return await call_next(request)
        finally:_deleting.remove(case_id)
    _case_writes[case_id]=_case_writes.get(case_id,0)+1
    try:return await call_next(request)
    finally:
        _case_writes[case_id]-=1
        if not _case_writes[case_id]:del _case_writes[case_id]

_case_children={
    'files':('files','id'),'runs':('agent_runs','id'),'reports':('report_snapshots','id'),
    'findings':('findings','id'),'finding-versions':('case_finding_versions','id'),
}
_case_writes={}
_deleting=set()

from backend.demo.middleware import protect_preparing_demo
app.middleware('http')(protect_preparing_demo)

# Registered last so authentication executes before any business database lookup.
app.middleware('http')(protect)

@app.exception_handler(Exception)
async def safe_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={'detail':'服务内部错误，请检查本地配置'})


from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
@app.exception_handler(RequestValidationError)
async def safe_validation(request:Request,exc:RequestValidationError):
    if request.url.path.startswith('/api/demo/') or '/overview' in request.url.path:
        return JSONResponse(status_code=422,content={'detail':'请求内容无效，请检查后重试。'})
    if request.url.path.startswith('/api/auth/'):
        return JSONResponse(status_code=422,content={'detail':'登录信息格式无效'})
    return await request_validation_exception_handler(request,exc)
