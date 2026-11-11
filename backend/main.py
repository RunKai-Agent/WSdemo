"""Application entry point."""
import os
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

if os.environ.get("BIAOZHENG_TESTING") != "1":
    initialize()
    initialize_agent()
    mark_recoverable()
    with db() as c:
        c.execute("UPDATE parse_jobs SET status='interrupted' WHERE status IN ('queued','running')")
app = FastAPI(title='标证 · 围串标调查工作台')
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

@app.exception_handler(Exception)
async def safe_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={'detail':'服务内部错误，请检查本地配置'})
