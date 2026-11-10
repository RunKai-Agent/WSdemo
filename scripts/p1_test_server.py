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
 from backend.agent.store import initialize_agent
 initialize_agent()
 import backend.agent.graph as agent_graph
 agent_graph.DATA_DIR=root/'data'
 if os.environ.get('BIAOZHENG_FAKE_MODEL')=='1':
  from backend.agent import store
  def fake_model(run_id,instruction,context):
   store.reserve_model(run_id)
   if instruction.startswith('返回JSON'):
    ids=context.get('support_evidence_ids',[])
    return {'claims':[{'text':'合成样本线索，需人工复核','evidence_ids':[ids[0]]}] if ids else [],'missing':[]}
   if instruction.startswith('作为独立复核员'):
    pair=context.get('bid_pairs',[])
    return {'tool':'check_template_overlap','file_a':pair[0][0],'file_b':pair[0][1],'reason':'模拟模型反证'} if pair else {'tool':'finish'}
   if context.get('actions'):return {'tool':'finish','reason':'模拟模型结束'}
   ids=[eid for x in context.get('screen',[]) for eid in x.get('evidence_ids',[])]
   return {'tool':'inspect_evidence','evidence_id':ids[0],'reason':'模拟模型核验'} if ids else {'tool':'request_materials','missing':'模拟测试缺材料'}
  agent_graph.call_json=fake_model
 uvicorn.run(app,host='127.0.0.1',port=18765,log_level='warning')
