"""Allow-listed case-scoped tools with idempotent receipts."""
import hashlib,json,time,re
from pydantic import BaseModel,Field
from typing import Literal
from backend.db import db
from backend.tools.redaction import redact_identifiers
from backend.tools.service import load_case,quote_rows,screen_case,quote_counterevidence,apply_quote_counterevidence
from backend.tools.text_compare import compare_documents
from backend.tools.pricing import compare_quotes
from backend.tools.quote_diagnostics import party
from backend.tools.entities import extract_links
from backend.agent import store

class Action(BaseModel):
 tool: Literal['inspect_evidence','compare_documents','check_template_overlap','analyze_quote_pattern','extract_and_link_entities','screen_history','screen_participation','inspect_company_mentions','compare_file_metadata','screen_bid_handlers','screen_management_members','inspect_mixed_documents','request_materials','finish']
 evidence_id: str=''
 file_a: str=''
 file_b: str=''
 reason: str=Field(default='',max_length=500)
 missing: str=Field(default='',max_length=500)


def validate_pair_sources(case_id,result):
 from backend.agent.graph import verify_id
 hashes={}
 if any(not verify_id(case_id,eid,hashes) for eid in result.get('evidence_ids',[])):
  result.update(status='error',metrics={},findings_candidates=[],evidence_ids=[],coverage={'complete':False},warnings=['原件或来源校验失败，请核对材料后重跑'])
  if result.get('contract'):result['contract'].update(state='failed',label='计算失败',candidate_count=None,evidence_refs=[],coverage={'complete':False})
 return result

def execute(run_id,action:Action):
 run=store.check_run(run_id);case_id=run['case_id'];revision=run['material_revision']
 args=action.model_dump(exclude={'reason','missing'});key=hashlib.sha256(json.dumps([revision,args],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
 with db() as c:cached=c.execute('SELECT result_json FROM agent_tool_receipts WHERE run_id=? AND request_key=?',(run_id,key)).fetchone()
 if cached:
  store.emit(run_id,'tool_cached',{'tool':action.tool,'request_key':key});result=json.loads(cached['result_json']);return validate_pair_sources(case_id,result) if action.tool in ('compare_documents','check_template_overlap','analyze_quote_pattern') else result
 store.reserve_tool(run_id);started=time.monotonic();result={}
 if action.tool=='inspect_evidence':
  if action.evidence_id.startswith(('business:','metadata:','s8platform:')):
   from backend.tools.business_screen import read_business_source
   from backend.tools.file_metadata import read_metadata_source
   from backend.api.s8_platform import read_s8_platform_source
   source=read_business_source(case_id,action.evidence_id) or read_metadata_source(case_id,action.evidence_id) or read_s8_platform_source(case_id,action.evidence_id)
   result={'status':'ok','evidence':source} if source else {'status':'error','reason':'业务记录不存在或不属于当前案件'}
   r=None
  else:
   with db() as c:r=c.execute('SELECT id,file_id,source_location,excerpt,content_hash FROM evidence_records WHERE id=? AND case_id=?',(action.evidence_id,case_id)).fetchone()
  if action.evidence_id.startswith(('business:','metadata:','s8platform:')):pass
  elif not r:result={'status':'error','reason':'证据不存在或不属于当前案件'}
  else:
   from backend.agent.graph import verify_id
   if not verify_id(case_id,action.evidence_id,{}):result={'status':'error','reason':'原文来源已失效或原件被更改'}
   else:
    r=dict(r);r['source_location']=json.loads(r['source_location']);r['excerpt_truncated']=len(r['excerpt'])>1600;r['excerpt']=redact_identifiers(r['excerpt'][:1600]);result={'status':'ok','evidence':r}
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
    elif not a.get('lot_id') or a['lot_id']!=b.get('lot_id'):result={'status':'needs_input','tool':'analyze_quote_pattern','inputs':{'a':a['id'],'b':b['id']},'warnings':['报价材料标段未确认或不一致，未进行报价比较']}
    else:
     rows_a,wa=quote_rows(a);rows_b,wb=quote_rows(b);counter=quote_counterevidence(case_id);rows_a=apply_quote_counterevidence(rows_a,counter);rows_b=apply_quote_counterevidence(rows_b,counter);r=compare_quotes(rows_a,rows_b,revision,parties={'a':party(a),'b':party(b)});r.inputs={'a':a['id'],'b':b['id']};r.warnings.extend(wa+wb);result=r.model_dump()
   elif a['role']!='bid' or b['role']!='bid':result={'status':'error','reason':'必须选择投标材料'}
   else:
    templates=[x for d in docs if d['role']=='tender_template' for x in d['blocks']]
    result=compare_documents(a['blocks'],b['blocks'],templates,revision).model_dump();result['inputs']={'a':a['id'],'b':b['id']}
  else:
   bids=[d for d in docs if d['role']=='bid'];result=extract_links(bids,revision).model_dump() if bids else {'status':'needs_input','reason':'缺少投标材料'}
 elif action.tool=='compare_file_metadata':
  results=[r for r in screen_case(case_id)['results'] if r['tool']=='compare_file_metadata'];result=results[0] if results else {'status':'needs_input','warnings':['缺少可比较文件']}
 elif action.tool=='inspect_company_mentions':
  results=[r for r in screen_case(case_id)['results'] if r['tool']=='inspect_company_mentions']
  result=results[0] if results else {'status':'needs_input','warnings':['未确认主体名称']}
 elif action.tool in {'screen_bid_handlers','screen_management_members','inspect_mixed_documents'}:
  results=[r for r in screen_case(case_id)['results'] if r['tool']==action.tool];result=results[0] if results else {'status':'needs_input'}
 elif action.tool=='screen_participation':
  from backend.tools.business_screen import business_screen
  result=business_screen(case_id,revision)
 elif action.tool=='screen_history':
  response=screen_case(case_id);results=[r for r in response['results'] if r['tool']=='screen_history'];result={'status':'ok' if results and all(r['status']=='ok' for r in results) else 'needs_input','results':results}
 else:result={'status':'error','reason':'工具未开放'}
 if action.tool in ('compare_documents','check_template_overlap','analyze_quote_pattern'):validate_pair_sources(case_id,result)
 from backend.s9.results import describe
 from backend.s9.jobs import snapshot
 with db() as contract_db:manifest=snapshot(contract_db,case_id)
 describe(result,manifest['files'],revision)
 elapsed=int((time.monotonic()-started)*1000)
 with db() as c:c.execute('INSERT OR IGNORE INTO agent_tool_receipts(run_id,request_key,tool_name,result_json,args_json) VALUES(?,?,?,?,?)',(run_id,key,action.tool,json.dumps(result,ensure_ascii=False),json.dumps(args,ensure_ascii=False)))
 store.emit(run_id,'tool_result',{'tool':action.tool,'status':result.get('status'),'duration_ms':elapsed,'request_key':key})
 return result
