"""Controlled responses for component assertions, not real-model acceptance."""
def component_model(run_id,instruction,context):
 tasks=context.get('hypotheses') or context.get('tasks') or []
 if context.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in tasks]}
 if context.get('phase')=='conclusion':
  refs=context['source_excerpts'];eid=next(iter(refs))
  return {'outcomes':[{'hypothesis_id':h['id'],'status':'explained','reason':'受控组件检查：保存逐项引用和状态','facts':[],'normal_checks':[{'evidence_id':eid,'quote':refs[eid][:30]}],'remaining':[]} for h in tasks]}
 if not context.get('actions'):return {'tool':'inspect_evidence','evidence_id':next(iter(context['source_excerpts']))}
 return {'tool':'finish'}
