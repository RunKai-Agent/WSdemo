"""Isolated S9 lifecycle/browser test host, never production data or model calls."""
import os
os.environ['BIAOZHENG_TESTING']='1'
from pathlib import Path
import uvicorn
import backend.db.database as database
import backend.api.routes as routes
import backend.tools.service as service
import backend.ingestion.lot_scope as lot_scope
import backend.agent.graph as graph
from backend.agent.store import initialize_agent
from backend.main import app
if os.getenv('BIAOZHENG_TEST_FRONTEND_DIST'):
 from fastapi.staticfiles import StaticFiles
 for route in app.routes:
  if getattr(route,'path',None)=='/workspace':route.app=StaticFiles(directory=os.environ['BIAOZHENG_TEST_FRONTEND_DIST'])
root=Path(os.environ['S9_TEST_ROOT']);(root/'data').mkdir(parents=True,exist_ok=True);(root/'frontend').mkdir(exist_ok=True)
dist=root/'frontend/dist'
if not dist.exists():dist.symlink_to(Path(os.environ['BIAOZHENG_TEST_FRONTEND_DIST']) if os.environ.get('BIAOZHENG_TEST_FRONTEND_DIST') else Path(__file__).resolve().parent.parent/'frontend/dist',target_is_directory=True)
database.DATA_DIR=root/'data';database.DB_PATH=root/'cases.db';routes.ROOT=root;service.ROOT=root;lot_scope.ROOT=root;graph.DATA_DIR=root/'data'
database.initialize();initialize_agent()
uvicorn.run(app,host='127.0.0.1',port=int(os.environ.get('S9_TEST_PORT','18768')),log_level='error')
