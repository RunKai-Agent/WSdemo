"""Operator summaries: execution completion is independent of findings and coverage."""
from decimal import Decimal
from backend.tools.assessment_contract import digest
VERSION='screen-summary-v3-matched-facts'
TOOL_NAMES={'compare_documents':'文本比对','analyze_quote_pattern':'报价比较','screen_bid_handlers':'办理人检查','screen_management_members':'管理人员检查','inspect_mixed_documents':'主体字段检查','screen_history':'历史记录检查'}

def summarize(snapshot,lookup=None,reviews=None):
 from .operator_details import details
 text_records,person_tasks=details(snapshot,lookup,reviews)
 assessment=snapshot.get('assessment') or {};groups=snapshot.get('results',[])
 files={};tasks={};clues={};missing_people=set()
 for group in groups:
  for p in group.get('contract',{}).get('parties',[]):
   if p.get('file_id'):files[p['file_id']]=p
 def add_task(kind,title,ids=(),action='materials'):
  entry=tasks.setdefault(kind,{'id':kind,'summary':title,'file_ids':[],'action':action})
  entry['file_ids']=sorted(set(entry['file_ids'])|{v for v in ids if v})
 def ids_for(group):return [v for k,v in group.get('inputs',{}).items() if k in ('a','b','file_id') and isinstance(v,str)]
 for group in groups:
  tool=group['tool'];status=group.get('status');metrics=group.get('metrics',{})
  warnings='；'.join(group.get('warnings',[]));ids=ids_for(group)
  if status=='error':
   if any(s in warnings for s in ('原件','哈希','来源校验')):add_task('invalid_original','材料原件校验失败，请核对或补传原件',ids)
   else:add_task('failed:'+tool,TOOL_NAMES.get(tool,'材料检查')+'执行失败',ids,'retry')
  if '标段' in warnings and any(s in warnings for s in ('未确认','缺少','不一致','不明确')):
   missing=[p['file_id'] for p in group.get('contract',{}).get('parties',[]) if p.get('file_id') and not p.get('lot_id')]
   add_task('lot_scope','材料标段未确认或存在冲突',missing or ids)
  if tool=='compare_documents' and status=='needs_input' and '至少需要两份' in warnings:add_task('bid_files','缺少两家可比较的投标文件',ids)
  if tool=='compare_documents' and status=='needs_input':
   if '请指定已确认的招标模板' in warnings:add_task('template','招标模板未指定，无法排除共同指定内容')
   elif group.get('coverage',{}).get('missing_text_sides'):
    labels={'a':'材料一','b':'材料二','templates':'招标模板'};sides=group['coverage']['missing_text_sides']
    add_task('readable_text:'+','.join(sides),'、'.join(labels.get(s,s) for s in sides)+'没有可用的已解析正文，文本比对未执行',ids,'retry')
   elif '缺少可用文本' in warnings or '需要两份已解析材料' in warnings:add_task('readable_text','投标文件或招标模板缺少可用正文')
  if tool=='analyze_quote_pattern':
   exclusions=group.get('exclusions',[]);found_basis=False
   mapping={'price_basis_missing':('quote_basis','报价表未确认单价或合价','annotate'),
    'price_basis_header_conflict':('quote_header','报价口径与金额列不一致','annotate'),
    'currency_missing':('currency','报价表缺少币种','materials'),
    'tax_basis_missing':('tax','报价表缺少含税或不含税口径','materials'),
    'quantity_missing':('quantity','合价报价缺少数量','materials'),
    'unverified_number':('numbers','报价中的识别数字或公式结果尚未核对','materials'),
    'amount_invalid':('amount','报价表存在无效金额','materials'),
    'unmatched':('alignment','报价清单存在未匹配项目','materials'),
    'duplicate_key':('duplicate','报价清单编码重复，无法唯一对齐','materials'),
    'key_missing':('quote_keys','报价表缺少清单编码、规格或单位','materials')}
   for row in exclusions:
    for reason in row.get('reason_details',[]):
     if reason.get('code') not in mapping:continue
     kind,title,action=mapping[reason['code']];affected=[]
     for side in reason.get('sides',[]):
      f=row.get('files',{}).get(side,{})
      fid=f.get('file_id') or f.get('id') or group.get('inputs',{}).get(side)
      if fid:affected.append(fid);files.setdefault(fid,f)
     add_task(kind,title,affected or ids,action)
     found_basis|=kind=='quote_basis'
   if not found_basis and '报价口径未明确' in warnings:add_task('quote_basis','报价表未确认单价或合价',ids,'annotate')
   if status=='needs_input' and '至少需要两份' in warnings:add_task('quote_files','缺少两家可比较的报价表',ids)
   
  if tool=='extract_and_link_entities' and status=='needs_input' and '结构化文本' in warnings:add_task('entity_text','投标文件正文未能读取，主体关联未执行',ids,'retry')
  if tool in ('screen_bid_handlers','screen_management_members') and status=='needs_input':
   role='办理人' if tool=='screen_bid_handlers' else '拟派管理人员'
   missing_people.add(role)
 if missing_people and not person_tasks:add_task('personnel_records','缺少可核对的'+'、'.join(sorted(missing_people))+'资料',(),'personnel')
 if any(any(word in w for word in ('解析失败','尚未解析','缺少解析')) for w in snapshot.get('warnings',[])):
  add_task('parse','部分材料未完成解析')
 context=assessment.get('procurement_context',{})
 if 'conflict' in (context.get('regime'),context.get('method')):add_task('scope_conflict','招标材料的项目类型或招标方式存在冲突')
 for task in tasks.values():
  if task['id']=='quote_basis' and task['file_ids']:
   task['summary']=f"{len(task['file_ids'])}份报价表未确认单价或合价，报价比较受影响"
  if task['id']=='quote_header' and task['file_ids']:task['summary']=f"{len(task['file_ids'])}份报价表的单价/合价口径与表头不一致"
  task['files']=[{'id':fid,'name':files.get(fid,{}).get('file_name') or files.get(fid,{}).get('name') or '报价材料'} for fid in task['file_ids']]
 for t in person_tasks:
  if not t.get('resolved_input'):tasks[t['id']]=t
 resolved=[t for t in person_tasks if t.get('resolved_input')]
 if resolved:
  tasks['personnel_refresh']={'id':'personnel_refresh','summary':'、'.join(t['person']['name'] for t in resolved)+'的授权原文已定位，请重新初筛关联','action':'retry','resolved_input':True,'file_ids':[],'files':[]}
 active_issues=[i for i in assessment.get('issues',[]) if i.get('investigation_status')!='explained' and (reviews or {}).get('issue:'+i.get('id',''),{}).get('decision')!='excluded']
 issue_views=[];promoted={o for i in active_issues for o in i.get('observation_ids',[])}
 for issue in active_issues:
  subjects='、'.join(issue.get('subjects',[]));rule=issue.get('rule_id')
  facts={'R01':'本次授权或办理主体身份一致','R02':'本次拟派管理人员身份一致','R06':'保证金回单记载相同付款账户'}
  reason=issue.get('reason','')
  detail=reason.split('。')[0].split('；')[0] if rule in ('R03','R04','R05','R07') else ''
  fact=facts.get(rule) or detail or issue['title']
  fact=fact if len(fact)<=100 else fact[:100]+'…'
  linked=next((r for r in text_records if r['id'] in issue.get('observation_ids',[])),None)
  summary=(subjects+'：' if subjects and subjects not in fact else '')+fact
  issue_views.append({'id':issue['id'],'summary':summary,'lot_id':issue.get('lot_id',''),'evidence_ids':issue.get('evidence_ids',[]),'reason':issue.get('reason',''),**({'group_index':linked['group_index']} if linked else {})})
 for obs in assessment.get('observations',[]):
  if obs.get('id') in promoted or obs.get('status')!='needs_investigation' or obs.get('investigation_status') in ('explained','supported'):continue
  record=next((r for r in text_records if r['id']==obs.get('id')),None)
  if record and record['category']!='clue':continue
  candidate=obs.get('candidate',{});tool=obs.get('tool');subjects=obs.get('subjects',candidate.get('subjects',[]));title='';quote_detail={}
  if tool in ('screen_management_members','screen_bid_handlers') and candidate.get('relation')=='name_match_needs_review':
   names=sorted(set(filter(None,candidate.get('subject_names',[]))))
   if names:title='、'.join(subjects)+'：人员姓名均为'+ '、'.join(names)+'，身份尚未核对'
  elif tool in ('screen_management_members','screen_bid_handlers') and candidate.get('relation')=='platform_subject_match':
   title='、'.join(subjects)+'：导入的人员或机构记录使用相同主体标识'
  elif tool=='screen_bid_handlers' and candidate.get('relation')=='shared_account_needs_review':
   title='、'.join(subjects)+'：投标办理记录使用相同账号'
  elif tool=='inspect_mixed_documents' and candidate.get('field'):
   title=f"{candidate.get('owner_bidder_id','投标材料')}的{candidate['field']}出现{candidate.get('mentioned_bidder_id','另一投标人')}信息"
  elif tool=='analyze_quote_pattern' and candidate.get('patterns'):
   title='、'.join(subjects)+'：报价呈'+ '、'.join(candidate['patterns'])
   if record:
    metrics=snapshot['results'][record['group_index']].get('metrics',{})
    for pattern,flag in (('固定比例','ratio_match'),('固定差额','difference_match'),('重复报价','repeat_match'),('线性关系','linear_match')):
     if pattern not in candidate['patterns']:continue
     items=candidate.get('items',[])
     matches=[r for r in items if r.get(flag)]
     if not matches:continue
     detail=''
     if pattern=='固定比例' and metrics.get('ratio_median') is not None:
      detail=f'，报价比值约 {Decimal(metrics["ratio_median"]):.6g} 倍'
     if pattern=='固定差额' and metrics.get('difference_median') is not None:
      currencies={row.get('currency') for row in matches}
      if len(currencies)==1:
       currency=next(iter(currencies)) or ''
       unit='元' if currency=='CNY' else currency
       detail=f'，价差约 {abs(Decimal(metrics["difference_median"])):.2f} {unit}'.rstrip()
     quote_detail={'reason':f'{len(items)} 项可比报价中，{len(matches)} 项呈{pattern}{detail}。',
      'next_check':'核对这一规律能否由招标统一计价、公开价格或舍入规则解释。',
      'preview_evidence_ids':list(dict.fromkeys(r[k] for r in matches[:3] for k in ('a_source','b_source') if r.get(k)))}
     break

  elif candidate.get('pattern')=='repeated_award_rotation':title='、'.join(subjects)+'：在可比历史项目中重复轮流中标'
  if not title and tool!='compare_documents' and record:title=record['summary']
  if title:
   key=digest([tool,title,obs.get('lot_id')]);v=clues.setdefault(key,{'id':key,'summary':title,'evidence_ids':[]})
   v['evidence_ids']=sorted(set(v['evidence_ids']+obs.get('evidence_ids',[])))
   if record:v.update(group_index=record['group_index'],candidate_index=record['candidate_index'])
   v.update(quote_detail)
 for r in text_records:
  if r['category']=='clue' and r['tool']=='compare_documents':clues[r['id']]={'id':r['id'],'fact_key':r['fact_key'] if not r['manual_review'] else None,'summary':'、'.join(filter(None,r['subjects']))+'：'+r['summary'],'evidence_ids':r['evidence_ids'],'group_index':r['group_index'],'candidate_index':r['candidate_index']}
 return {'candidate_records':text_records,'text_records':[r for r in text_records if r['tool']=='compare_documents'],'general_count':sum(r['category']=='general' for r in text_records),'person_tasks':person_tasks,'version':VERSION,'execution_state':'completed','execution_label':'规则初筛已完成',
  'issues':issue_views,'clues':list(clues.values()),'tasks':list(tasks.values()),
  'issue_count':len(issue_views),'clue_count':len(clues),'gap_count':sum(not t.get('resolved_input') for t in tasks.values()),'refresh_count':sum(bool(t.get('resolved_input')) for t in tasks.values()),
  'no_findings':not issue_views and not clues,'raw_observation_count':len(assessment.get('observations',[]))}
