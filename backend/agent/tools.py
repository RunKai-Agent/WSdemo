"""Allow-listed case-scoped tools with idempotent receipts."""
import hashlib,json,time
from pydantic import BaseModel,Field
from typing import Literal
from backend.db import db
from backend.tools.service import load_case,quote_rows,screen_case
from backend.tools.text_compare import compare_documents
from backend.tools.pricing import compare_quotes
from backend.tools.entities import extract_links
from backend.agent import store

class Action(BaseModel):
 tool: Literal['inspect_evidence','compare_documents','check_template_overlap','analyze_quote_pattern','extract_and_link_entities','screen_history','request_materials','finish']
 evidence_id: str=''
 file_a: str=''
 file_b: str=''
 reason: str=Field(default='',max_length=500)
 missing: str=Field(default='',max_length=500)


def execute(run_id,action:Action):
 run=store.check_run(run_id);case_id=run['case_id'];revision=run['material_revision']
 args=action.model_dump(exclude={'reason','missing'});key=hashlib.sha256(json.dumps([revision,args],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
 with db() as c:cached=c.execute('SELECT result_json FROM agent_tool_receipts WHERE run_id=? AND request_key=?',(run_id,key)).fetchone()
 if cached:
  store.emit(run_id,'tool_cached',{'tool':action.tool,'request_key':key});return json.loads(cached['result_json'])
 store.reserve_tool(run_id);started=time.monotonic();result={}
 if action.tool=='inspect_evidence':
  with db() as c:r=c.execute('SELECT id,file_id,source_location,excerpt,content_hash FROM evidence_records WHERE id=? AND case_id=?',(action.evidence_id,case_id)).fetchone()
  if not r:result={'status':'error','reason':'证据不存在或不属于当前案件'}
  else:
   r=dict(r);r['source_location']=json.loads(r['source_location']);r['excerpt_truncated']=len(r['excerpt'])>1600;r['excerpt']=r['excerpt'][:1600];result={'status':'ok','evidence':r}
 elif action.tool in {'compare_documents','check_template_overlap','analyze_quote_pattern','extract_and_link_entities'}:
  got_revision,docs=load_case(case_id)
  if got_revision!=revision:raise InterruptedError('materials_changed')
  files={d['id']:d for d in docs}
  if action.tool in {'compare_documents','check_template_overlap','analyze_quote_pattern'}:
   a=files.get(action.file_a);b=files.get(action.file_b)
   if not a or not b or a['id']==b['id'] or not a['bidder_id'] or not b['bidder_id'] or a['bidder_id']==b['bidder_id']:
    result={'status':'error','reason':'材料不属于当前案件或投标主体无效'}
   elif action.tool=='analyze_quote_pattern':
    if a['role']!='quote' or b['role']!='quote':result={'status':'error','reason':'必须选择报价材料'}
    else:
     rows_a,wa=quote_rows(a);rows_b,wb=quote_rows(b);r=compare_quotes(rows_a,rows_b,revision);r.warnings.extend(wa+wb);result=r.model_dump()
   elif a['role']!='bid' or b['role']!='bid':result={'status':'error','reason':'必须选择投标材料'}
   else:
    templates=[x for d in docs if d['role']=='tender_template' for x in d['blocks']]
    result=compare_documents(a['blocks'],b['blocks'],templates,revision).model_dump()
  else:
   bids=[d for d in docs if d['role']=='bid'];result=extract_links(bids,revision).model_dump() if bids else {'status':'needs_input','reason':'缺少投标材料'}
 elif action.tool=='screen_history':
  response=screen_case(case_id);results=[r for r in response['results'] if r['tool']=='screen_history'];result={'status':'ok' if results and all(r['status']=='ok' for r in results) else 'needs_input','results':results}
 else:result={'status':'error','reason':'工具未开放'}
 elapsed=int((time.monotonic()-started)*1000)
 with db() as c:c.execute('INSERT OR IGNORE INTO agent_tool_receipts(run_id,request_key,tool_name,result_json,args_json) VALUES(?,?,?,?,?)',(run_id,key,action.tool,json.dumps(result,ensure_ascii=False),json.dumps(args,ensure_ascii=False)))
 store.emit(run_id,'tool_result',{'tool':action.tool,'status':result.get('status'),'duration_ms':elapsed,'request_key':key})
 return result
