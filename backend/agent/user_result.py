"""Versioned business projection; never forwards graph state or raw receipts."""
import json,hashlib
LABELS={'queued':'等待深度调查','running':'正在深度调查','completed':'深度调查完成','waiting_input':'需要补充材料','recoverable':'深度调查已暂停','failed':'本次深度调查未完成','cancelled':'本次深度调查已取消','partial':'仅完成部分深度调查'}
ERRORS={'investigation_limit':'本轮深度调查已达到执行限额，已保存进度。继续时将开启新一轮额度，仅处理未完成事项。','context_limit':'此前的调查请求过长。继续调查将重新整理证据后重试，已有进度和用量保留。','screen_not_ready':'规则初筛尚未完成，请到调查工作台继续初筛后重试。','model_not_configured':'调查服务尚未配置，请联系管理员。','materials_changed':'材料已变化，以下结果属于上次材料版本。','rules_changed':'检查规则已更新，请依据当前材料重新核查。','service_restarted':'服务重启，已保留核查进度，可继续未完成项。'}
ERRORS.update({'model_timeout':'调查服务响应超时，进度已保留，可继续重试。','model_connection_failed':'暂时无法连接调查服务，进度已保留。','model_authentication_failed':'调查服务配置验证失败，请联系管理员。','model_quota_exhausted':'调查服务商可用额度不足，请联系管理员处理后继续。','model_rate_limited':'调查服务暂时繁忙，进度已保留，请稍后继续。','invalid_model_output':'本次返回未形成有效结论，已有材料和进度保留。','model_output_truncated':'调查返回未完整结束，尚不能发布结论，请继续重试。','unsupported_claim_content':'结论引用未通过核验，尚未发布相应判断。','execution_failed':'深度调查发生异常，已有材料和有效结果保留。','unresolved_task':'部分调查事项尚未形成有效结论，可继续未完成事项。','context_budget':'单次材料内容过长，需要缩小调查范围后重新调查。'})

TASK_LABELS={'supported':'疑点得到支持','explained':'已有合理解释','needs_materials':'需要补充材料','incomplete':'尚未完成','pending':'尚未完成','superseded':'历史结果','closed':'未形成风险线索'}

def continuation_key(run):
 return hashlib.sha256((str(run.get('updated_at',''))+':'+str(run.get('model_calls',0))+':'+str(run.get('tool_calls',0))).encode()).hexdigest()[:24]

def effective_error(run):
 # Older workers lost planning_limit when mapping BudgetStop. Preserve the
 # stored event, but expose the correct continuation contract to the user.
 code=run.get('error_code')
 if code=='execution_failed' and run.get('status') in ('recoverable','cancelled'):
  from backend.db import db
  with db() as c:event=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='recoverable' ORDER BY seq DESC LIMIT 1",(run['id'],)).fetchone()
  if event and json.loads(event[0]).get('error_type')=='BudgetStop':return 'investigation_limit'
 return code

def build(run,tasks=None):
 old=json.loads(run.get('final_json') or '{}')
 tasks=[h for h in (tasks if tasks is not None else old.get('hypotheses',[])) if h.get('status')!='superseded'];error_code=effective_error(run)
 counts={s:sum(h.get('status')==s for h in tasks) for s in TASK_LABELS}
 completed=counts['supported']+counts['explained'];total=len(tasks)
 screen=json.loads(run.get('screen_json') or '{}');groups=screen.get('results',[])
 scope_counts={'groups':len(groups),'complete_groups':sum(g.get('status')=='ok' for g in groups)}
 rule_only=bool(old.get('basis')=='rules_only')
 if rule_only:summary=old.get('rule_summary') or '规则初筛范围内未发现需进一步调查的线索。本次未开展模型深度核查。'
 elif not tasks and old.get('discovery',{}).get('checked'):summary='本轮已完成受控补充检索，未形成需要继续核查的新线索。结论仅限已检查范围，不代表其他可能性均已排除。'
 elif not completed:summary='尚未形成有效核查结论。' if run['status']!='running' else '正在深度调查材料，完成后将在这里显示结论。'
 else:summary=f'本次共核查{total}项，已完成{completed}项；{counts["supported"]}项判断有原文依据，{counts["explained"]}项已有合理解释。'
 if completed<total:summary+=f'其余{total-completed}项尚未完成，不能据此判断整个项目无异常。'
 items=[]
 for h in tasks:
  status=h.get('status','superseded')
  refs=list(dict.fromkeys([*h.get('support',[]),*h.get('counterevidence',[])]))
  statement=h.get('statement','待核查事项')
  if statement==f"核实{h.get('tool')}观察的业务含义":statement={'compare_documents':'核实材料重复内容的来源与编制情况','analyze_quote_pattern':'核实报价条目的对应关系及计价差异'}.get(h.get('tool'),'核实已有材料记录与正常解释')
  items.append({'ref':h.get('id',''),'label':('已核实的材料事实' if status=='supported' and h.get('scope')=='uploaded_record_fact' else TASK_LABELS.get(status,'尚未完成')),'status':status if status in TASK_LABELS else 'incomplete','subject':statement,'conclusion':h.get('stop_reason','') or '该项尚未形成有效结论。','sources':refs,'remaining':list(dict.fromkeys(h.get('unresolved',[])))})
 # Older conclusions may contain only claims. Preserve them as explicitly historical text.
 if not items:
  for claim in old.get('claims',[]):items.append({'ref':'','label':'已保存的历史结论','status':'superseded','subject':'历史核查记录','conclusion':claim.get('text',''),'sources':claim.get('evidence_ids',[]),'remaining':[]})
 from backend.material_analysis.presentation import prose
 for item in items:
  for field in ('subject','conclusion'):item[field]=prose(item[field])
  item['remaining']=[prose(v) for v in item['remaining']]
 from backend.material_analysis.jobs import enabled
 if enabled():
  from backend.api.material_analysis import view
  from backend.agent.graph import ENGINE_VERSION
  current=screen.get('agent_engine_version')==ENGINE_VERSION
  if current:
   projection=view(run['case_id'],limit=100000);visible=[{'ref':r['id'],'label':r['label'],'status':'supported' if r['state']=='risk' else 'needs_materials','subject':r['title'],'conclusion':r['reason'],'sources':r['evidence_ids'],'remaining':r['remaining']} for r in projection['items']]
   for h in tasks:
    d=h.get('risk',{});state=d.get('decision')
    if h.get('task_kind')!='request':continue
    visible.append({'ref':h.get('id',''),'label':'发现风险线索' if state=='risk' else '需要补充材料' if h.get('status')=='needs_materials' else '指定核查结论','status':'supported' if state=='risk' else h.get('status','needs_materials'),'subject':prose(d.get('title') or h['statement']),'conclusion':prose(d.get('reason') or h.get('stop_reason','')),'sources':d.get('evidence_ids') or list(dict.fromkeys(h.get('support',[])+h.get('counterevidence',[]))),'remaining':[prose(v) for v in (d.get('missing') or h.get('unresolved',[]))]})
   summary=projection['investigation']['summary'];items=visible
   if projection['investigation'].get('run_id')!=run['id']:
    from backend.agent.presentation import snapshot
    own=snapshot(run,tasks=tasks);summary=own['summary'];items=[{'ref':'','label':v['label'],'status':v['status'],'subject':v['title'],'conclusion':v['reason'],'sources':v['evidence_ids'],'remaining':v['remaining']} for v in own['conclusions']]
   completed=sum(h.get('status') in ('supported','explained','closed') for h in tasks)
  else:
   from backend.agent.presentation import snapshot
   historic=snapshot(run,tasks=tasks);summary=historic['summary'];items=[{'ref':'','label':r['label'],'status':r['status'],'subject':r['title'],'conclusion':r['reason'],'sources':r['evidence_ids'],'remaining':r['remaining']} for r in historic['conclusions']]
 return {'version':1,'label':('仍有事项待核实' if run['status']=='completed' and completed<total else LABELS.get(run['status'],'状态暂不可用')),'summary':summary,'basis':'rules_only' if rule_only else 'investigation','total':total,'completed':completed,'items':items,'missing':list(dict.fromkeys(prose(q) for h in tasks if h.get('status')=='needs_materials' for q in h.get('unresolved',[]))),'scope':{**scope_counts,'material_revision':run['material_revision'],'notice':'结论仅限已检查材料和事项，不构成串通或违法认定。未覆盖的范围请对照原规则初筛检查记录。'},'notice':ERRORS.get(error_code,'本次深度调查未完成，已有材料和有效结果已保留。可重试未完成项。' if run['status'] in ('failed','partial') else ''),'can_continue':error_code=='investigation_limit','continuation_key':continuation_key(run)}

def save_partial(run_id,status,code):
 from backend.agent import store
 from backend.db import db
 run=store.run_row(run_id)
 with db() as c:tasks=[json.loads(r[0]) for r in c.execute('SELECT payload_json FROM agent_task_queue WHERE run_id=? ORDER BY ordinal',(run_id,))]
 if not tasks:return
 final={'claims':[],'hypotheses':tasks,'missing':list(dict.fromkeys(q for h in tasks if h['status']=='needs_materials' for q in h.get('unresolved',[]))),'investigation_status':status}
 store.update(run_id,final_json=json.dumps(final,ensure_ascii=False))
