"""Bounded, persisted LangGraph investigation with independent counter-review."""
from backend.ingestion.limits import cached_file_hash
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

ENGINE_VERSION='agent-queue-v10-quote-review'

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
 active_ids:list
 case_summary:list
 queue_complete:bool
 material_discovery:dict
 agent_engine_version:str
 queue_waiting:bool
 resume_note:str
 read_ranges:dict


def _context(run_id):
 row=store.check_run(run_id)
 with db() as c:
  from backend.s9.jobs import snapshot as material_snapshot
  docs=[{k:f[k] for k in ('id','name','role','bidder_id','lot_id')} for f in material_snapshot(c,row['case_id'])['files']]
 for doc in docs:
  if doc['role']=='quote':
   with db() as c:q=c.execute('SELECT id,basis,revision FROM quote_basis_history WHERE file_id=? ORDER BY id DESC LIMIT 1',(doc['id'],)).fetchone()
   if q:doc.update(quote_basis=q['basis'],quote_basis_revision=q['revision'],annotation_source='annotation:quote_basis:'+str(q['id']))
 return row,docs

def load_screen(s):
 r,docs=_context(s['run_id'])
 from backend.agent.shared_screen import current_screen
 result=current_screen(r['case_id'],r['material_revision'])
 if result is None:
  from backend.s9 import jobs
  import time
  job=jobs.create(r['case_id']);owned_worker=jobs._worker is None
  try:
   jobs.start_worker()
   store.emit(s['run_id'],'status',{'status':'running','stage':'waiting_screen'})
   deadline=time.monotonic()+300
   while time.monotonic()<deadline:
    store.check_run(s['run_id']);pending=jobs.get(r['case_id'],job)
    if pending['status']=='completed':break
    if pending['status'] in ('failed','cancelled','paused'):raise RuntimeError('screen_not_ready')
    time.sleep(.2)
  finally:
   if owned_worker:jobs.stop_worker()
  result=current_screen(r['case_id'],r['material_revision'])
  if result is None:raise RuntimeError('screen_not_ready')
 else:store.emit(s['run_id'],'screen_reused',{'snapshot_key':result.get('snapshot_key')})
 if result['material_revision']!=r['material_revision']:raise InterruptedError('materials_changed')
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(r['case_id'],)).fetchone()
  if not rev or rev['revision']!=r['material_revision']:raise InterruptedError('materials_changed')
  insert_snapshot(c,result)
  c.execute('INSERT OR IGNORE INTO screen_runs(id,case_id,material_revision,result_json,snapshot_key) VALUES(?,?,?,?,?)',('agent-'+s['run_id'],r['case_id'],r['material_revision'],__import__('backend.s9.payloads',fromlist=['dumps_snapshot']).dumps_snapshot(result),result.get('snapshot_key')))
 store.update(s['run_id'],screen_json=json.dumps(result,ensure_ascii=False))
 from backend.tools.operator_details import present
 result['presentation']=present(result);result['agent_engine_version']=ENGINE_VERSION
 store.update(s['run_id'],screen_json=json.dumps(result,ensure_ascii=False))
 from backend.agent.hypotheses import build
 hypotheses=build(result)
 with db() as c:requested=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='investigation_request' ORDER BY seq DESC LIMIT 1",(s['run_id'],)).fetchone()
 if requested:
  from backend.agent.hypotheses import Hypothesis
  focus=json.loads(requested[0]);qid=hashlib.sha256(json.dumps(focus,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
  hypotheses.insert(0,Hypothesis(id=qid,observation_id=qid,case_id=r['case_id'],statement=focus['focus'],task_kind='request',scope='uploaded_record_fact',evidence_ids=focus.get('evidence_ids',[]),normal_explanations=['原文内容与指定描述不符','材料指向其他主体或范围'],unresolved=['核对指定疑点原文及正常解释'],material_revision=r['material_revision'],rule_version=result.get('input_rules_key','legacy')).model_dump())
 summary=[];ids=set();support=set()
 for group_index,x in enumerate(result['results']):
  available=x.get('evidence_ids',[]);ids.update(available)
  for candidate in x.get('findings_candidates',[]):
   support.update(v for k in ('left','right') if isinstance((v:=candidate.get(k)),str))
   support.update(v for v in candidate.get('sources',[]) if isinstance(v,str))
   support.update(v for v in candidate.get('evidence_ids',[]) if isinstance(v,str))
   for item in candidate.get('items',[]):support.update(v for k in ('a_source','b_source') if isinstance((v:=item.get(k)),str))
  from backend.s9.results import agent_projection as result_summary
  contract=result_summary(x)
  classified=[v for v in result['presentation'].get('candidate_records',[]) if v['group_index']==group_index]
  if classified:contract={**contract,'candidate_count':sum(v['category'] in ('clue','issue') for v in classified)}
  summary.append({'contract':contract,'general_count':sum(v['category']=='general' for v in classified),'metrics':{k:x.get('metrics',{}).get(k) for k in ('matched_count','valid_count','excluded_entries') if k in x.get('metrics',{})},'observed_candidate_count':sum(v['category'] in ('clue','issue') for v in classified) if classified else len(x.get('findings_candidates',[])),'tool':x['tool'],'status':x['status'],'inputs':x.get('inputs',{}),'count':contract['candidate_count'],'evidence_ids':available,'warnings':x.get('warnings',[])})
 from backend.agent.shared_screen import valid_case_sources
 ids.update(valid_case_sources(r['case_id']))
 if requested:
  ids.update(focus.get('evidence_ids',[]));support.update(focus.get('evidence_ids',[]))
 skills=[]
 roles={d['role'] for d in docs};active=[]
 if roles & {'bid','tender_template'}:active.append('document-origin')
 if 'quote' in roles:active.append('pricing-pattern')
 if 'bid' in roles or any(x['tool'] in ('screen_bid_handlers','screen_management_members') for x in summary):active.append('entity-links')
 if any(x['tool']=='screen_participation' for x in summary):active.append('participation-review')
 active.append('counterevidence-review')
 for name in active:
  item=load_skill(name);skills.append({'name':name,'version':item['version']});store.emit(s['run_id'],'skill_loaded',{'name':name,'version':item['version']})
 store.emit(s['run_id'],'screen',{'tools':len(summary),'candidate_count':sum(x['count'] for x in summary) if all(x['count'] is not None for x in summary) else None,'observed_candidate_count':sum(x['observed_candidate_count'] for x in summary),'investigation_count':len(hypotheses),'general_count':result['presentation'].get('general_count',0),'evidence_count':len(ids)})
 return {'agent_engine_version':ENGINE_VERSION,'hypotheses':hypotheses,'case_summary':summary,'summary':summary,'evidence_ids':sorted(ids),'support_ids':sorted(support & ids),'documents':docs,'tool_history':[],'steps':0,'counter_done':False,'counter_done_keys':[],'counter_evidence':[],'active_skills':active}

def route_ready(s):
 return 'select' if not s.get('hypotheses') or os.getenv('OPENAI_API_KEY') else 'rule_only'

def route_screen(s):
 from backend.material_analysis.jobs import enabled
 return 'explore' if enabled() else route_ready(s)

def explore_materials(s):
 from backend.material_analysis.investigation import prepare
 return prepare(s)

def rule_only(s):
 store.update(s['run_id'],status='failed',error_code='model_not_configured')
 store.emit(s['run_id'],'failed',{'reason':'模型未配置，调查未启动'})
 return {}

PLAN_INSTRUCTION='根据案件摘要选择一个下一步动作。返回JSON对象：{"tool":"read_quote_table|list_evidence|inspect_observations|inspect_evidence|compare_documents|check_template_overlap|analyze_quote_pattern|extract_and_link_entities|screen_history|screen_participation|inspect_company_mentions|compare_file_metadata|screen_bid_handlers|screen_management_members|inspect_mixed_documents|screen_deposit_sources|search_materials|inspect_material_relations|inspect_material_source|request_materials|finish","offset":0,"evidence_id":"","file_a":"","file_b":"","reason":"简短理由","missing":"缺失材料"}。文件ID必须来自材料列表，证据ID必须来自摘要。优先调查尚未核验的线索；材料不足可请求补充；完成后选择finish。'

def available(s):
 from backend.agent.context import active_documents
 docs=active_documents(s);bids=[d for d in docs if d['role']=='bid' and d['bidder_id']];quotes=[d for d in docs if d['role']=='quote' and d['bidder_id']]
 def pairs(items):return [[a['id'],b['id']] for i,a in enumerate(items) for b in items[i+1:] if a['bidder_id']!=b['bidder_id'] and a.get('lot_id') and a['lot_id']==b.get('lot_id')]
 bid_pairs=pairs(bids);quote_pairs=pairs(quotes);allowed=['finish','request_materials','inspect_observations','list_evidence']
 if s['evidence_ids']:allowed.append('inspect_evidence')
 if bid_pairs and any(d['role']=='tender_template' for d in docs):allowed.extend(['compare_documents','check_template_overlap'])
 if quote_pairs:allowed.append('analyze_quote_pattern')
 if any(d['role']=='quote' for d in docs):allowed.append('read_quote_table')
 if bids:allowed.append('extract_and_link_entities')
 if any(d['role']=='history' for d in docs):allowed.append('screen_history')
 if any(x.get('tool')=='screen_participation' for x in s.get('summary',[])):allowed.append('screen_participation')
 if any(x.get('tool')=='inspect_company_mentions' for x in s.get('summary',[])):allowed.append('inspect_company_mentions')
 if any(x.get('tool')=='compare_file_metadata' for x in s.get('summary',[])):allowed.append('compare_file_metadata')
 for tool in ('screen_bid_handlers','screen_management_members','inspect_mixed_documents','screen_deposit_sources'):
  if any(x.get('tool')==tool for x in s.get('summary',[])):allowed.append(tool)
 from backend.material_analysis.jobs import enabled
 if enabled():allowed.extend(['search_materials','inspect_material_relations','inspect_material_source'])
 return allowed,bid_pairs,quote_pairs

def plan(s):
 from backend.agent.context import request_context,active_tasks
 r=store.check_run(s['run_id'])
 if active_tasks(s) and all(h.get('task_kind')=='discovery' for h in active_tasks(s)):
  context=request_context(s,phase='conclusion')
  if all(e in context['source_excerpts'] and context['source_pages'][e]['next_offset'] is None for h in active_tasks(s) for e in h.get('evidence_ids',[])):
   return {'action':Action(tool='finish',reason='已读取完整的当前假设出处，进入事实与独立复核').model_dump()}
 allowed,bid_pairs,quote_pairs=available(s)
 ctx=request_context(s,phase='planning');ctx.update(allowed_tools=allowed,bid_pairs=bid_pairs,quote_pairs=quote_pairs)
 instructions=PLAN_INSTRUCTION+' 可使用search_materials按query查询全案片段；inspect_material_relations检索跨附件明示事实；inspect_material_source按evidence_id读取扩展来源。图像记录仅是工具几何对应记录，不是OCR文字或真实性鉴定。'+' read_quote_table通过file_a按行读取已有报价表，返回完整列名、行数据、字段来源和人工口径标注；文件已经提供但只是还没读完时，必须读取，不能要求用户重复上传。确认确实缺字段才request_materials。price_basis_missing仅表示未明确单价还是合价，不是缺少含税、运费或安装费；不得扩张要求补充已经存在的字段。list_evidence支持query关键词和file_a筛选，offset用于翻页；inspect_evidence按next_offset读取长原文，不能将分页当成全文。uploaded_record_fact只核对上传记录明确字段及正常解释，不扩张成银行真实性或违法认定。'+' 每个实际核查动作同时给出 hypothesis_id 和 question，说明要验证哪项正常解释。只能使用allowed_tools；file_a和file_b必须构成相应pairs。业务记录初筛有候选时，应先使用screen_participation核验；它不需要上传投标文件。当screen_bid_handlers或screen_management_members已有候选时，优先执行对应工具核对，不需要增加投标文件；平台记录仅作为线索。已有可核查来源且对应工具已运行时，可以结束并在结论列明缺口；无历史数据本身不必等待。报价候选优先选择analyze_quote_pattern，文本候选优先选择check_template_overlap；不得重复检查同一证据。'
 if active_tasks(s) and all(h.get('task_kind')=='request' for h in active_tasks(s)):
  instructions='仅核对用户指定的上传记录字段及正常解释，不扩张为银行验真或违法认定。返回JSON {"tool":"allowed_tools中的工具","offset":0,"evidence_id":"原文ID或空","file_a":"文件ID或空","file_b":"","query":"检索词","hypothesis_id":"当前任务ID","question":"核对什么","reason":"理由","missing":"确实缺失的字段"}。list_evidence读取目录，inspect_evidence按next_offset读取原文，search_materials检索已上传补充材料，read_quote_table读取已上传报价表。先检索疑点中明确点名的文件并查看原文，再判断资料是否缺失。已有完整原文即可finish进入结论；现有材料未读完不能要求重新上传，不重复已完成动作。只能使用允许工具和原始ID。'
 action=None
 for attempt in range(2):
  try:
   from backend.agent.budget import BudgetStop
   try:data=call_json(s['run_id'],instructions,ctx)
   except BudgetStop as exc:
    if str(exc)!='planning_limit':raise
    return {'action':Action(tool='finish',reason='保留剩余执行额度，进入已有依据的结论核对').model_dump()}
   candidate=Action.model_validate(data)
   if candidate.tool=='inspect_material_source':
    candidate=candidate.model_copy(update={'tool':'inspect_evidence','file_a':'','file_b':'','query':''})
   if candidate.tool=='inspect_evidence' and not candidate.evidence_id and candidate.file_a in {d['id'] for d in s['documents']}:
    candidate=candidate.model_copy(update={'tool':'list_evidence','file_b':''});store.emit(s['run_id'],'action_adjusted',{'tool':'list_evidence','reason':'先读取指定材料的证据目录，再定位原文'})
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
  if candidate.tool=='inspect_evidence':
   known=set(s['evidence_ids'])|set(ctx.get('source_excerpts',{}))
   known.update(e for h in s.get('tool_history',[]) if h.get('status')=='ok' for e in h.get('evidence_ids',[]))
   valid=valid and candidate.evidence_id in known and not any(
    h.get('tool') in ('inspect_evidence','inspect_material_source')
    and h.get('inputs',{}).get('evidence_id')==candidate.evidence_id
    and h.get('offset',0)==candidate.offset for h in s.get('tool_history',[]))
  if candidate.tool in ('compare_documents','check_template_overlap'):valid=valid and [candidate.file_a,candidate.file_b] in bid_pairs
  if candidate.tool=='analyze_quote_pattern':valid=valid and [candidate.file_a,candidate.file_b] in quote_pairs
  if candidate.tool not in ('finish','request_materials') and any(h.get('tool')==candidate.tool and h.get('inputs')=={'file_a':candidate.file_a,'file_b':candidate.file_b,'evidence_id':candidate.evidence_id} and h.get('offset',0)==candidate.offset and h.get('query','')==candidate.query for h in s.get('tool_history',[])):valid=False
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
  valid_ids={h['id'] for h in active_tasks(s)}
  if action.hypothesis_id and action.hypothesis_id not in valid_ids:raise ValueError('unknown_hypothesis')
  if not action.hypothesis_id:action=action.model_copy(update={'hypothesis_id':active_tasks(s)[0]['id'],'question':action.reason or '核对当前假设的原文与正常解释'})
 store.emit(s['run_id'],'decision',{'hypothesis_id':action.hypothesis_id,'question':action.question,'tool':action.tool,'reason':action.reason,'phase':'investigation'})
 return {'action':action.model_dump()}

def route_plan(s):
 action=s['action']['tool']
 if action=='request_materials':return 'wait'
 if action=='finish':return 'counter'
 return 'execute'

def tool_node(s):
 action=Action.model_validate(s['action']);result=execute(s['run_id'],action)
 history=list(s.get('tool_history',[]))
 tool_eids=[e for e in result.get('evidence_ids',[]) if isinstance(e,str) and e and not e.startswith('material-task:')]
 if action.tool in ('inspect_evidence','inspect_material_source') and result.get('status')=='ok' and action.evidence_id and not action.evidence_id.startswith('material-task:'):
  if action.evidence_id not in tool_eids:tool_eids.append(action.evidence_id)
 history.append({'tool':action.tool,'offset':action.offset,'query':action.query,'evidence_ids':tool_eids,'status':result.get('status'),'inputs':{'file_a':action.file_a,'file_b':action.file_b,'evidence_id':action.evidence_id}})
 # Full receipts remain in SQLite; graph state carries only bounded facts.
 short={'tool':action.tool,'status':result.get('status'),'warnings':result.get('warnings',[]),'candidates':result.get('findings_candidates',[]),'exclusions':result.get('exclusions',[]),'evidence':result.get('evidence',{}),'evidence_id':action.evidence_id,'evidence_ids':result.get('evidence_ids',[]),'observations':[{k:o.get(k) for k in ('id','tool','rule_id','status')}|{'evidence_ids':o.get('evidence_ids',[]),'evidence_total':len(o.get('evidence_ids',[])),'observation':{k:o.get('candidate',{}).get(k) for k in ('interpretation','pattern','subjects','scope')}} for o in result.get('observations',[])],'columns':result.get('columns',[]),'file_annotation':result.get('file_annotation'),'items':result.get('items',[]),'next_offset':result.get('next_offset'),'total':result.get('total')}
 hypotheses=[dict(h) for h in s.get('hypotheses',[])]
 for h in hypotheses:
  if h['id']==action.hypothesis_id:h['actions']=h.get('actions',[])+[{'tool':action.tool,'question':action.question,'reason':action.reason,'status':result.get('status'),'reused_snapshot':result.get('reused_snapshot')}]
 ranges={k:list(v) for k,v in s.get('read_ranges',{}).items()}
 if action.tool=='inspect_evidence' and result.get('status')=='ok':
  ranges.setdefault(action.evidence_id,[]).append([action.offset,action.offset+len(result.get('evidence',{}).get('excerpt',''))])
 return {'read_ranges':ranges,'hypotheses':hypotheses,'tool_history':history,'tool_summary':short,'steps':s.get('steps',0)+1}

def route_after_tool(s):
 from backend.agent.context import active_tasks
 history=s.get('tool_history',[])
 if len(history)>=2 and (all(x.get('status')=='error' for x in history[-2:]) or history[-1]==history[-2]):return 'partial'
 max_steps=min(16,max(6,len(active_tasks(s))*3))
 if s.get('steps',0)>=max_steps:return 'counter'
 return 'plan'

def wait_node(s):
 action=Action.model_validate(s['action'])
 tasks=[dict(h) for h in s.get('hypotheses',[])]
 for h in tasks:
  if h['id'] in s.get('active_ids',[]):h.update(status='needs_materials',stop_reason=action.missing or action.reason,unresolved=[action.missing or action.reason or h['statement']])
 return {'hypotheses':tasks}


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
 from backend.agent.context import request_context
 ctx=request_context(s,phase='countercheck');ctx.update(allowed_tools=allowed,bid_pairs=bid_pairs,quote_pairs=quote_pairs)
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
 if eid.startswith('material:'):
  from backend.material_analysis.store import verify
  return verify(case_id,eid)
 from backend.tools.source_verification import connection
 with connection() as c:
  r=c.execute('SELECT e.*,f.sha,p.blocks_json,p.cells_json FROM evidence_records e JOIN files f ON f.id=e.file_id LEFT JOIN document_parses p ON p.file_id=f.id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
 if not r:
  if eid.startswith('screen:'):
   from backend.tools.calculation_sources import verify as verify_calculation
   return verify_calculation(case_id,eid)
  if eid.startswith('annotation:'):
   from backend.tools.annotation_sources import read
   return read(case_id,eid) is not None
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
  try:digest_file=cached_file_hash(source)
  except OSError:return False
  if file_hashes is not None:file_hashes[r['file_id']]=digest_file
 else:digest_file=file_hashes[r['file_id']]
 if digest_file!=r['sha']:return False
 # Full accepted PDFs can have thousands of rectangles. Build membership once
 # per verification batch; keep the current parse JSON in the key so changes
 # during that batch cannot reuse an older source index. Never cache a verdict.
 key=('parse-membership',r['file_id'],r['blocks_json'],r['cells_json'])
 def membership():
  return ({(b.get('text'),b.get('page'),b.get('line')) for b in json.loads(r['blocks_json'] or '[]')},
          {(str(cell.get('raw','')),cell.get('sheet'),cell.get('address')) for cell in json.loads(r['cells_json'] or '[]')})
 if file_hashes is None:blocks,cells=membership()
 else:
  if key not in file_hashes:file_hashes[key]=membership()
  blocks,cells=file_hashes[key]
 return (r['excerpt'],loc.get('page'),loc.get('line')) in blocks or (r['excerpt'],loc.get('sheet'),loc.get('address')) in cells

def _resolve_source_roles(case_id,eid,source_roles):
 """Return list of {'role','bidder_id'} dicts for eid, falling back to DB if omitted from context."""
 if eid in source_roles:return [source_roles[eid]]
 with db() as c:
  r=c.execute('SELECT m.role,m.bidder_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
 if r:return [dict(r)]
 if eid.startswith('material:'):
  from backend.material_analysis.store import read_source
  try:value=read_source(case_id,eid,check=False)
  except (LookupError,ValueError,OSError):return []
  if value.get('kind')=='relation' and value.get('payload',{}).get('parents'):
   roles=[]
   for parent in value['payload']['parents']:
    roles.extend(_resolve_source_roles(case_id,parent,source_roles))
   if roles:return roles
  with db() as c:owner=c.execute('SELECT role,bidder_id FROM document_metadata WHERE file_id=?',(value['file_id'],)).fetchone()
  if owner:return [{**dict(owner),'source_kind':value['kind']}]
 return []


def _relevant_evidence_ids(task,state,ctx):
 relevant=set(task.get('evidence_ids',[])) or set(state.get('support_ids',[]))
 relevant.update(eid for event in state.get('tool_history',[]) if event.get('status')=='ok' for eid in event.get('evidence_ids',[]))
 if task.get('task_kind') in ('request','material_gap','screen_review','material_analysis','discovery'):
  relevant.update(ctx.get('source_excerpts',{}))
 return relevant


def _validate_supported_references(case_id,task,outcome,state,ctx):
 """Return structured diagnostic dict on failure, or None when valid."""
 facts={q['evidence_id'] for q in outcome.get('facts',[]) if isinstance(q,dict) and isinstance(q.get('evidence_id'),str)}
 relevant=_relevant_evidence_ids(task,state,ctx)
 if not facts:
  return {'reason_code':'empty_facts','hypothesis_id':task['id'],'cited_evidence_ids':[],'message':'支持结论缺少原文事实引用（facts为空），请补充可核验原文ID。'}
 if not facts.intersection(relevant):
  return {'reason_code':'facts_not_relevant','hypothesis_id':task['id'],'cited_evidence_ids':sorted(facts),'relevant_sample':sorted(relevant)[:8],'message':'引用的证据ID未命中当前调查事项或本轮工具核查来源，请改用本事项相关原文ID。'}
 expected_subjects=sorted({s for s in task.get('subjects',[]) if s})
 if expected_subjects and task.get('tool') in ('compare_documents','screen_deposit_sources','screen_bid_handlers','screen_management_members'):
  owners=set()
  for eid in facts:
   for info in _resolve_source_roles(case_id,eid,ctx.get('source_roles',{})):
    if info.get('role') in ('bid','quote') and info.get('bidder_id'):owners.add(info['bidder_id'])
  if owners and len(owners)<len(expected_subjects):
   missing=sorted(set(expected_subjects)-owners)
   return {'reason_code':'incomplete_subject_coverage','hypothesis_id':task['id'],'cited_evidence_ids':sorted(facts),'expected_subjects':expected_subjects,'covered_subjects':sorted(owners),'missing_subjects':missing,'message':f'跨投标人比对结论缺少主体原文覆盖（已覆盖：{"、".join(sorted(owners))}；缺少：{"、".join(missing)}），请补充各方原文引用。'}
 return None


def final_node(s):
 from backend.agent.context import request_context,active_tasks
 from backend.agent.conclusions import close,Outcome
 r=store.check_run(s['run_id']);tasks=active_tasks(s);ctx=request_context(s,phase='conclusion');ctx['phase']='conclusion'
 instruction='逐项核对当前hypotheses与source_excerpts，返回JSON {"outcomes":[{"hypothesis_id":"原ID","status":"supported|explained|needs_materials|incomplete","reason":"具体事实与适用范围","facts":[{"evidence_id":"原文ID","quote":"逐字原文"}],"normal_checks":[{"evidence_id":"原文ID","quote":"能回答正常解释的逐字原文"}],"remaining":[]}]}。每个当前项必须有结果。source_excerpts之外的内容须先调用工具读取，不能编造引文。supported/explained须同时有事实和正常解释依据。uploaded_record_fact只判断上传记录明示事实，不要求证明银行验真或违法行为。material_gap须核对所缺具体字段；仅允许explained（原文或人工标注已解决缺口）、needs_materials（字段仍缺失）、incomplete。确认缺口存在不是调查完成，必须needs_materials并写清人、材料、字段，禁止supported。不能用无关材料作正常解释。screen_review只核对已有分类，不把一般重复立成异常。无法回答时列出具体未核实事实。'
 from backend.material_analysis.jobs import enabled as risk_enabled
 if risk_enabled() and any(h.get('task_kind')!='request' for h in tasks):
  from backend.tools.assessment_contract import RULES
  ctx['risk_requirements']={k:v[1] for k,v in RULES.items()}
  instruction+=' 本轮必须把材料事实和围串标风险分开：仅相似/复用、身份尾号或普通要求不能发布风险。先自主读取招标要求、相关附件和具体正常解释，不将这些常规动作交给用户。每项可增加risk对象：{decision:risk|explained|insufficient|needs_materials,rule_id:R01至R07,reason:具体异常,criteria:[{condition:风险条件原名,evidence_id:来源,quote:原文}],normal_checks:[{evidence_id:来源,quote:排除正常解释的原文}],anomaly:{evidence_id:来源,quote:具体异常原文},missing:[]}。criteria必须逐一回答risk_requirements对应条件。只支持相似事实时risk.decision=insufficient，不要求用户证明没有合法共同来源。仅在具体疑点缺少不可从现有材料取得的必要字段时列最小补材；不要把未提供可选材料当成缺项。status仍描述事实核实，risk独立描述风险判断。'
 coordination_tasks=[h for h in tasks if h.get('inputs',{}).get('coordination')]
 if coordination_tasks and len(coordination_tasks)==len(tasks):
  ctx.pop('risk_requirements',None)
  ctx['coordination_tasks']=[{'id':h['id'],'subjects':h['subjects'],'lot_id':h['lot_id']} for h in coordination_tasks]
  instruction='''核对当前报价协调事项。返回 JSON {"outcomes":[{"hypothesis_id":"原ID","status":"supported|explained|needs_materials|incomplete","reason":"根据原文说明核对结果","facts":[{"evidence_id":"来源ID"}],"normal_checks":[{"evidence_id":"能支持或排除正常解释的来源ID"}],"remaining":[]}]}。从 source_excerpts 选择完整来源ID，无需抄写原文。supported 的 facts 至少包含具体报价或竞争角色安排的沟通、双方各自正式投标文件中的标段或报价、沟通日期和投标截止日期。核查公开招标要求、合法共同服务或开标后整理等是否能解释此安排，并填写 normal_checks，可引用核对过的私下往来原文。判断范围限于上传记录。付款和保证金并非本事项的必要条件，费用未实际支付也不能解释掉已记录的投标前安排。若材料显示正常解释则 explained 并引用相关原文；若证据确实缺少则列出具体缺项。'''
 seen_invalid=set()
 ctx['quotation_guidance']='计算记录与材料标注也是原文字符串；请直接复制其中连续字段（如metrics内部字段），不要截取字段后自行补上JSON花括号或重新组装对象。'
 while True:
  data=call_json(s['run_id'],instruction,ctx);outcomes=data.get('outcomes',[])
  errors=[]
  if not isinstance(outcomes,list):errors.append('outcomes必须为数组')
  elif set(o.get('hypothesis_id') for o in outcomes if isinstance(o,dict))!={h['id'] for h in tasks}:errors.append('必须逐项返回当前hypothesis_id，不能遗漏或增加')
  else:
   for o in outcomes:
    if not isinstance(o,dict):errors.append('outcomes中的每项须为对象');continue
    if coordination_tasks and any(h['id']==o.get('hypothesis_id') for h in coordination_tasks):
     for field in ('facts','normal_checks'):
      if not isinstance(o.get(field),list):continue
      o[field]=[{**q,'quote':ctx['source_excerpts'].get(q.get('evidence_id'),'')}
                if isinstance(q,dict) and isinstance(q.get('evidence_id'),str) and 'quote' not in q else q
                for q in o[field]]
    if not o.get('normal_checks') and isinstance(o.get('risk'),dict) and isinstance(o['risk'].get('normal_checks'),list):
     o['normal_checks']=[{'evidence_id':q['evidence_id'],'quote':q['quote']} for q in o['risk']['normal_checks'] if isinstance(q,dict) and isinstance(q.get('evidence_id'),str) and isinstance(q.get('quote'),str) and q['quote']]
    try:Outcome.model_validate(o)
    except ValidationError as exc:
     errors.extend('字段'+'.'.join(map(str,e['loc']))+'：'+e['msg'] for e in exc.errors(include_input=False));continue
    # A model may join individually exact source lines that were not adjacent.
    # Preserve them as separate literal references, never as a fabricated block.
    from backend.agent.claim_validation import source_text
    for field in ('facts','normal_checks'):
     literal=[]
     for q in o.get(field,[]):
      if q['evidence_id'] in set(s.get('evidence_ids',[]))|set(ctx.get('source_excerpts',{})):
       try:source=source_text(r['case_id'],q['evidence_id'])
       except (ValueError,LookupError,OSError):source=''
      else:source=''
      lines=q['quote'].splitlines()
      if q['quote'] not in source and len(lines)>1 and all(line and line in source for line in lines):
       literal.extend({'evidence_id':q['evidence_id'],'quote':line} for line in lines)
       store.emit(s['run_id'],'quote_fragments',{'evidence_id':q['evidence_id'],'field':field,'fragments':len(lines)})
      else:literal.append(q)
     o[field]=literal
    if any(h['id']==o['hypothesis_id'] and h.get('task_kind')=='material_gap' for h in tasks) and o['status']=='supported':errors.append('material_gap确认字段缺失必须needs_materials并将任务中的具体缺项写入remaining；只有已有原文或人工确认真正解决缺项才能explained，不能因证实缺项存在而supported')
    if o['status']=='needs_materials' and not o.get('remaining'):
     if not seen_invalid:errors.append('needs_materials必须在remaining中列明具体缺失字段或材料')
     else:o['remaining']=[o.get('reason') or '需补充具体缺失材料以完成核验']
    if o['status']=='supported' and not o.get('facts') and not seen_invalid:errors.append('supported必须填写facts逐字事实引文')
    if o['status'] in ('supported','explained') and not o.get('normal_checks'):errors.append('必须填写normal_checks，逐字引用能回答正常解释的原文；允许与facts引用同一来源，但内容必须回答付款/收款、方向、岗位等具体解释')
    for q in o.get('facts',[])+o.get('normal_checks',[]):
     if q['evidence_id'] not in set(s.get('evidence_ids',[]))|set(ctx.get('source_excerpts',{})):errors.append('引用ID不属于允许来源：screen不是合法ID；请使用source_excerpts中的完整来源ID，不能自行命名或引用screen字段');continue
     from backend.agent.claim_validation import source_text
     try:exact_source=source_text(r['case_id'],q['evidence_id'])
     except (ValueError,LookupError,OSError):
      store.emit(s['run_id'],'evidence_validation_failed',{'reason_code':'unverified_source','hypothesis_id':o['hypothesis_id'],'cited_evidence_ids':[q['evidence_id']],'message':'引用来源原件或记录核验未通过'})
      if not seen_invalid:errors.append(f'引用来源 {q["evidence_id"]} 无法核验，请改用已核验的source_excerpts来源ID')
      continue
     if q['quote'] not in exact_source:errors.append('quote必须是该ID原文中连续逐字存在的片段，不能用...或省略号拼接，不能修改标点；请从source_excerpts重新复制完整句子')
    if o['status']=='supported' and not seen_invalid:
     task_match=next((h for h in tasks if h['id']==o['hypothesis_id']),None)
     if task_match:
      ref_issue=_validate_supported_references(r['case_id'],task_match,o,s,ctx)
      if ref_issue:errors.append(ref_issue['message'])
  if not errors:break
  if seen_invalid:
   if not s.get('active_ids') or not isinstance(outcomes,list) or not outcomes:
    raise ValueError('invalid_model_output')
   store.emit(s['run_id'],'evidence_validation_failed',{'reason_code':'invalid_model_output','hypothesis_id':tasks[0]['id'] if tasks else '','errors':errors[:5],'message':'模型结论在修复后仍未通过引文或格式校验'})
   outcomes=[{'hypothesis_id':h['id'],'status':'incomplete','reason':'本项结论未通过原文引文校验，暂列为待核实。','facts':[],'normal_checks':[],'remaining':errors[:2] or ['本项模型输出未通过原文引文校验，需人工核对原文。']} for h in tasks]
   break
  fingerprint=json.dumps(data,ensure_ascii=False,sort_keys=True)
  if fingerprint in seen_invalid:raise ValueError('invalid_model_output')
  seen_invalid.add(fingerprint);ctx['previous_response']=data;ctx['correction']=errors

  store.emit(s['run_id'],'model_output_repair',{'phase':'conclusion','errors':errors})
 review_map={};reviewed={}
 if any(o.get('status') in ('supported','explained') for o in outcomes):
  from backend.agent.claim_validation import source_text
  excerpts={}
  allowed=set(s.get('evidence_ids',[]))|set(ctx['source_excerpts'])
  for outcome in outcomes:
   risk=outcome.get('risk') or {}
   quotes=outcome.get('facts',[])+outcome.get('normal_checks',[])
   for key in ('criteria','normal_checks'):
    if isinstance(risk.get(key),list):quotes.extend(risk[key])
   if isinstance(risk.get('anomaly'),dict):quotes.append(risk['anomaly'])
   for quote in quotes:
    if not isinstance(quote,dict):continue
    eid=quote.get('evidence_id');literal=quote.get('quote')
    if not isinstance(eid,str) or eid not in allowed or not isinstance(literal,str) or not literal:continue
    if eid not in excerpts:excerpts[eid]=(source_text(r['case_id'],eid),[])
    original,ranges=excerpts[eid]
    start=original.find(literal)
    if start>=0:ranges.append((max(0,start-100),min(len(original),start+len(literal)+100)))
  review_sources={}
  for eid,(original,ranges) in excerpts.items():
   merged=[]
   for start,end in sorted(set(ranges)):
    if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
    else:merged.append((start,end))
   if merged:review_sources[eid]='\n[不连续的原文片段]\n'.join(original[start:end] for start,end in merged)
  review_instruction='独立复核每个outcome：引文是否逐字存在、是否支持task.statement、是否回答正常解释、主体/岗位/项目/标段是否相符。uploaded_record_fact仅核对上传记录明示事实，不要求银行验真或违法认定；screen_review允许依据双方标题、项目字段解释一般重复，不凭缺少模板就否定普通项目信息。pending是调查前状态，不是拒绝证据。material_gap必须回答所缺字段是否存在。返回JSON {"reviews":[{"hypothesis_id":"ID","valid":true,"remaining":[],"reason":"具体理由"}]}。风险研判还须独立返回risk_valid布尔值：确有具体异常及适用范围、逐项条件和正常解释反证时才能true；仅支持重复、语义相似或图像复用事实时为false，不要求用户排除所有可能的公共来源。不得以工具成功代替内容判断。'
  review_context={'phase':'independent_review','tasks':[{k:h.get(k) for k in ('id','statement','scope','task_kind','normal_explanations')} for h in ctx['hypotheses']],'outcomes':outcomes,'sources':review_sources,'source_roles':{eid:role for eid,role in ctx['source_roles'].items() if eid in review_sources}}
  if all(h.get('task_kind')=='request' for h in tasks):
   review_instruction='独立核对引文、主体及缺项。只判断上传事实。返回JSON {"reviews":[{"hypothesis_id":"ID","valid":true,"remaining":[],"reason":"依据"}]}。'
   review_context['tasks']=[{k:h.get(k) for k in ('id','statement','scope')} for h in ctx['hypotheses']]
   review_context.pop('source_roles',None)
  if coordination_tasks:
   review_context['coordination_tasks']=ctx['coordination_tasks']
   review_instruction+=' 对报价协调任务，在对应 reviews 元素内另给 risk_valid。投标前双方沟通确实涉及安排竞争角色或报价，且与两家同项目同标段的正式投标相符，并核查了公开招标要求或合法共同服务等解释时，risk_valid=true。记录中仅有计划、付款未确认等情况应如实说明；是否付款不是报价协调的必要条件。'
  review=call_json(s['run_id'],review_instruction,review_context)
  reviewed={v.get('hypothesis_id'):v for v in review.get('reviews',[])}
  review_map={k:v.get('valid') is True for k,v in reviewed.items()}
  for o in outcomes:
   v=reviewed.get(o.get('hypothesis_id'),{})
   if not v.get('valid'):
    o['status']='incomplete';o['remaining']=v.get('remaining') or ['本项独立复核尚未通过，需继续核对原文与判断依据。']
   elif isinstance(v.get('remaining'),list):o['remaining']=v['remaining']
 for outcome in outcomes:
  if outcome.get('status')!='supported':continue
  task=next(h for h in tasks if h['id']==outcome['hypothesis_id'])
  ref_issue=_validate_supported_references(r['case_id'],task,outcome,s,ctx)
  if ref_issue:
   store.emit(s['run_id'],'evidence_validation_failed',ref_issue)
   outcome['status']='incomplete'
   outcome['remaining']=[ref_issue['message']]
   outcome['reason']=ref_issue['message']
   review_map[task['id']]=False
 allowed=set(s.get('evidence_ids',[]))|set(ctx.get('source_excerpts',{}))
 from backend.agent.claim_validation import source_text
 for outcome in outcomes:
  if outcome.get('status')=='incomplete':
   for field in ('facts','normal_checks'):
    valid_quotes=[]
    for q in outcome.get(field,[]):
     if isinstance(q,dict) and q.get('evidence_id') in allowed:
      try:
       if q.get('quote','') in source_text(r['case_id'],q['evidence_id']):valid_quotes.append(q)
      except (ValueError,LookupError,OSError):pass
    outcome[field]=valid_quotes
 completed=close(r['case_id'],tasks,outcomes,allowed,lambda task,out:review_map.get(task['id'],False))
 if risk_enabled():
  from backend.material_analysis.adjudication import model_gate
  for h in completed:
   out=next(o for o in outcomes if o['hypothesis_id']==h['id']);h['risk']=model_gate(r['case_id'],h,out,reviewed.get(h['id'],{}))
   if h.get('inputs',{}).get('coordination'):
    decision=h['risk']
    if decision['decision']=='risk':h.update(status='supported',unresolved=[],stop_reason=decision['reason'],support=decision['evidence_ids'])
    elif decision['decision']=='needs_materials':h.update(status='needs_materials',unresolved=decision['missing'],stop_reason=decision['reason'],support=decision['evidence_ids'])
    elif decision['decision']=='incomplete':h.update(status='incomplete',unresolved=['核实报价往来与正式投标材料的对应关系。'],stop_reason=decision['reason'],support=decision['evidence_ids'])
   if h.get('task_kind') in ('material_analysis','discovery') and h['risk']['decision']=='insufficient' and h['status']!='incomplete':h.update(status='closed',unresolved=[],stop_reason='已完成对应核对，未取得足以发布围串标风险的具体异常依据。')
 updates={h['id']:h for h in completed};merged=[updates.get(h['id'],h) for h in s['hypotheses']]
 store.save_tasks(s['run_id'],merged)
 for h in completed:store.emit(s['run_id'],'task_completed',{'task_id':h['id'],'status':h['status'],'reason':h['stop_reason'],'completed':sum(t['status'] in ('supported','explained','closed') for t in merged),'total':len(merged)})
 # Direct callers receive the same result shape; queue execution publishes once
 # all items have reached a meaningful state.
 final={'claims':[],'hypotheses':merged,'missing':[x for h in merged for x in h['unresolved']],'counter_tools_completed':bool(s.get('counter_done')),'counterchecked':all(h['status'] in ('supported','explained','closed') for h in merged),'investigation_status':'completed' if all(h['status'] in ('supported','explained','closed') for h in merged) else 'waiting_input'}
 if not s.get('active_ids'):
  from backend.agent.assessment_updates import publish
  publish(r,json.loads(r['screen_json']),merged,final['investigation_status'])
  store.update(s['run_id'],status=final['investigation_status'],final_json=json.dumps(final,ensure_ascii=False))
 return {'hypotheses':merged,'final':final}


def select_task(s):
 store.check_run(s['run_id']);tasks=s.get('hypotheses',[]);store.save_tasks(s['run_id'],tasks)
 current=next((h for h in tasks if h['status']=='pending'),None)
 if not current:return {'active_ids':[],'queue_complete':True}
 summary=s.get('case_summary',s.get('summary',[]))
 if current.get('tool'):
  summary=[x for x in summary if x['tool']==current['tool'] and (not current.get('inputs',{}).get('a') or x.get('inputs')==current['inputs'])]
 elif current.get('task_kind')!='screen_review':summary=[]
 store.emit(s['run_id'],'task_started',{'task_id':current['id'],'statement':current['statement'],'completed':sum(h['status'] in ('supported','explained','closed') for h in tasks),'total':len(tasks)})
 return {'active_ids':[current['id']],'summary':summary,'tool_history':[],'tool_summary':{},'steps':0,'counter_done':False,'counter_done_keys':[],'counter_evidence':[],'counter_failed':False,'queue_complete':False,'read_ranges':{}}


def route_selected(s):
 from backend.agent.context import active_tasks
 from backend.agent.quote_review import applies
 if s.get('queue_complete'):return 'finish_queue'
 task=active_tasks(s)[0]
 return 'quote_review' if applies(task) else 'plan'


def review_quotation(s):
 from backend.agent.context import active_tasks
 from backend.agent.quote_review import complete
 run=store.check_run(s['run_id']);current=active_tasks(s)[0]
 updated=complete(run,current,call_json)
 tasks=[updated if h['id']==updated['id'] else h for h in s['hypotheses']]
 store.save_tasks(s['run_id'],tasks)
 store.emit(s['run_id'],'task_completed',{'task_id':updated['id'],'status':updated['status'],
  'reason':updated['stop_reason'],'completed':sum(h['status'] in ('supported','explained','closed') for h in tasks),'total':len(tasks)})
 return {'hypotheses':tasks}


def finish_queue(s):
 r=store.check_run(s['run_id']);tasks=s.get('hypotheses',[]);waiting=any(h['status']=='needs_materials' for h in tasks);failed=any(h['status'] in ('pending','incomplete') for h in tasks);resolved=any(h['status'] in ('supported','explained','closed') for h in tasks)
 status=('partial' if resolved else 'failed') if failed else 'waiting_input' if waiting else 'partial' if s.get('material_discovery',{}).get('deferred') else 'completed'
 store.emit(s['run_id'],'status',{'status':'running','stage':'publishing'})
 final={'claims':[{'text':h['stop_reason'],'evidence_ids':h['support']} for h in tasks if h['status']=='supported' and h.get('task_kind')!='screen_review'],'hypotheses':tasks,'missing':list(dict.fromkeys(x for h in tasks for x in h['unresolved'])),'counter_tools_completed':all(h['status'] in ('supported','explained','closed') for h in tasks),'counterchecked':all(h['status'] in ('supported','explained','closed') for h in tasks),'investigation_status':status,'basis':'investigation' if tasks or s.get('material_discovery',{}).get('checked') else 'rules_only','discovery':s.get('material_discovery',{}),'result_published':True,'agent_engine_version':ENGINE_VERSION,'material_revision':r['material_revision']}
 from backend.material_analysis.investigation import publish_results
 publish_results(r,tasks)
 from backend.agent.assessment_updates import publish
 publish(r,json.loads(r['screen_json']),tasks,status)
 if not tasks:
  complete=any(g.get('status')=='ok' for g in json.loads(r.get('screen_json') or '{}').get('results',[]))
  final['rule_summary']=('在已完成的规则检查范围内，未发现需进一步调查的线索。本次未开展模型深度核查。' if complete else '当前材料尚未形成完整有效的规则检查结果，请核对初筛覆盖范围。本次未开展模型深度核查。') if s.get('documents') else '尚无可核查的材料，请先导入材料并确认信息。本次未开展模型深度核查。'
 store.save_tasks(s['run_id'],tasks);store.update(s['run_id'],status=status,final_json=json.dumps(final,ensure_ascii=False),error_code='unresolved_task' if failed else 'investigation_limit' if s.get('material_discovery',{}).get('deferred') else None)
 store.emit(s['run_id'],status,{'claims':0,'completed':sum(h['status'] in ('supported','explained','closed') for h in tasks),'total':len(tasks),'missing':final['missing']})
 return {'final':final,'queue_waiting':waiting and not failed}


def case_wait(s):
 response=interrupt({'type':'materials_needed','missing':s['final']['missing'],'material_revision':store.run_row(s['run_id'])['material_revision']})
 store.check_run(s['run_id'])
 if not isinstance(response,dict):raise ValueError('invalid_resume')
 note=response.get('note','');store.emit(s['run_id'],'resumed',{'note':note})
 tasks=[{**h,'status':'pending','unresolved':h['unresolved']+['补充说明：'+note]} if h['status']=='needs_materials' else h for h in s['hypotheses']]
 return {'hypotheses':tasks,'queue_complete':False,'queue_waiting':False}

def partial_node(s):
 tasks=[{**h,'status':'incomplete','stop_reason':'工具未成功完成，需要重试或核对材料'} if h['id'] in s.get('active_ids',[]) else h for h in s.get('hypotheses',[])]
 store.save_tasks(s['run_id'],tasks)
 return {'hypotheses':tasks}

def build_graph(saver):
 g=StateGraph(InvestigationState)
 nodes={'screen':load_screen,'explore':explore_materials,'select':select_task,'quote_review':review_quotation,'plan':plan,'execute':tool_node,'wait':wait_node,'counter':counter_plan,'counter_execute':counter_execute,'counter_next':counter_next,'final':final_node,'partial':partial_node,'finish_queue':finish_queue,'case_wait':case_wait,'rule_only':rule_only}
 for name,func in nodes.items():g.add_node(name,func)
 g.add_edge(START,'screen');g.add_conditional_edges('screen',route_screen,{'select':'select','rule_only':'rule_only','explore':'explore'});g.add_conditional_edges('explore',route_ready,{'select':'select','rule_only':'rule_only'});g.add_edge('rule_only',END)
 g.add_conditional_edges('select',route_selected,{'finish_queue':'finish_queue','quote_review':'quote_review','plan':'plan'});g.add_edge('quote_review','select')
 g.add_conditional_edges('plan',route_plan,{'wait':'wait','counter':'counter','execute':'execute'});g.add_edge('wait','select')
 g.add_conditional_edges('execute',route_after_tool,{'plan':'plan','counter':'counter','partial':'partial'})
 g.add_conditional_edges('counter',route_counter,{'final':'final','counter_execute':'counter_execute'})
 g.add_conditional_edges('counter_execute',route_after_counter,{'final':'final','partial':'partial','counter_next':'counter_next'});g.add_edge('counter_next','counter_execute')
 g.add_edge('final','select');g.add_edge('partial','select')
 g.add_conditional_edges('finish_queue',lambda s:'case_wait' if s.get('queue_waiting') else 'end',{'case_wait':'case_wait','end':END});g.add_edge('case_wait','select')
 return g.compile(checkpointer=saver)

def run_graph(run_id,resume=None,recover=False):
 row=store.check_run(run_id);DATA_DIR.mkdir(exist_ok=True)
 with SqliteSaver.from_conn_string(str(DATA_DIR/'agent-checkpoints.sqlite')) as saver:
  graph=build_graph(saver);config={'configurable':{'thread_id':row['thread_id']},'recursion_limit':512}
  if recover:
   snapshot=graph.get_state(config)
   if snapshot.values and (snapshot.values.get('agent_engine_version')!=ENGINE_VERSION or json.loads(row.get('screen_json') or '{}').get('agent_engine_version')!=ENGINE_VERSION):
    # Rebuild against current screening instead of replaying incompatible old
    # queue/context. The existing usage/budget stays on this same run.
    store.emit(run_id,'engine_updated',{'previous_engine':snapshot.values.get('agent_engine_version'),'previous_screen':json.loads(row.get('screen_json') or '{}'),'previous_final':json.loads(row.get('final_json') or '{}')})
    refreshed=load_screen({'run_id':run_id})
    if snapshot.values.get('agent_engine_version')=='agent-queue-v9-coordination-scope':
     old_screen=json.loads(row.get('screen_json') or '{}')
     current_screen=json.loads(store.run_row(run_id).get('screen_json') or '{}')
     if old_screen.get('snapshot_key') and old_screen['snapshot_key']==current_screen.get('snapshot_key'):
      completed={h['id']:h for h in snapshot.values.get('hypotheses',[]) if h['status'] in ('supported','explained','closed')}
      refreshed['hypotheses']=[completed.pop(h['id'],h) for h in refreshed['hypotheses']]
      refreshed['hypotheses'].extend(h for h in completed.values() if h.get('task_kind') in ('discovery','material_analysis'))
    ids={h['id'] for h in refreshed['hypotheses']}
    historical=[{**h,'status':'superseded','stop_reason':'已按当前材料和规则重新整理，原调查记录保留。'} for h in snapshot.values.get('hypotheses',[]) if h['id'] not in ids]
    store.save_tasks(run_id,historical)
    graph.update_state(config,{'run_id':run_id,**refreshed,'active_ids':[],'queue_complete':False,'queue_waiting':False},as_node='screen');snapshot=graph.get_state(config)
   if snapshot.values and not snapshot.next:
    tasks=[{**h,'status':'pending'} if h['status'] in ('pending','incomplete','needs_materials') else h for h in snapshot.values.get('hypotheses',[])]
    graph.update_state(config,{'hypotheses':tasks,'queue_complete':False,'queue_waiting':False,'agent_engine_version':ENGINE_VERSION},as_node='screen')
    snapshot=graph.get_state(config)
   if snapshot.values and any(task.interrupts for task in snapshot.tasks):
    from langgraph.types import Command
    result=graph.invoke(Command(resume=resume or {'note':''}),config)
   else:result=graph.invoke(None if snapshot.values else {'run_id':run_id},config)
  elif resume is None:result=graph.invoke({'run_id':run_id},config)
  else:
   from langgraph.types import Command
   result=graph.invoke(Command(resume=resume),config)
  return result
