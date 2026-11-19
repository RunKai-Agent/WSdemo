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
 tool: Literal['read_quote_table','list_evidence','inspect_observations','inspect_evidence','compare_documents','check_template_overlap','analyze_quote_pattern','extract_and_link_entities','screen_history','screen_participation','inspect_company_mentions','compare_file_metadata','screen_bid_handlers','screen_management_members','inspect_mixed_documents','screen_deposit_sources','request_materials','finish','search_materials','inspect_material_relations','inspect_material_source']
 hypothesis_id:str=Field(default='',max_length=100)
 question:str=Field(default='',max_length=500)
 offset:int=Field(default=0,ge=0)
 evidence_id: str=''
 file_a: str=''
 file_b: str=''
 reason: str=Field(default='',max_length=500)
 missing: str=Field(default='',max_length=500)
 query:str=Field(default='',max_length=500)


def validate_pair_sources(case_id,result):
 from backend.agent.graph import verify_id
 hashes={}
 refs=set(result.get('evidence_ids',[]))
 if result.get('evidence',{}).get('id'):refs.add(result['evidence']['id'])
 for nested in result.get('results',[]):refs.update(nested.get('evidence_ids',[]))
 for observation in result.get('observations',[]):refs.update(observation.get('evidence_ids',[]))
 if any(not verify_id(case_id,eid,hashes) for eid in refs):
  result.update(status='error',metrics={},findings_candidates=[],evidence_ids=[],coverage={'complete':False},warnings=['原件或来源校验失败，请核对材料后重跑'])
  result.pop('evidence',None);result.pop('observations',None);result.pop('results',None)
  if result.get('contract'):result['contract'].update(state='failed',label='计算失败',candidate_count=None,evidence_refs=[],coverage={'complete':False})
 return result

def execute(run_id,action:Action):
 run=store.check_run(run_id);case_id=run['case_id'];revision=run['material_revision']
 args=action.model_dump(exclude={'reason','missing','hypothesis_id','question'});key=hashlib.sha256(json.dumps([revision,args],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
 with db() as c:cached=c.execute('SELECT result_json FROM agent_tool_receipts WHERE run_id=? AND request_key=?',(run_id,key)).fetchone()
 if cached:
  store.emit(run_id,'tool_cached',{'tool':action.tool,'request_key':key});result=json.loads(cached['result_json']);return validate_pair_sources(case_id,result)
 from backend.agent.shared_screen import current_screen
 if action.tool in ('compare_documents','check_template_overlap','analyze_quote_pattern','extract_and_link_entities'):
  shared=current_screen(case_id,revision)
  expected='compare_documents' if action.tool=='check_template_overlap' else action.tool
  match=next((g for g in (shared or {}).get('results',[]) if g.get('tool')==expected and (expected=='extract_and_link_entities' or {g.get('inputs',{}).get('a'),g.get('inputs',{}).get('b')}=={action.file_a,action.file_b})),None)
  if match is not None:
   result=validate_pair_sources(case_id,{**match,'reused_snapshot':shared['snapshot_key']})
   with db() as c:c.execute('INSERT OR IGNORE INTO agent_tool_receipts(run_id,request_key,tool_name,result_json,args_json) VALUES(?,?,?,?,?)',(run_id,key,action.tool,json.dumps(result,ensure_ascii=False),json.dumps(args,ensure_ascii=False)))
   store.emit(run_id,'tool_result',{'tool':action.tool,'status':result.get('status'),'reused_snapshot':True});return result
 store.reserve_tool(run_id);started=time.monotonic();result={}
 if action.tool=='search_materials':
  from backend.material_analysis.investigation import search
  result=search(case_id,action.query,action.offset);result.update(status='ok',tool=action.tool)
 elif action.tool=='inspect_material_relations':
  from backend.material_analysis.index import fact_index,relations
  result=fact_index(case_id,revision,action.query,action.offset);linked=relations(case_id,revision,action.query,action.offset);result['items']+=linked['items'];result['evidence_ids']=list(dict.fromkeys(result['evidence_ids']+linked['evidence_ids']));result['total']+=linked['total'];result['next_offset']=max((n for n in (result.get('next_offset'),linked.get('next_offset')) if n is not None),default=None);result.update(status='ok',tool=action.tool)
 elif action.tool in ('inspect_material_source','inspect_evidence') and action.evidence_id.startswith('material:'):
  from backend.material_analysis.store import read_source,text
  try:
   value=read_source(case_id,action.evidence_id)
   original=text(case_id,action.evidence_id)
  except (LookupError,ValueError,OSError):
   result={'status':'error','reason':'材料来源不存在或原件暂无法校验'}
  else:
   end=min(len(original),action.offset+1600)
   result={'status':'ok','tool':action.tool,'evidence_ids':[action.evidence_id],
    'evidence':{'id':action.evidence_id,'excerpt':original[action.offset:end],'source_kind':value['kind'],
                'offset':action.offset,'next_offset':end if end<len(original) else None}}
 elif action.tool=='list_evidence':
  from backend.agent.shared_screen import current_screen
  shared=current_screen(case_id,revision)
  from backend.agent.shared_screen import valid_case_sources
  ids=sorted(set(valid_case_sources(case_id))|{eid for group in (shared or {}).get('results',[]) for eid in group.get('evidence_ids',[])})
  if action.query or action.file_a:
   with db() as c:
    matched={r['id'] for r in c.execute("SELECT e.id FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE e.case_id=? AND (?='' OR e.file_id=?) AND (?='' OR e.excerpt LIKE ? OR f.name LIKE ?)",(case_id,action.file_a,action.file_a,action.query,'%'+action.query+'%','%'+action.query+'%'))}
   ids=[eid for eid in ids if eid in matched]
  result={'status':'ok' if shared else 'needs_input','evidence_ids':ids[action.offset:action.offset+20],'total':len(ids),'next_offset':action.offset+20 if action.offset+20<len(ids) else None}
  with db() as c:
   result['items']=[{'id':eid,**dict(r),'excerpt':redact_identifiers(r['excerpt'][:160])} for eid in result['evidence_ids'] if (r:=c.execute('SELECT e.file_id,f.name,e.excerpt FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone())]
 elif action.tool=='inspect_observations':
  from backend.agent.shared_screen import current_screen
  shared=current_screen(case_id,revision)
  values=(shared or {}).get('assessment',{}).get('observations',[])
  result={'status':'ok' if shared else 'needs_input','observations':values[action.offset:action.offset+5],'offset':action.offset,'total':len(values),'next_offset':action.offset+5 if action.offset+5<len(values) else None}
 elif action.tool in ('inspect_evidence','inspect_material_source'):
  if action.evidence_id.startswith(('business:','metadata:','s8platform:','annotation:','screen:')):
   from backend.tools.business_screen import read_business_source
   from backend.tools.file_metadata import read_metadata_source
   from backend.api.s8_platform import read_s8_platform_source
   from backend.tools.annotation_sources import read as read_annotation
   from backend.tools.calculation_sources import read as read_calculation
   source=read_calculation(case_id,action.evidence_id) or read_annotation(case_id,action.evidence_id) or read_business_source(case_id,action.evidence_id) or read_metadata_source(case_id,action.evidence_id) or read_s8_platform_source(case_id,action.evidence_id)
   result={'status':'ok','evidence':source} if source else {'status':'error','reason':'业务记录不存在或不属于当前案件'}
   r=None
  else:
   with db() as c:r=c.execute('SELECT id,file_id,source_location,excerpt,content_hash FROM evidence_records WHERE id=? AND case_id=?',(action.evidence_id,case_id)).fetchone()
  if action.evidence_id.startswith(('business:','metadata:','s8platform:','annotation:','screen:')):pass
  elif not r:result={'status':'error','reason':'证据不存在或不属于当前案件'}
  else:
   from backend.agent.graph import verify_id
   if not verify_id(case_id,action.evidence_id,{}):result={'status':'error','reason':'原文来源已失效或原件被更改'}
   else:
    r=dict(r);r['source_location']=json.loads(r['source_location']);r['excerpt_truncated']=action.offset+1600<len(r['excerpt']);r['next_offset']=action.offset+1600 if r['excerpt_truncated'] else None;r['offset']=action.offset;r['excerpt']=redact_identifiers(r['excerpt'][action.offset:action.offset+1600]);result={'status':'ok','evidence':r}
 elif action.tool=='read_quote_table':
  got_revision,docs=load_case(case_id);document=next((d for d in docs if d['id']==action.file_a and d['role']=='quote'),None)
  if not document:result={'status':'error','reason':'报价表不存在或不属于本项目'}
  else:
   rows,warnings=quote_rows(document);columns=[{'name':cell.get('raw',''),'source':cell['source'],'column':cell.get('column')} for cell in document.get('cells',[]) if cell.get('row')==1]
   page=rows[action.offset:action.offset+20];refs={e for row in page for e in row.get('field_sources',{}).values() if isinstance(e,str)}|{column['source'] for column in columns}
   result={'status':'ok','tool':'read_quote_table','file_id':document['id'],'file_name':document['name'],'columns':columns,'items':page,'file_annotation':{'price_basis':document.get('quote_basis',''),'revision':document.get('quote_basis_revision')},'warnings':warnings,'evidence_ids':sorted(refs),'total':len(rows),'next_offset':action.offset+20 if action.offset+20<len(rows) else None}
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
   elif not a.get('lot_id') or a['lot_id']!=b.get('lot_id'):result={'status':'needs_input','tool':action.tool,'inputs':{'a':a['id'],'b':b['id']},'warnings':['文本材料标段未确认或不一致，未进行跨范围比较']}
   elif a['role']!='bid' or b['role']!='bid':result={'status':'error','reason':'必须选择投标材料'}
   else:
    templates=[x for d in docs if d['role']=='tender_template' for x in d['blocks']]
    result=compare_documents(a['blocks'],b['blocks'],templates,revision).model_dump();result['inputs']={'a':a['id'],'b':b['id']}
  else:
   bids=[d for d in docs if d['role']=='bid'];result=extract_links(bids,revision).model_dump() if bids else {'status':'needs_input','reason':'缺少投标材料'}
 elif action.tool in {'compare_file_metadata','inspect_company_mentions','screen_bid_handlers','screen_management_members','inspect_mixed_documents','screen_deposit_sources','screen_history'}:
  from backend.agent.shared_screen import read_tool
  result=read_tool(case_id,revision,action.tool)
  if result is None:
   # A missing snapshot is explicit; single-result reads never launch an entire case.
   result={'status':'needs_input','tool':action.tool,'warnings':['缺少有效初筛快照，请先完成规则初筛']}
 elif action.tool=='screen_participation':
  from backend.tools.business_screen import business_screen
  result=business_screen(case_id,revision)
 else:result={'status':'error','reason':'工具未开放'}
 validate_pair_sources(case_id,result)
 from backend.s9.results import describe
 from backend.s9.jobs import snapshot
 with db() as contract_db:manifest=snapshot(contract_db,case_id)
 describe(result,manifest['files'],revision)
 elapsed=int((time.monotonic()-started)*1000)
 with db() as c:c.execute('INSERT OR IGNORE INTO agent_tool_receipts(run_id,request_key,tool_name,result_json,args_json) VALUES(?,?,?,?,?)',(run_id,key,action.tool,json.dumps(result,ensure_ascii=False),json.dumps(args,ensure_ascii=False)))
 store.emit(run_id,'tool_result',{'tool':action.tool,'status':result.get('status'),'duration_ms':elapsed,'request_key':key})
 return result
