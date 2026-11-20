"""Isolated local browser acceptance; no paid calls or production data."""
import os,shutil
from pathlib import Path

os.environ['BIAOZHENG_TESTING']='1'
os.environ['BIAOZHENG_FORCE_AUTH']='1'
os.environ['BIAOZHENG_ALLOW_HTTP_LOCAL']='1'
port=int(os.environ['RECTIFICATION_PORT'])
os.environ['BIAOZHENG_PUBLIC_ORIGIN']=f'http://127.0.0.1:{port}'
root=Path(os.environ['RECTIFICATION_ROOT']).resolve()
data=root/'data'
data.mkdir(parents=True,exist_ok=True)
(root/'frontend/dist').mkdir(parents=True,exist_ok=True)
shutil.copy2(Path(__file__).resolve().parent.parent/'frontend/dist/index.html',root/'frontend/dist/index.html')
os.environ.pop('OPENAI_API_KEY',None)
from backend.main import app
from backend.db import database
from backend.api import routes
from backend.tools import service
from backend.ingestion import lot_scope
from backend.agent import graph,store,model
from backend import security
from backend.material_analysis import store as material_store
database.DATA_DIR=data;database.DB_PATH=data/'cases.db'
routes.ROOT=root;service.ROOT=root;lot_scope.ROOT=root;graph.DATA_DIR=data
database.initialize();store.initialize_agent();material_store.install()
def forbid_model(*args,**kwargs):
    raise AssertionError('Local acceptance must not call a model')
graph.call_json=forbid_model;model.call_json=forbid_model
# Synthetic credential fixture; session, login and CSRF use the real API.
credential={'username':'acceptance','password_hash':security.password_hash('acceptance-local-only-123'),'generation':'rectification-local'}
security.credentials=lambda:credential
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=port,log_level='error',access_log=False)
