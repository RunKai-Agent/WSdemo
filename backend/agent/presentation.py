"""One read-only investigation state for progress, actions and published conclusions."""
import json
from backend.db import db
from backend.material_analysis.presentation import prose
TERMINAL=('completed','failed','cancelled','partial','recoverable','waiting_input')
PHASES={'queued':'等待开始','preparing':'正在整理材料','investigating':'正在核对疑点与原文','concluding':'正在形成调查结论','reviewing':'正在复核判断依据','publishing':'正在保存调查结论','completed':'深度调查已完成','failed':'深度调查未完成','partial':'仅完成部分调查','cancelled':'深度调查已取消','recoverable':'深度调查已暂停','waiting_input':'等待补充材料'}

def snapshot(run=None,case_id=None,tasks=None,screening_risks=None,*,include_conclusions=True):
 from backend.agent.graph import ENGINE_VERSION
 from backend.s9.jobs import rules_key
 if run is None:
  with db() as c:r=c.execute('SELECT * FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  if not r:return {'order':0,'run_id':None,'status':'none','phase':'none','label':'尚未开始深度调查','summary':'尚未开始深度调查。','stale':False,'published':False,'active':False,'version':0,'conclusions':[],'progress':{'total':0,'completed':0,'mode':'none','percent':None},'action':'start'}
  run=dict(r)
 cid=run['case_id']
 with db() as c:
  c.execute('BEGIN')
  fresh=c.execute('SELECT * FROM agent_runs WHERE id=?',(run['id'],)).fetchone()
  if fresh:run=dict(fresh)
  latest_order=c.execute('SELECT MAX(rowid) FROM agent_runs WHERE case_id=?',(cid,)).fetchone()[0]
  order=c.execute('SELECT rowid FROM agent_runs WHERE id=?',(run['id'],)).fetchone()[0]
  current=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(cid,)).fetchone()
  events=c.execute('SELECT seq,type,payload FROM agent_events WHERE run_id=? ORDER BY seq DESC LIMIT 100',(run['id'],)).fetchall()
  if tasks is None:tasks=[json.loads(r[0]) for r in c.execute('SELECT payload_json FROM agent_task_queue WHERE run_id=? ORDER BY ordinal',(run['id'],))]
 screen=json.loads(run.get('screen_json') or '{}');final=json.loads(run.get('final_json') or '{}')
 if not tasks:tasks=final.get('hypotheses',[])
 tasks=[t for t in tasks if t.get('status')!='superseded']
 stale=not current or current[0]!=run['material_revision'] or bool(screen and screen.get('agent_engine_version')!=ENGINE_VERSION) or bool(screen.get('input_rules_key') and screen['input_rules_key']!=rules_key())
 historical=stale or latest_order>order
 completed=sum(t.get('status') in ('supported','explained','closed') for t in tasks);total=len(tasks)
 status=run['status'];published=status in ('completed','waiting_input','partial','failed','cancelled') and bool(final)
 if final.get('result_published') is False:published=False
 needs_recovery=status=='completed' and (not published or completed<total)
 phase='preparing'
 if status!='running':phase=status
 else:
  for e in events:
   p=json.loads(e['payload']);kind=e['type']
   if kind=='model_request':phase={'planning':'investigating','conclusion':'concluding','independent_review':'reviewing'}.get(p.get('phase'),'investigating');break
   if kind in ('task_started','tool_result','tool_cached'):phase='investigating';break
   if kind=='status' and p.get('stage')=='publishing':phase='publishing';break
   if kind=='screen':phase='investigating';break
 if needs_recovery:phase='partial'
 active=status in ('queued','running');label=PHASES.get(phase,'调查状态待确认')
 if status in ('failed','partial') and not run.get('model_calls') and not run.get('tool_calls'):label='深度调查未启动'
 if historical and not active:label='上次'+label
 hashes={}
 reasons={'supported':'已核实的材料事实','explained':'已有合理解释','closed':'未形成风险线索','needs_materials':'需要补充材料','incomplete':'尚未核实'};conclusions=[]
 if published and include_conclusions:
  if screening_risks is None:
   from backend.material_analysis.store import screening_risk_keys
   screening_risks=screening_risk_keys(cid,run['material_revision'])
  shown_risks=set()
  for h in tasks:
   if h.get('status') not in reasons:continue
   # Risks have their own evidence-bound canonical publication; avoid duplicates.
   if not historical and h.get('status')=='closed' and h.get('task_kind') in ('material_analysis','discovery'):continue
   risk=h.get('risk',{})
   decision=risk.get('decision')
   confirmed_initial_risk=not historical and decision=='risk' and risk.get('fact_key') in screening_risks
   if confirmed_initial_risk:
    if h['status']!='supported' or risk['fact_key'] in shown_risks:continue
    shown_risks.add(risk['fact_key'])
   elif not historical and (decision=='risk' or decision=='needs_materials' and h.get('inputs',{}).get('coordination')):continue
   refs=list(dict.fromkeys(h.get('support',[])+h.get('counterevidence',[])))
   from backend.agent.graph import verify_id
   valid=all(verify_id(cid,e,hashes) for e in refs)
   conclusions.append({'title':prose(h.get('statement','调查事项')),'reason':prose(h.get('stop_reason','该项尚未形成完整结论。')),'label':'已复核初筛线索' if confirmed_initial_risk else reasons[h['status']],'status':h['status'],'task_kind':h.get('task_kind'),'risk_fact_key':risk.get('fact_key') if decision=='risk' else None,'evidence_ids':refs if valid else [],'source_valid':valid,'remaining':[prose(v) for v in h.get('unresolved',[])]})
 if published and include_conclusions and not tasks:
  from backend.agent.graph import verify_id
  for claim in final.get('claims',[]):
   refs=claim.get('evidence_ids',[]);valid=all(verify_id(cid,e,hashes) for e in refs)
   conclusions.append({'title':'已保存的调查结论','reason':prose(claim.get('text','')),'label':'历史核对结果' if historical else '核对结果','status':'explained','task_kind':'legacy','evidence_ids':refs if valid else [],'source_valid':valid,'remaining':[]})
 if needs_recovery:summary='任务处理已结束，但调查结论尚未完整发布，需要恢复保存结果。'
 elif active:summary=PHASES.get(phase,'正在进行深度调查')+'。'
 elif status=='completed':
  summary=f'深度调查已完成，已处理{completed}项调查任务。'
  if not tasks:summary='已完成补充检索，未形成需要继续核实的新疑点。' if final.get('discovery',{}).get('checked') else '已完成现有规则结果整理，本次未执行模型补充调查。'
 else:summary=PHASES.get(phase,'调查尚未完成')+('，已有有效结果保留。' if completed else '，本次尚未形成有效结论。')
 if historical:summary='上次调查记录：'+summary+'该结论仅对应当时的材料与检查范围。'
 from backend.agent.user_result import continuation_key,effective_error,ERRORS
 notice=ERRORS.get(effective_error(run),'')
 if needs_recovery:notice='请继续深度调查，恢复未完成的结果发布。'
 resume=status in ('recoverable','waiting_input','cancelled','failed','partial') or needs_recovery or stale
 action='running' if active else 'adjust' if effective_error(run)=='context_budget' else 'resume' if resume else 'restart'
 mode='indeterminate' if active else 'none';percent=None
 if active and phase=='investigating' and total and completed<total:mode='determinate';percent=round(100*completed/total)
 if status=='completed' and published and not needs_recovery:mode='determinate';percent=100
 return {'order':order,'run_id':run['id'],'case_id':cid,'material_revision':run['material_revision'],'scope_revision':current[0] if current else None,'status':status,'phase':phase,'label':label,'summary':summary,'notice':notice,'stale':stale,'historical':historical,'active':active,'published':published,'needs_recovery':needs_recovery,'version':events[0]['seq'] if events else 0,'conclusions':conclusions,'progress':{'total':total,'completed':completed,'mode':mode,'percent':percent},'action':action,'can_continue':effective_error(run)=='investigation_limit','continuation_key':continuation_key(run),'scope_notice':'仅依据已检查的上传材料及本次调查事项形成结论，不代表所有可能性均已排除。'}
