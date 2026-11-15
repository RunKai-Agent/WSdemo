"""Isolated, authenticated browser acceptance host using the real configured model."""
import os,secrets
from pathlib import Path
os.environ['BIAOZHENG_TESTING']='1';os.environ['BIAOZHENG_FORCE_AUTH']='1'
os.environ['BIAOZHENG_PUBLIC_ORIGIN']='http://127.0.0.1:18785';os.environ['BIAOZHENG_ALLOW_HTTP_LOCAL']='1'
import uvicorn,json
from backend.db import database
from backend.agent import graph,store
from backend.api import routes
from backend.tools import service
from backend.ingestion import lot_scope
from backend.main import app
from backend import security
from fastapi.staticfiles import StaticFiles
root=Path(os.environ['DEMO_ACCEPTANCE_ROOT']);(root/'data').mkdir(parents=True,exist_ok=True);dist=Path(os.environ['DEMO_ACCEPTANCE_DIST'])
(root/'frontend').mkdir(exist_ok=True)
if not (root/'frontend/dist').exists():(root/'frontend/dist').symlink_to(dist,target_is_directory=True)
database.DB_PATH=root/'data/cases.db';database.DATA_DIR=root/'data';graph.DATA_DIR=root/'data';routes.ROOT=root;service.ROOT=root;lot_scope.ROOT=root
password=os.environ['DEMO_ACCEPTANCE_PASSWORD'];p=root/'data/demo-auth.json'
p.write_text(json.dumps({'username':'demo','password_hash':security.password_hash(password),'generation':secrets.token_hex(16)}));p.chmod(0o600)
database.initialize();store.initialize_agent();security.initialize()
for route in app.routes:
 if getattr(route,'path',None)=='/workspace':route.app=StaticFiles(directory=dist)
uvicorn.run(app,host='127.0.0.1',port=18785,log_level='error',access_log=False)
