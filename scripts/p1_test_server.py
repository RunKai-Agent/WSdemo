"""Isolated browser-test server. Never uses the user's case database."""
import os
import tempfile
from pathlib import Path
import uvicorn
import backend.db.database as database
import backend.api.routes as routes
import backend.tools.service as tools_service
import os
os.environ['BIAOZHENG_TESTING']='1'
from backend.main import app

original=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory(prefix='biaozheng-p1-') as tmp:
 root=Path(tmp)
 (root/'data').mkdir()
 (root/'frontend').mkdir()
 (root/'frontend'/'dist').symlink_to(original/'frontend'/'dist',target_is_directory=True)
 database.DATA_DIR=root/'data'
 database.DB_PATH=root/'cases.db'
 routes.ROOT=root
 tools_service.ROOT=root
 database.initialize()
 uvicorn.run(app,host='127.0.0.1',port=18765,log_level='warning')
