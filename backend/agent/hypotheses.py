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
 status:Literal['pending','supported','explained','needs_materials','incomplete','superseded']='pending'
 stop_reason:str=''
 material_revision:int
 rule_version:str


def build(snapshot):
 from backend.tools.assessment_contract import observations
 tasks=[]
 for obs in observations(snapshot):
   if obs['status']!='needs_investigation':continue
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
    statement=candidate.get('interpretation') or f'核实{tool}观察的业务含义',scope='uploaded_record_fact' if tool in ('screen_deposit_sources','screen_bid_handlers','screen_management_members') else 'business_anomaly',
    normal_explanations=normal,unresolved=['核对原文、比较范围和正常解释'],
    material_revision=snapshot['material_revision'],rule_version=snapshot.get('input_rules_key','legacy')).model_dump())
 return tasks


def settle(task,status,reason,support=(),counterevidence=(),unresolved=()):
 value=Hypothesis.model_validate(task)
 if status=='supported' and (not support or unresolved or not counterevidence):
  status='incomplete';reason='支持事实或正常解释核查尚未完成：'+reason
 if status=='explained' and not counterevidence:
  status='incomplete';reason='缺少正常解释的原文依据：'+reason
 if status=='needs_materials' and not unresolved:
  raise ValueError('specific_material_gap_required')
 return value.model_copy(update={'status':status,'stop_reason':reason,'support':list(support),
  'counterevidence':list(counterevidence),'unresolved':list(unresolved)}).model_dump()
