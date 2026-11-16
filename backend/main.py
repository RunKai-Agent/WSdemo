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
from backend.api.demo import router as demo_router
from backend.api.inference import router as inference_router
from backend.agent.store import initialize_agent
from backend.jobs.agent import mark_recoverable

if os.environ.get("BIAOZHENG_TESTING") != "1":
    initialize()
    initialize_agent()
    mark_recoverable()
    with db() as c:
        c.execute("UPDATE parse_jobs SET status='interrupted' WHERE status IN ('queued','running')")
from backend.api.s9_jobs import router as s9_jobs_router
from backend.s9.jobs import start_worker,stop_worker

@asynccontextmanager
async def lifespan(app):
    start_worker()
    try:yield
    finally:stop_worker()

app = FastAPI(title='围串标识别',lifespan=lifespan)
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
app.include_router(demo_router)
app.include_router(inference_router)

@app.middleware('http')
async def hide_deleted_cases(request:Request,call_next):
    # The project remains in the local database as a recoverable record.
    parts=request.url.path.strip('/').split('/')
    case_id=None
    with db() as c:
        if len(parts)>=3 and parts[:2]==['api','cases']:
            case_id=parts[2]
        elif len(parts)>=3 and parts[:2] in (['api','files'],['api','runs'],['api','reports']):
            table={'files':'files','runs':'agent_runs','reports':'report_snapshots'}[parts[1]]
            row=c.execute(f'SELECT case_id FROM {table} WHERE id=?',(parts[2],)).fetchone()
            case_id=row['case_id'] if row else None
        if case_id and c.execute('SELECT 1 FROM deleted_cases WHERE case_id=?',(case_id,)).fetchone():
            return JSONResponse(status_code=404,content={'detail':'项目不存在'})
    return await call_next(request)

@app.exception_handler(Exception)
async def safe_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={'detail':'服务内部错误，请检查本地配置'})
