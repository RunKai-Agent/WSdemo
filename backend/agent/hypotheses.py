"""Persistable investigation tasks; tool success alone never settles a hypothesis."""
import hashlib,json
from pydantic import BaseModel,Field
from typing import Literal

class Hypothesis(BaseModel):
 id:str
 observation_id:str
 case_id:str
 lot_id:str=''
 comparison_scope:dict=Field(default_factory=dict)
 subjects:list[str]=Field(default_factory=list)
 statement:str
 scope:Literal['uploaded_record_fact','business_anomaly']='business_anomaly'
 normal_explanations:list[str]
 unresolved:list[str]
 support:list[str]=Field(default_factory=list)
 counterevidence:list[str]=Field(default_factory=list)
 actions:list[dict]=Field(default_factory=list)
 status:Literal['pending','supported','explained','needs_materials','incomplete','superseded','closed']='pending'
 stop_reason:str=''
 material_revision:int
 rule_version:str
 tool:str=''
 inputs:dict=Field(default_factory=dict)
 evidence_ids:list[str]=Field(default_factory=list)
 task_kind:str='clue'
 risk:dict=Field(default_factory=dict)


def build(snapshot):
 from backend.tools.assessment_contract import observations
 tasks=[]
 presentation=snapshot.get('presentation')
 classified={r['id']:r for r in (presentation or {}).get('candidate_records',[])}
 for obs in observations(snapshot):
   if obs['status']!='needs_investigation':continue
   record=classified.get(obs['id'])
   if presentation and (not record or record['category'] not in ('clue','issue')):continue
   candidate=obs['candidate'];oid=obs['id'];tool=obs['tool']
   normal={'compare_documents':['招标指定内容','公共规范或范文','常规工法'],
    'analyze_quote_pattern':['共同定额或统一费率','舍入和计价口径差异'],
    'screen_management_members':['同名异人','历史业绩或不同标段'],
    'screen_bid_handlers':['共享账号','合法授权或代理机构'],
    'inspect_mixed_documents':['联合体、制造商或合法分包引用'],
    'screen_history':['资格、产能和区域成本差异'],
    'screen_deposit_sources':['相同的是收款账户而非付款账户','资金方向或款项性质不同；不能混作保证金付款']}.get(tool,['共同来源或合理业务关系'])
   tasks.append(Hypothesis(id=oid,observation_id=oid,case_id=snapshot['case_id'],
    comparison_scope=candidate.get('scope',{}),lot_id=obs.get('lot_id',''),subjects=obs.get('subjects',[]),
    tool=tool,inputs=(snapshot.get('results',[])[record['group_index']].get('inputs',{}) if record else {}),evidence_ids=obs['evidence_ids'],
    statement=candidate.get('interpretation') or {'compare_documents':'核实材料重复内容的来源与编制情况','analyze_quote_pattern':'核实报价条目的对应关系及计价差异'}.get(tool,'核实已有材料记录与正常解释'),scope='uploaded_record_fact' if tool in ('screen_deposit_sources','screen_bid_handlers','screen_management_members') else 'business_anomaly',
    normal_explanations=normal,unresolved=['核对原文、比较范围和正常解释'],
    material_revision=snapshot['material_revision'],rule_version=snapshot.get('input_rules_key','legacy')).model_dump())
 if presentation:
  for gap in presentation.get('tasks',[]):
   # Only gaps in supplied materials are investigation tasks. Absent optional
   # input families remain declared screening coverage, not invented cases.
   if gap.get('resolved_input') or not (gap.get('file_ids') or gap.get('source_id')):continue
   refs=set([gap['source_id']] if gap.get('source_id') else [])
   for group in snapshot.get('results',[]):
    if set(gap.get('file_ids',[])).intersection(v for k,v in group.get('inputs',{}).items() if k in ('a','b','file_id') and isinstance(v,str)):refs.update(group.get('evidence_ids',[]))
   tasks.append(Hypothesis(id=gap['id'],observation_id=gap['id'],case_id=snapshot['case_id'],statement=gap['summary'],task_kind='material_gap',normal_explanations=['先查已提供原文，确认是否确实缺少字段'],unresolved=[gap['summary']],evidence_ids=sorted(refs),inputs={'file_ids':gap.get('file_ids',[])},material_revision=snapshot['material_revision'],rule_version=snapshot.get('input_rules_key','legacy')).model_dump())
 return tasks


def settle(task,status,reason,support=(),counterevidence=(),unresolved=()):
 value=Hypothesis.model_validate(task)
 if status=='supported' and (not support or unresolved or not counterevidence):
  status='incomplete';reason='支持事实或正常解释核查尚未完成：'+reason
 if status=='explained' and not counterevidence:
  status='incomplete';reason='缺少正常解释的原文依据：'+reason
 if status=='needs_materials' and not unresolved:
  raise ValueError('specific_material_gap_required')
 return value.model_copy(update={'status':status,'stop_reason':reason,'support':list(dict.fromkeys(support)),
  'counterevidence':list(dict.fromkeys(counterevidence)),'unresolved':list(unresolved)}).model_dump()
