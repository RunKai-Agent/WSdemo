"""Bounded, persisted LangGraph investigation with independent counter-review."""
import hashlib,json,os,re,sqlite3
from pathlib import Path
from typing import TypedDict
from pydantic import ValidationError
from langgraph.graph import StateGraph,START,END
from langgraph.types import interrupt
from langgraph.checkpoint.sqlite import SqliteSaver
from backend.config import DATA_DIR
from backend.db import db
from backend.db.reviews import insert_snapshot
from backend.tools.service import screen_case
from backend.agent import store
from backend.agent.skills import load_skill
from backend.agent.tools import Action,execute
from backend.agent.model import call_json

class InvestigationState(TypedDict,total=False):
 run_id:str
 summary:list
 evidence_ids:list
 support_ids:list
 documents:list
 tool_history:list
 action:dict
 tool_summary:dict
 steps:int
 counter_done:bool
 counter_evidence:list
 counter_done_keys:list
 counter_failed:bool
 active_skills:list
 final:dict
 hypotheses:list


def _context(run_id):
 row=store.check_run(run_id)
 with db() as c:
  from backend.s9.jobs import snapshot as material_snapshot
  docs=[{k:f[k] for k in ('id','name','role','bidder_id','lot_id')} for f in material_snapshot(c,row['case_id'])['files']]
 return row,docs

def load_screen(s):
 r,docs=_context(s['run_id'])
 from backend.agent.shared_screen import current_screen
 result=current_screen(r['case_id'],r['material_revision'])
 if result is None:result=screen_case(r['case_id'])
 else:store.emit(s['run_id'],'screen_reused',{'snapshot_key':result.get('snapshot_key')})
 if result['material_revision']!=r['material_revision']:raise InterruptedError('materials_changed')
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(r['case_id'],)).fetchone()
  if not rev or rev['revision']!=r['material_revision']:raise InterruptedError('materials_changed')
  insert_snapshot(c,result)
  c.execute('INSERT OR IGNORE INTO screen_runs(id,case_id,material_revision,result_json,snapshot_key) VALUES(?,?,?,?,?)',('agent-'+s['run_id'],r['case_id'],r['material_revision'],__import__('backend.s9.payloads',fromlist=['dumps_snapshot']).dumps_snapshot(result),result.get('snapshot_key')))
 store.update(s['run_id'],screen_json=json.dumps(result,ensure_ascii=False))
 from backend.agent.hypotheses import build
 hypotheses=build(result)
 with db() as c:requested=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='investigation_request' ORDER BY seq DESC LIMIT 1",(s['run_id'],)).fetchone()
 if requested:
  from backend.agent.hypotheses import Hypothesis
  focus=json.loads(requested[0]);qid=hashlib.sha256(json.dumps(focus,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
  hypotheses.insert(0,Hypothesis(id=qid,observation_id=qid,case_id=r['case_id'],statement=focus['focus'],normal_explanations=['共同来源或正常业务解释'],unresolved=['核对指定疑点原文及正常解释'],material_revision=r['material_revision'],rule_version=result.get('input_rules_key','legacy')).model_dump())
 summary=[];ids=set();support=set()
 for x in result['results']:
  available=x.get('evidence_ids',[]);ids.update(available)
  for candidate in x.get('findings_candidates',[]):
   support.update(v for k in ('left','right') if isinstance((v:=candidate.get(k)),str))
   support.update(v for v in candidate.get('sources',[]) if isinstance(v,str))
   support.update(v for v in candidate.get('evidence_ids',[]) if isinstance(v,str))
   for item in candidate.get('items',[]):support.update(v for k in ('a_source','b_source') if isinstance((v:=item.get(k)),str))
  from backend.s9.results import agent_projection as result_summary
  contract=result_summary(x)
  summary.append({'contract':contract,'observed_candidate_count':len(x.get('findings_candidates',[])),'tool':x['tool'],'status':x['status'],'inputs':x.get('inputs',{}),'count':contract['candidate_count'],'evidence_ids':available[:12],'warnings':x.get('warnings',[])[:3]})
 from backend.agent.shared_screen import valid_case_sources
 ids.update(valid_case_sources(r['case_id']))
 if requested:
  ids.update(focus.get('evidence_ids',[]));support.update(focus.get('evidence_ids',[]))
 if len(summary)>60 or len(ids)>12000:raise RuntimeError('context_budget')
 skills=[]
 roles={d['role'] for d in docs};active=[]
 if roles & {'bid','tender_template'}:active.append('document-origin')
 if 'quote' in roles:active.append('pricing-pattern')
 if 'bid' in roles or any(x['tool'] in ('screen_bid_handlers','screen_management_members') for x in summary):active.append('entity-links')
 if any(x['tool']=='screen_participation' for x in summary):active.append('participation-review')
 active.append('counterevidence-review')
 for name in active:
  item=load_skill(name);skills.append({'name':name,'version':item['version']});store.emit(s['run_id'],'skill_loaded',{'name':name,'version':item['version']})
 store.emit(s['run_id'],'screen',{'tools':len(summary),'candidate_count':sum(x['count'] for x in summary) if all(x['count'] is not None for x in summary) else None,'observed_candidate_count':sum(x['observed_candidate_count'] for x in summary),'evidence_count':len(ids)})
 return {'hypotheses':hypotheses,'summary':summary,'evidence_ids':sorted(ids),'support_ids':sorted(support & ids),'documents':docs,'tool_history':[],'steps':0,'counter_done':False,'counter_done_keys':[],'counter_evidence':[],'active_skills':active}

def route_screen(s):
 return 'plan' if os.getenv('OPENAI_API_KEY') else 'rule_only'

def rule_only(s):
 store.update(s['run_id'],status='partial',error_code='model_not_configured')
 store.emit(s['run_id'],'partial',{'reason':'未配置模型，仅完成确定性初筛'})
 return {}

PLAN_INSTRUCTION='根据案件摘要选择一个下一步动作。返回JSON对象：{"tool":"list_evidence|inspect_observations|inspect_evidence|compare_documents|check_template_overlap|analyze_quote_pattern|extract_and_link_entities|screen_history|screen_participation|inspect_company_mentions|compare_file_metadata|screen_bid_handlers|screen_management_members|inspect_mixed_documents|screen_deposit_sources|request_materials|finish","offset":0,"evidence_id":"","file_a":"","file_b":"","reason":"简短理由","missing":"缺失材料"}。文件ID必须来自材料列表，证据ID必须来自摘要。优先调查尚未核验的线索；材料不足可请求补充；完成后选择finish。'

def available(s):
 docs=s['documents'];bids=[d for d in docs if d['role']=='bid' and d['bidder_id']];quotes=[d for d in docs if d['role']=='quote' and d['bidder_id']]
 def pairs(items):return [[a['id'],b['id']] for i,a in enumerate(items) for b in items[i+1:] if a['bidder_id']!=b['bidder_id'] and a.get('lot_id') and a['lot_id']==b.get('lot_id')]
 bid_pairs=pairs(bids);quote_pairs=pairs(quotes);allowed=['finish','request_materials','inspect_observations','list_evidence']
 if s['evidence_ids']:allowed.append('inspect_evidence')
 if bid_pairs and any(d['role']=='tender_template' for d in docs):allowed.extend(['compare_documents','check_template_overlap'])
 if quote_pairs:allowed.append('analyze_quote_pattern')
 if bids:allowed.append('extract_and_link_entities')
 if any(d['role']=='history' for d in docs):allowed.append('screen_history')
 if any(x.get('tool')=='screen_participation' for x in s.get('summary',[])):allowed.append('screen_participation')
 if any(x.get('tool')=='inspect_company_mentions' for x in s.get('summary',[])):allowed.append('inspect_company_mentions')
 if any(x.get('tool')=='compare_file_metadata' for x in s.get('summary',[])):allowed.append('compare_file_metadata')
 for tool in ('screen_bid_handlers','screen_management_members','inspect_mixed_documents','screen_deposit_sources'):
  if any(x.get('tool')==tool for x in s.get('summary',[])):allowed.append(tool)
 return allowed,bid_pairs,quote_pairs

def plan(s):
 r=store.check_run(s['run_id'])
 if r['model_calls']>=5:return {'action':{'tool':'finish','reason':'保留最终总结预算'}}
 allowed,bid_pairs,quote_pairs=available(s)
 ctx={'allowed_evidence_ids':s['evidence_ids'][:24],'evidence_ids_total':len(s['evidence_ids']),'hypotheses':s.get('hypotheses',[])[:3],'hypotheses_total':len(s.get('hypotheses',[])),'materials':s['documents'],'screen':[{k:x.get(k) for k in ('tool','status','inputs','count','evidence_ids','warnings')} for x in s['summary']],'actions':s.get('tool_history',[])[-8:],'last_result':s.get('tool_summary',{}),'allowed_tools':allowed,'bid_pairs':bid_pairs,'quote_pairs':quote_pairs,'skills':[load_skill(x)['content'] for x in s.get('active_skills',[]) if x!='counterevidence-review']}
 instructions=PLAN_INSTRUCTION+' 每个实际核查动作同时给出 hypothesis_id 和 question，说明要验证哪项正常解释。只能使用allowed_tools；file_a和file_b必须构成相应pairs。业务记录初筛有候选时，应先使用screen_participation核验；它不需要上传投标文件。当screen_bid_handlers或screen_management_members已有候选时，优先执行对应工具核对，不需要增加投标文件；平台记录仅作为线索。已有可核查来源且对应工具已运行时，可以结束并在结论列明缺口；无历史数据本身不必等待。报价候选优先选择analyze_quote_pattern，文本候选优先选择check_template_overlap；不得重复检查同一证据。'
 action=None
 for attempt in range(2):
  if store.run_row(s['run_id'])['model_calls']>=5:break
  try:
   data=call_json(s['run_id'],instructions,ctx);candidate=Action.model_validate(data)
  except (ValidationError,json.JSONDecodeError):
   store.emit(s['run_id'],'action_rejected',{'reason':'模型输出格式无效'})
   ctx['correction']='上一次JSON格式无效，请返回包含tool字段的合法对象。'
   continue
  pairs=bid_pairs if candidate.tool in ('compare_documents','check_template_overlap') else quote_pairs if candidate.tool=='analyze_quote_pattern' else []
  chosen=[candidate.file_a,candidate.file_b]
  if len(pairs)==1 and chosen!=pairs[0] and (candidate.file_a in pairs[0] or candidate.file_b in pairs[0]):
   candidate=candidate.model_copy(update={'file_a':pairs[0][0],'file_b':pairs[0][1]})
   store.emit(s['run_id'],'action_adjusted',{'tool':candidate.tool,'reason':'案件只有一组符合条件的材料，已按角色修正材料组合'})
  valid=candidate.tool in allowed
  if candidate.tool=='inspect_evidence':valid=valid and candidate.evidence_id in s['evidence_ids'] and not any(h.get('tool')=='inspect_evidence' and h.get('inputs',{}).get('evidence_id')==candidate.evidence_id and h.get('offset',0)==candidate.offset for h in s.get('tool_history',[]))
  if candidate.tool in ('compare_documents','check_template_overlap'):valid=valid and [candidate.file_a,candidate.file_b] in bid_pairs
  if candidate.tool=='analyze_quote_pattern':valid=valid and [candidate.file_a,candidate.file_b] in quote_pairs
  if candidate.tool not in ('finish','request_materials') and any(h.get('tool')==candidate.tool and h.get('inputs')=={'file_a':candidate.file_a,'file_b':candidate.file_b,'evidence_id':candidate.evidence_id} and h.get('offset',0)==candidate.offset for h in s.get('tool_history',[])):valid=False
  if valid:action=candidate;break
  store.emit(s['run_id'],'action_rejected',{'tool':candidate.tool,'reason':'工具、参数或重复查询不适用于当前案件'})
  ctx['correction']='上一次工具或参数不符合允许列表，请选择列表中的可用工具和合法文件组合。'
 if action is None:
  if any(h.get('status')=='ok' for h in s.get('tool_history',[])):
   action=Action(tool='finish',reason='无法选择新的有效核查，进入独立反证检查')
   store.emit(s['run_id'],'plan_fallback',{'reason':'重复或无效动作，保留已完成结果'})
  else:raise ValueError('invalid_action')
 if action.tool in ('request_materials','finish'):
  completed={h.get('tool') for h in s.get('tool_history',[]) if h.get('status')=='ok'}
  pending=next((x['tool'] for x in s.get('summary',[]) if x.get('tool') in ('screen_bid_handlers','screen_management_members') and x.get('status')=='ok' and x.get('count') and x['tool'] not in completed),None)
  if pending:
   action=Action(tool=pending,reason='已有可核对的单点候选，先核查已提供的来源')
   store.emit(s['run_id'],'action_adjusted',{'tool':pending,'reason':'已存在可核验的单点候选，先执行对应工具'})
 if action.tool not in ('finish','request_materials') and s.get('hypotheses'):
  valid_ids={h['id'] for h in s['hypotheses']}
  if action.hypothesis_id and action.hypothesis_id not in valid_ids:raise ValueError('unknown_hypothesis')
  if not action.hypothesis_id:action=action.model_copy(update={'hypothesis_id':s['hypotheses'][0]['id'],'question':action.reason or '核对当前假设的原文与正常解释'})
 store.emit(s['run_id'],'decision',{'hypothesis_id':action.hypothesis_id,'question':action.question,'tool':action.tool,'reason':action.reason,'phase':'investigation'})
 return {'action':action.model_dump()}

def route_plan(s):
 action=s['action']['tool']
 if action=='request_materials':return 'wait'
 if action=='finish' or s.get('steps',0)>=5:return 'counter'
 return 'execute'

def tool_node(s):
 action=Action.model_validate(s['action']);result=execute(s['run_id'],action)
 history=list(s.get('tool_history',[]));history.append({'tool':action.tool,'offset':action.offset,'status':result.get('status'),'inputs':{'file_a':action.file_a,'file_b':action.file_b,'evidence_id':action.evidence_id}})
 # Full receipts remain in SQLite; graph state carries only bounded facts.
 short={'tool':action.tool,'status':result.get('status'),'warnings':result.get('warnings',[])[:3],'candidates':result.get('findings_candidates',[])[:2],'exclusions':result.get('exclusions',[])[:2],'evidence':result.get('evidence',{}),'evidence_id':action.evidence_id,'evidence_ids':result.get('evidence_ids',[])[:20],'observations':[{k:o.get(k) for k in ('id','tool','rule_id','status')}|{'evidence_ids':o.get('evidence_ids',[])[:6],'evidence_total':len(o.get('evidence_ids',[])),'observation':{k:o.get('candidate',{}).get(k) for k in ('interpretation','pattern','subjects','scope')}} for o in result.get('observations',[])],'next_offset':result.get('next_offset'),'total':result.get('total')};short=json.loads(json.dumps(short,ensure_ascii=False,default=str)[:5000]) if len(json.dumps(short,ensure_ascii=False,default=str))<=5000 else {'tool':action.tool,'status':result.get('status'),'warning':'工具结果过长，详见本地执行记录'}
 hypotheses=[dict(h) for h in s.get('hypotheses',[])]
 for h in hypotheses:
  if h['id']==action.hypothesis_id:h['actions']=h.get('actions',[])+[{'tool':action.tool,'question':action.question,'reason':action.reason,'status':result.get('status'),'reused_snapshot':result.get('reused_snapshot')}]
 return {'hypotheses':hypotheses,'tool_history':history,'tool_summary':short,'steps':s.get('steps',0)+1}

def route_after_tool(s):
 history=s.get('tool_history',[])
 if len(history)>=2 and all(x.get('status')=='error' for x in history[-2:]):return 'partial'
 return 'counter' if s.get('steps',0)>=5 else 'plan'

def wait_node(s):
 action=Action.model_validate(s['action'])
 response=interrupt({'type':'materials_needed','missing':action.missing or action.reason or '需要补充材料','material_revision':store.run_row(s['run_id'])['material_revision']})
 store.check_run(s['run_id'])
 if not isinstance(response,dict) or not isinstance(response.get('note',''),str):raise ValueError('invalid_resume')
 store.emit(s['run_id'],'resumed',{'note':response.get('note','')[:300]})
 return {'tool_history':s.get('tool_history',[])+[{'tool':'request_materials','status':'resumed','note':response.get('note','')[:300]}],'steps':s.get('steps',0)+1}

def counter_tasks(s):
 tasks={}
 for item in s.get('summary',[]):
  if not item.get('observed_candidate_count',item.get('count')):continue
  name=item['tool'];inputs=item.get('inputs',{})
  if name in ('compare_documents','analyze_quote_pattern'):
   a,b=inputs.get('a'),inputs.get('b')
   if not a or not b:raise ValueError('invalid_countercheck_inputs')
   tool='check_template_overlap' if name=='compare_documents' else name
   action=Action(tool=tool,file_a=a,file_b=b,reason='核查候选线索及排除条件')
   key=tool+':'+':'.join(sorted((a,b)))
  elif name in ('extract_and_link_entities','screen_history','screen_participation','inspect_company_mentions','compare_file_metadata','screen_bid_handlers','screen_management_members','inspect_mixed_documents','screen_deposit_sources'):
   action=Action(tool=name,reason='核查候选线索及排除条件');key=name
  else:raise ValueError('unsupported_countercheck')
  tasks[key]=action
 return tasks

def counter_key(action):
 tool='check_template_overlap' if action.tool=='compare_documents' else action.tool
 return tool+':'+':'.join(sorted((action.file_a,action.file_b))) if tool in ('check_template_overlap','analyze_quote_pattern') else tool

def counter_plan(s):
 store.check_run(s['run_id']);tasks=counter_tasks(s)
 if not tasks:return {'counter_done':True,'action':{'tool':'finish','reason':'当前没有可复核候选'}}
 allowed,bid_pairs,quote_pairs=available(s)
 ctx={'materials':s['documents'],'screen':[{k:x.get(k) for k in ('tool','status','inputs','count','evidence_ids','warnings')} for x in s['summary']],'verified_actions':s.get('tool_history',[]),'last_result':s.get('tool_summary',{}),'skill':load_skill('counterevidence-review')['content'],'allowed_tools':allowed,'bid_pairs':bid_pairs,'quote_pairs':quote_pairs}
 try:action=Action.model_validate(call_json(s['run_id'],'作为独立复核员，选择一个实际工具验证最可能的反证。'+PLAN_INSTRUCTION,ctx))
 except (ValidationError,json.JSONDecodeError):action=Action(tool='finish',reason='受限备用检查')
 key=counter_key(action)
 if key not in tasks or action.tool not in allowed:
  action=next(iter(tasks.values()))
  store.emit(s['run_id'],'action_adjusted',{'tool':action.tool,'reason':'独立复核动作不匹配候选，按候选材料执行确定性复核'})
 store.emit(s['run_id'],'decision',{'tool':action.tool,'reason':action.reason,'phase':'countercheck'})
 return {'action':action.model_dump()}

def route_counter(s):return 'final' if s.get('counter_done') else 'counter_execute'

def counter_execute(s):
 action=Action.model_validate(s['action']);result=execute(s['run_id'],action)
 if result.get('status')!='ok':
  store.emit(s['run_id'],'countercheck_incomplete',{'status':result.get('status')})
  return {'counter_failed':True,'counter_done':False,'tool_summary':{'tool':action.tool,'status':result.get('status'),'reason':'反证核查未完成'}}
 verified=set(s.get('counter_evidence',[]))
 for candidate in result.get('findings_candidates',[]):
  verified.update(v for k in ('left','right') if isinstance((v:=candidate.get(k)),str))
  verified.update(v for v in candidate.get('sources',[]) if isinstance(v,str))
  verified.update(v for v in candidate.get('evidence_ids',[]) if isinstance(v,str))
  for item in candidate.get('items',[]):verified.update(v for k in ('a_source','b_source') if isinstance((v:=item.get(k)),str))
 for nested in result.get('results',[]):verified.update(nested.get('evidence_ids',[]))
 verified.intersection_update(s.get('evidence_ids',[]))
 done=set(s.get('counter_done_keys',[]));done.add(counter_key(action));remaining=set(counter_tasks(s))-done
 store.emit(s['run_id'],'counterchecked',{'tool':action.tool,'evidence_count':len(verified),'remaining':len(remaining)})
 return {'counter_done':not remaining,'counter_done_keys':sorted(done),'counter_evidence':sorted(verified),'counter_failed':False,'tool_summary':{'tool':action.tool,'status':result.get('status'),'candidate_count':result.get('contract',{}).get('candidate_count')}}

def route_after_counter(s):
 if s.get('counter_failed'):return 'partial'
 return 'final' if s.get('counter_done') else 'counter_next'

def counter_next(s):
 tasks=counter_tasks(s);done=set(s.get('counter_done_keys',[]));action=next(a for k,a in tasks.items() if k not in done)
 store.emit(s['run_id'],'decision',{'tool':action.tool,'reason':'按候选清单继续核查','phase':'countercheck'})
 return {'action':action.model_dump()}

def verify_id(case_id,eid,file_hashes=None):
 with db() as c:
  r=c.execute('SELECT e.*,f.sha,p.blocks_json,p.cells_json FROM evidence_records e JOIN files f ON f.id=e.file_id LEFT JOIN document_parses p ON p.file_id=f.id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
 if not r:
  from backend.tools.business_screen import read_business_source
  from backend.tools.file_metadata import read_metadata_source
  from backend.api.s8_platform import read_s8_platform_source
  return read_business_source(case_id,eid) is not None or read_metadata_source(case_id,eid) is not None or read_s8_platform_source(case_id,eid) is not None
 if not re.fullmatch(r'[a-f0-9]{12}',r['file_id']):return False
 loc=json.loads(r['source_location']);payload=json.dumps([r['file_id'],loc,r['excerpt']],ensure_ascii=False,sort_keys=True,separators=(',',':')); digest=hashlib.sha256(payload.encode()).hexdigest()
 if digest!=r['content_hash'] or digest[:24]!=eid:return False
 source=DATA_DIR/r['file_id']
 if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(DATA_DIR.resolve()):return False
 if file_hashes is None or r['file_id'] not in file_hashes:
  digest_file=hashlib.sha256(source.read_bytes()).hexdigest()
  if file_hashes is not None:file_hashes[r['file_id']]=digest_file
 else:digest_file=file_hashes[r['file_id']]
 if digest_file!=r['sha']:return False
 if r['blocks_json']:
  for b in json.loads(r['blocks_json']):
   if b.get('text')==r['excerpt'] and b.get('page')==loc.get('page') and b.get('line')==loc.get('line'):return True
 if r['cells_json']:
  for cell in json.loads(r['cells_json']):
   if str(cell.get('raw',''))==r['excerpt'] and cell.get('sheet')==loc.get('sheet') and cell.get('address')==loc.get('address'):return True
 return False

def final_node(s):
 r=store.check_run(s['run_id'])
 checked=set(s.get('counter_evidence',[]));support=[x for x in s.get('support_ids',[]) if x in checked][:25];allowed_prompt=list(dict.fromkeys(support+s.get('evidence_ids',[])))[:50]
 ctx={'hypotheses':s.get('hypotheses',[])[:3],'hypotheses_total':len(s.get('hypotheses',[])),'screen':[{k:x.get(k) for k in ('tool','status','inputs','count','evidence_ids','warnings')} for x in s.get('summary',[])],'tool_history':s.get('tool_history',[]),'countercheck':s.get('tool_summary',{}),'allowed_evidence_ids':allowed_prompt,'support_evidence_ids':support}
 from backend.agent.claim_validation import source_text
 with db() as c:
  ctx['source_roles']={eid:dict(row) for eid in allowed_prompt[:6] if (row:=c.execute('SELECT m.role,m.bidder_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.case_id=? AND e.id=?',(r['case_id'],eid)).fetchone())}
 ctx['claim_constraint']='claims 只能引用 support_evidence_ids；该列表为空时 claims 必须为空；outcomes 可引用 source_excerpts 实际原文。'
 ctx['source_excerpts']={eid:source_text(r['case_id'],eid)[:1000] for eid in allowed_prompt[:6]}
 data=call_json(s['run_id'],'另返回 outcomes 数组，每项 {hypothesis_id,status:supported|explained|needs_materials|incomplete,reason,facts:[{evidence_id,quote}],normal_checks:[{evidence_id,quote}],remaining:[]}；quote须逐字摘录原文，normal_checks必须真正回答正常解释。未核实的疑点如实未完成，不能把工具成功当成排除解释。返回JSON：{"claims":[{"text":"线索及其局限","evidence_ids":["证据编号"]}],"missing":["尚需材料"]}。每个claim必须引用允许列表中的真实编号，不确定则不要输出claim。不得认定违法。',ctx)
 screen=json.loads(r.get('screen_json') or '{}')
 claims=data.get('claims',[]);missing=data.get('missing',[])
 if not isinstance(claims,list) or not isinstance(missing,list) or len(claims)>20:raise ValueError('invalid_final')
 allowed=set(s.get('evidence_ids',[]));safe=[];rejected_claims=[]
 for claim in claims:
  if not isinstance(claim,dict) or not isinstance(claim.get('text'),str) or not isinstance(claim.get('evidence_ids'),list):raise ValueError('invalid_final')
  ids=claim['evidence_ids']
  if not ids or len(ids)>20 or any(not isinstance(e,str) for e in ids) or not any(e in set(s.get('support_ids',[])) and e in set(s.get('counter_evidence',[])) for e in ids) or any(e not in allowed or not verify_id(r['case_id'],e) for e in ids):raise ValueError('invalid_evidence_reference')
  from backend.agent.claim_validation import validate_claim
  screen=json.loads(r.get('screen_json') or '{}')
  try:validate_claim(r['case_id'],claim,screen.get('assessment',{}))
  except ValueError as exc:
   if str(exc)!='unsupported_claim_content':raise
   rejected_claims.append({'reason':'结论内容缺少原文支持，退回待核实','evidence_ids':ids});continue
  safe.append({'text':claim['text'][:1000],'evidence_ids':ids})
 final={'claims':safe,'missing':[str(x)[:300] for x in missing[:20]],'notice':'以下为待人工复核线索，不构成串通认定。','counterchecked':s.get('counter_done',False)}
 from backend.agent.conclusions import close,Outcome
 outcomes=data.get('outcomes',[])
 review_map={}
 if any(o.get('status') in ('supported','explained') for o in outcomes):
  review=call_json(s['run_id'],'独立核对每项结论与逐字引文是否一致、是否回答相应正常解释、主体岗位时间金额及标段是否吻合。只判断task.statement所陈述的事实：scope=uploaded_record_fact只能支持上传记录明示的有限事实，不能扩张为银行验真或违法认定；scope=business_anomaly必须核实异常机制及相关正常解释。初始pending允许经取证变为supported，不因初始状态而拒绝。不能用工具成功替代内容依据。返回 {reviews:[{hypothesis_id,valid:true|false,remaining:在该statement范围内尚未知的具体事实列表,reason:简短理由}]}。',{'tasks':ctx['hypotheses'],'outcomes':outcomes,'sources':ctx['source_excerpts'],'source_roles':ctx['source_roles']})
  review_map={v.get('hypothesis_id'):v.get('valid') is True for v in review.get('reviews',[])}
  reviewed={v.get('hypothesis_id'):v for v in review.get('reviews',[])}
  for outcome in outcomes:
   v=reviewed.get(outcome.get('hypothesis_id'),{})
   if v.get('valid') is True and isinstance(v.get('remaining'),list) and all(isinstance(x,str) for x in v['remaining']):outcome['remaining']=v['remaining']
 hypotheses=close(r['case_id'],s.get('hypotheses',[]),outcomes,allowed,lambda task,out:review_map.get(task['id'],False))
 final['hypotheses']=hypotheses
 final['counter_tools_completed']=bool(s.get('counter_done'))
 final['counterchecked']=bool(s.get('counter_done')) and all(h['status'] in ('supported','explained') for h in hypotheses)
 final['rejected_claims']=rejected_claims
 incomplete=bool(rejected_claims) or any(h['status'] in ('pending','incomplete','needs_materials') for h in hypotheses)
 status='partial' if incomplete else 'completed'
 final['investigation_status']=status
 from backend.agent.assessment_updates import publish
 publish(r,screen,hypotheses,status)
 store.update(s['run_id'],final_json=json.dumps(final,ensure_ascii=False),status=status)
 store.emit(s['run_id'],status,{'claims':len(safe),'missing':len(final['missing']),'remaining_hypotheses':sum(h['status'] in ('pending','incomplete','needs_materials') for h in hypotheses)})
 return {'final':final,'hypotheses':hypotheses}

def partial_node(s):
 reason='tool_failures' if len(s.get('tool_history',[]))>=2 and all(x.get('status')=='error' for x in s['tool_history'][-2:]) else 'countercheck_incomplete'
 store.update(s['run_id'],status='partial',error_code=reason);store.emit(s['run_id'],'partial',{'reason':reason})
 return {}

def build_graph(saver):
 g=StateGraph(InvestigationState)
 for name,func in [('screen',load_screen),('rule_only',rule_only),('plan',plan),('execute',tool_node),('wait',wait_node),('counter',counter_plan),('counter_execute',counter_execute),('counter_next',counter_next),('final',final_node),('partial',partial_node)]:g.add_node(name,func)
 g.add_edge(START,'screen');g.add_conditional_edges('screen',route_screen,{'plan':'plan','rule_only':'rule_only'});g.add_edge('rule_only',END);g.add_conditional_edges('plan',route_plan,{'wait':'wait','counter':'counter','execute':'execute'});g.add_conditional_edges('execute',route_after_tool,{'plan':'plan','counter':'counter','partial':'partial'});g.add_edge('wait','plan');g.add_conditional_edges('counter',route_counter,{'final':'final','counter_execute':'counter_execute'});g.add_conditional_edges('counter_execute',route_after_counter,{'final':'final','partial':'partial','counter_next':'counter_next'});g.add_edge('counter_next','counter_execute');g.add_edge('final',END);g.add_edge('partial',END)
 return g.compile(checkpointer=saver)

def run_graph(run_id,resume=None,recover=False):
 row=store.check_run(run_id);DATA_DIR.mkdir(exist_ok=True)
 with SqliteSaver.from_conn_string(str(DATA_DIR/'agent-checkpoints.sqlite')) as saver:
  graph=build_graph(saver);config={'configurable':{'thread_id':row['thread_id']},'recursion_limit':40}
  if recover:
   snapshot=graph.get_state(config)
   result=graph.invoke(None if snapshot.values else {'run_id':run_id},config)
  elif resume is None:result=graph.invoke({'run_id':run_id},config)
  else:
   from langgraph.types import Command
   result=graph.invoke(Command(resume=resume),config)
  return result
