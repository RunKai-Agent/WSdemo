"""Isolated authenticated acceptance host; never production files or model calls."""
import os,json,sqlite3,shutil,hashlib
from pathlib import Path
os.environ['BIAOZHENG_TESTING']='1'
os.environ['BIAOZHENG_FORCE_AUTH']='1'
port=int(os.environ.get('OVERVIEW_TEST_PORT','18825'))
os.environ['BIAOZHENG_PUBLIC_ORIGIN']=f'http://127.0.0.1:{port}'
os.environ['BIAOZHENG_ALLOW_HTTP_LOCAL']='1'
root=Path(os.environ['OVERVIEW_TEST_ROOT']);root.mkdir(exist_ok=True);data=root/'data';data.mkdir(exist_ok=True)
source=os.environ.get('OVERVIEW_BASELINE_ROOT')
if source and not (data/'cases.db').exists():
 src=Path(source);a=sqlite3.connect('file:'+str(src/'data/cases.db')+'?mode=ro',uri=True);b=sqlite3.connect(data/'cases.db');a.backup(b);b.close()
 for fid,sha in a.execute('SELECT id,sha FROM files'):
  p=src/'data'/fid
  if p.is_file():
   assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
   shutil.copy2(p,data/fid)
 a.close()
import uvicorn
from backend.main import app
from backend.db import database
import backend.api.routes as routes
import backend.tools.service as tools
import backend.ingestion.lot_scope as lots
import backend.agent.graph as graph
from backend.agent.store import initialize_agent
from backend.security import password_hash

database.DATA_DIR=data;database.DB_PATH=data/'cases.db';routes.ROOT=root;tools.ROOT=root;lots.ROOT=root;graph.DATA_DIR=data
(root/'frontend').mkdir(exist_ok=True)
if not (root/'frontend/dist').exists():(root/'frontend/dist').symlink_to(Path(__file__).resolve().parent.parent/'frontend/dist')
def forbid(*args,**kwargs):raise AssertionError('Acceptance must not call a model')
graph.call_json=forbid
import backend.agent.model as agent_model
agent_model.call_json=forbid
database.initialize();initialize_agent()
p=data/'demo-auth.json';p.write_text(json.dumps({'username':'acceptance','password_hash':password_hash('acceptance-password-123'),'generation':'acceptance-only'}));p.chmod(0o600)
from backend.demo import service as demo
original_step=demo.process_once
def controlled_step():return False if (root/'pause-demo').exists() else original_step()
demo.process_once=controlled_step
uvicorn.run(app,host='127.0.0.1',port=port,log_level='error',access_log=False)
