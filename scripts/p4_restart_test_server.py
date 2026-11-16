"""Dedicated, isolated restart-test server; mock model, never production data."""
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
def fake(run_id,instruction,context):
 store.reserve_model(run_id)
 if instruction.startswith('独立核对'):
  return {'reviews':[{'hypothesis_id':o['hypothesis_id'],'valid':True,'reason':'合成模型分支验证'} for o in context.get('outcomes',[])]}
 if '返回JSON：' in instruction:
  ids=context.get('support_evidence_ids',[])
  sources=context.get('source_excerpts',{})
  deposits=any('投标保证金' in text for text in sources.values())
  outcomes=[{'hypothesis_id':h['id'],'status':'supported','reason':'合成回单明确记载同一付款账户支出投标保证金；未连接银行','facts':[{'evidence_id':eid,'quote':text} for eid,text in sources.items()],'normal_checks':[{'evidence_id':eid,'quote':text} for eid,text in sources.items()],'remaining':[]} for h in context.get('hypotheses',[])] if deposits else []
  return {'claims':[{'text':'合成线索需要复核','evidence_ids':[ids[0]]}] if ids else [],'missing':[],'outcomes':outcomes}
 if instruction.startswith('作为独立复核员'):
  if context.get('bid_pairs') and 'check_template_overlap' in context['allowed_tools']:
   a,b=context['bid_pairs'][0];return {'tool':'check_template_overlap','file_a':a,'file_b':b}
  for item in context.get('screen',[]):
   if item.get('count') and item['tool'] in context['allowed_tools']:return {'tool':item['tool']}
  return {'tool':'finish'}
 actions=context.get('actions',[])
 if not actions:
  eid=next(e for item in context['screen'] for e in item.get('evidence_ids',[]))
  return {'tool':'inspect_evidence','evidence_id':eid}
 if not any(x['tool']=='request_materials' for x in actions):return {'tool':'request_materials','missing':'请确认测试材料'}
 return {'tool':'finish'}
graph.call_json=fake
uvicorn.run(app,host='127.0.0.1',port=18766,log_level='warning')
