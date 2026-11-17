"""Hypothesis closure requires source quotes and explicit normal-explanation checks."""
from pydantic import BaseModel,Field,ConfigDict
from typing import Literal
from backend.agent.hypotheses import settle
from backend.agent.claim_validation import source_text

class Quote(BaseModel):
 model_config=ConfigDict(extra='forbid')
 evidence_id:str
 quote:str=Field(min_length=1)
class Outcome(BaseModel):
 model_config=ConfigDict(extra='forbid')
 hypothesis_id:str
 status:Literal['supported','explained','needs_materials','incomplete']
 reason:str=Field(min_length=1)
 facts:list[Quote]=Field(default_factory=list)
 normal_checks:list[Quote]=Field(default_factory=list)
 remaining:list[str]=Field(default_factory=list)
 risk:dict=Field(default_factory=dict)

def close(case_id,tasks,outcomes,allowed,semantic_review=None):
 indexed={};completed=[]
 for raw in outcomes:
  out=Outcome.model_validate(raw)
  if out.hypothesis_id in indexed:raise ValueError('duplicate_hypothesis_outcome')
  indexed[out.hypothesis_id]=out
 if set(indexed)-{t['id'] for t in tasks}:raise ValueError('unknown_hypothesis')
 for task in tasks:
  out=indexed.get(task['id'])
  if out is None:
   completed.append(settle(task,'incomplete','该调查项尚未完成',unresolved=task['unresolved']));continue
  for q in out.facts+out.normal_checks:
   if q.evidence_id not in allowed or q.quote not in source_text(case_id,q.evidence_id):raise ValueError('unsupported_claim_content')
  state=out.status
  if state in ('supported','explained'):
   # Exact excerpts prove grounding, independent semantic check verifies the
   # asserted explanation and scope. Failed reviews remain incomplete.
   if semantic_review is None or not semantic_review(task,out):state='incomplete'
  completed.append(settle(task,state,out.reason,[q.evidence_id for q in out.facts],[q.evidence_id for q in out.normal_checks],out.remaining))
 return completed
