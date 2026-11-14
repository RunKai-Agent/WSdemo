"""Dedicated, isolated restart-test server; configured real model, never production data."""
import os
from pathlib import Path
os.environ['BIAOZHENG_TESTING']='1'
import uvicorn
import backend.db.database as database
import backend.api.routes as routes
import backend.tools.service as service
from backend.main import app
if os.getenv('BIAOZHENG_TEST_FRONTEND_DIST'):
 from fastapi.staticfiles import StaticFiles
 for route in app.routes:
  if getattr(route,'path',None)=='/workspace':route.app=StaticFiles(directory=os.environ['BIAOZHENG_TEST_FRONTEND_DIST'])
from backend.agent import store
import backend.agent.graph as graph
root=Path(os.environ['BIAOZHENG_RESTART_TEST_ROOT'])
(root/'data').mkdir(parents=True,exist_ok=True)
(root/'frontend').mkdir(exist_ok=True)
dist=root/'frontend'/'dist'
if not dist.exists():dist.symlink_to(Path(os.getenv('BIAOZHENG_TEST_FRONTEND_DIST',str(Path(__file__).resolve().parent.parent/'frontend'/'dist'))),target_is_directory=True)
database.DATA_DIR=root/'data';database.DB_PATH=root/'cases.db';routes.ROOT=root;service.ROOT=root;graph.DATA_DIR=root/'data'
database.initialize();store.initialize_agent()
@app.middleware('http')
async def record_test_cursor(request,call_next):
 if request.url.path.endswith('/events'):
  with (root/'event-cursors.txt').open('a',encoding='utf-8') as f:f.write((request.headers.get('last-event-id') or '-')+'\n')
 return await call_next(request)
uvicorn.run(app,host='127.0.0.1',port=18766,log_level='warning',access_log=False)
