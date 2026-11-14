"""Versioned business interpretation; raw matches remain inspectable observations."""
from backend.tools.assessment_contract import VERSION,RULES,TOOL_RULE,digest,references,observations

TITLES={'R01':'不同投标人的本次投标授权或办理主体身份一致','R02':'不同投标人的拟派管理人员身份一致','R03':'本次投标关键主体字段出现其他投标人信息','R04':'自主方案存在经核实的异常对应','R05':'自主报价存在经核实的异常规律','R06':'上传回单记载的保证金付款账户一致','R07':'可比历史交易存在持续异常行为'}

def assess(snapshot, verify=None):
 values=observations(snapshot);issues={};checks=[];gaps=[]
 context=snapshot.get('procurement_context',{'regime':'unknown','method':'unknown','evidence_ids':[],'legal_finding':False})
 if context.get('evidence_ids') and (verify is None or not all(verify(e) for e in context['evidence_ids'])):context={'regime':'unknown','method':'unknown','evidence_ids':[],'legal_finding':False}
 if context.get('regime') in ('unknown','conflict') or context.get('method') in ('unknown','conflict'):
  gaps.append({'tool':'procurement_scope','state':'needs_materials','optional':False,'reason':['适用制度或招标方式缺少明确来源或存在冲突；仅输出材料事实，不认定法定情形']})
 checks.append({'tool':'procurement_scope','state':'needs_materials' if gaps else 'completed','optional':False,'reasons':[context.get('regime','unknown'),context.get('method','unknown')],'evidence_ids':context.get('evidence_ids',[])})
 groups=snapshot.get('results',[])
 for group in groups:
  temporal=group.get('metrics',{}).get('temporal_review')
  if temporal:
   checks.append({'tool':'history_behavior_scope','state':temporal['state'],'optional':True,'reasons':['历史范围字段缺失：'+','.join(temporal.get('missing_fields',[]))] if temporal['state']=='not_evaluated' else ['已按同类型、区域、有效参投主体及时间筛查重复中标顺序；仍需调查正常解释']})
  optional=group['tool'] in ('screen_history','screen_participation','screen_deposit_sources')
  state={'ok':'completed','partial':'partial','error':'failed','needs_input':'needs_materials'}.get(group.get('status'),'not_executed')
  checks.append({'tool':group['tool'],'state':state,'optional':optional,'reasons':group.get('warnings',[]),'scope':group.get('inputs',{})})
  if state in ('failed','partial','needs_materials'):
   gaps.append({'tool':group['tool'],'state':state,'optional':optional,'reason':group.get('warnings',[])})
 for obs in values:
  if obs['status']!='needs_investigation':continue
  c=obs['candidate'];rule=obs['rule_id'];refs=obs['evidence_ids'];lot=c.get('lot_id','')
  valid=bool(refs) and verify is not None and all(verify(e) for e in refs)
  # Only tool-verified complete identity and scope facts can be promoted here.
  identity=rule in ('R01','R02') and c.get('relation')=='identifier_match' and bool(c.get('identity_key')) and c.get('current_assignment_verified') is True and bool(lot)
  deposit=rule=='R06' and c.get('verified_outgoing_deposit') is True and bool(lot)
  subjects=sorted(set(c.get('subjects',[])))
  supported=valid and len(subjects)>=2 and (identity or deposit)
  if supported:
   roles=sorted(c.get('roles',[]))
   key=digest([VERSION,snapshot['case_id'],lot,rule,subjects,c.get('identity_key') or c.get('payer_key'),sorted(zip(c.get('subjects',[]),c.get('roles',[])))])
   issue=issues.setdefault(key,{'id':key,'case_id':snapshot['case_id'],'lot_id':lot,'rule_id':rule,'rule_version':VERSION,'regime':context['regime'],'procurement_method':context['method'],'scope_evidence_ids':context.get('evidence_ids',[]),'title':TITLES[rule],'subjects':subjects,'roles':roles,'evidence_ids':[],'counterevidence_ids':[],'observation_ids':[],'status':'supported_for_review','reason':{'R01':'两家本次授权记录指向同一主体。','R02':'证件编号一致，双方均在本标段本次拟派人员名单中。','R06':'回单的付款账户与付款户名一致，均记载保证金支出。'}[rule],'material_revision':snapshot['material_revision']})
   issue['evidence_ids']=sorted(set(issue['evidence_ids']+refs));issue['observation_ids'].append(obs['id']);obs.update(status='supported_for_review',issue_id=key)
  elif not valid:obs['reason']='来源尚未核验或无效；不能升级为问题'
  else:obs['reason']='需核查具体事实、正常解释及适用范围'
 # Missing optional external records describe coverage, rather than fail every case.
 for tool,rule in [('screen_deposit_sources','R06')]:
  if not any(g['tool']==tool for g in groups):checks.append({'tool':tool,'rule_id':rule,'state':'not_evaluated','optional':True,'reasons':['尚未提供受控付款记录；未连接银行']})
 incomplete=any(not g['optional'] for g in gaps) or bool(snapshot.get('warnings'))
 return {'procurement_context':context,'version':VERSION,'case_id':snapshot['case_id'],'material_revision':snapshot['material_revision'],'rule_version':VERSION,'issues':list(issues.values()),'observations':values,'checks':checks,'gaps':gaps,'issue_count':len(issues),'observation_count':len(values),'raw_candidate_count':sum(len(g.get('findings_candidates',[])) for g in groups),'execution_state':'completed','coverage_state':'partial' if incomplete else 'completed','status':'partial' if incomplete else 'completed','investigation_status':'not_started','notice':'业务初筛事实供人工核查，不构成违法认定。'}
