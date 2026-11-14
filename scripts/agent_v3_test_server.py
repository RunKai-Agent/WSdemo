"""Isolated acceptance host using the configured real model (no fake adapter)."""
import os
from pathlib import Path
os.environ['BIAOZHENG_TESTING']='1'
import uvicorn
import backend.db.database as database
import backend.api.routes as routes
import backend.tools.service as service
import backend.ingestion.lot_scope as lot_scope
import backend.agent.graph as graph
from backend.agent.store import initialize_agent
from backend.main import app
from fastapi.staticfiles import StaticFiles
root=Path(os.environ['AGENT_ACCEPTANCE_ROOT']);(root/'data').mkdir(parents=True,exist_ok=True);(root/'frontend').mkdir(exist_ok=True)
dist=Path(os.environ['AGENT_ACCEPTANCE_DIST'])
if not (root/'frontend/dist').exists():(root/'frontend/dist').symlink_to(dist,target_is_directory=True)
for route in app.routes:
 if getattr(route,'path',None)=='/workspace':route.app=StaticFiles(directory=dist)
database.DATA_DIR=root/'data';database.DB_PATH=root/'cases.db';routes.ROOT=root;service.ROOT=root;lot_scope.ROOT=root;graph.DATA_DIR=root/'data'
database.initialize();initialize_agent()
uvicorn.run(app,host='127.0.0.1',port=int(os.environ.get('AGENT_ACCEPTANCE_PORT','18776')),log_level='error',access_log=False)
