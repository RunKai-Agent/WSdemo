"""A green result is a scoped, complete screening outcome, never an acquittal."""
import re

OPTIONAL_ABSENT={'screen_history':'历史投标记录','screen_participation':'平台业务记录','screen_deposit_sources':'保证金付款记录','screen_bid_handlers':'办理人授权资料','screen_management_members':'拟派管理人员资料'}

def conclusion(screen,job,base_status,risk_count,material_count,incomplete=0,stale=False,pending_count=None,*,quote_materials_present=None):
 presentation=screen.get('presentation') or {};pending=presentation.get('clue_count',0) if pending_count is None else pending_count
 value={'eligible':False,'state':'incomplete','title':'初筛尚未完成','pending_clue_count':pending,'unchecked':[]}
 if stale or job.get('stale') or screen.get('stale'):
  return {**value,'state':'stale','title':'材料或规则已变化，请重新初筛'}
 if base_status in ('queued','running') or job.get('status') in ('queued','running'):
  return {**value,'state':'running','title':'初筛仍在执行，尚不能作结论'}
 if base_status!='completed' or job.get('status')!='completed' or not screen.get('results'):return value
 if risk_count or presentation.get('issue_count',0):return {**value,'state':'risk','title':'初筛已发现风险线索'}
 if material_count:return {**value,'state':'needs_materials','title':'仍有必要材料需要补充或确认'}
 if pending:return {**value,'state':'pending_review','title':'仍有事项需要人工复核或深度调查'}
 if any(r.get('source_valid') is False for r in presentation.get('candidate_records',[])):return {**value,'title':'部分原文暂不可核验，初筛结论尚不完整'}
 if any(r.get('quality_unverified') for r in presentation.get('candidate_records',[])):return {**value,'title':'部分识别文字尚未核验，初筛结论尚不完整'}
 if incomplete:return {**value,'title':'部分来源暂不可核验，初筛结论尚不完整'}
 for task in presentation.get('tasks',[]):
  if not task.get('resolved_input') and (task.get('action')=='retry' or task.get('file_ids') or task.get('source_id')):
   return {**value,'state':'needs_materials','title':'仍有检查未完成或必要资料待确认'}
 for group in screen['results']:
  status=group.get('status');tool=group.get('tool');coverage=group.get('coverage',{})
  no_family_records=coverage.get('eligible')==0 if tool in ('screen_bid_handlers','screen_management_members') else not coverage.get('input_records')
  if status=='needs_input' and tool in OPTIONAL_ABSENT and not group.get('findings_candidates') and not group.get('exclusions') and no_family_records and not group.get('inputs'):
   value['unchecked'].append(OPTIONAL_ABSENT[tool]);continue
  if status=='needs_input' and tool=='analyze_quote_pattern' and '至少需要两份绑定投标人的报价材料' in group.get('warnings',[]):
   if quote_materials_present is False and no_family_records and not group.get('inputs') and not group.get('findings_candidates') and not group.get('exclusions') and coverage.get('complete') is not False and not coverage.get('source_validation_failed'):
    value['unchecked'].append('报价比较（未上传投标报价材料）');continue
   return {**value,'title':'报价比较尚未完成，需至少两家投标人的可比报价材料'}
  declared_fields=(tool=='inspect_mixed_documents' and status=='partial' and coverage.get('blocks',0)>0 and not coverage.get('candidate_limit') and not any(re.search('缺少|未绑定|上限|失败',w) for w in group.get('warnings',[])))
  if status!='ok' and not declared_fields:return value
  if coverage.get('complete') is False or coverage.get('source_validation_failed'):return value
 if any(re.search('OCR|未覆盖|未识别',w,re.I) for w in job.get('coverage',{}).get('warnings',[])):return {**value,'title':'部分材料存在尚未核验的识别内容'}
 if any(re.search('覆盖不完整|未完成|未识别|超出|失败',w) for w in screen.get('warnings',[])):return value
 return {**value,'eligible':True,'state':'clear','title':'初筛已完成，在本次检查范围内未发现风险线索。'}
