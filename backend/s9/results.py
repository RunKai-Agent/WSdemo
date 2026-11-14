"""Versioned result semantics shared by screening, Agent, review and reports."""
import hashlib,json
VERSION='s9-result-v4'
LABELS={'not_executed':'尚未执行','running':'正在处理','failed':'计算失败','needs_input':'材料不足','partial':'部分完成，覆盖不完整','completed_empty':'已完成，无候选','completed_candidates':'已完成，有候选','legacy':'历史结果，覆盖语义未知'}

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def summary(group):
 if group.get('contract',{}).get('version')==VERSION:return group['contract']
 return {'version':'legacy','state':'legacy','label':LABELS['legacy'],'candidate_count':None,'progress':None,'coverage':{'complete':None}}

def describe(group,files=(),revision=0,progress=None,lifecycle=None):
 status=group.get('status');complete=group.get('coverage',{}).get('complete',True)
 if lifecycle:state=lifecycle
 elif status=='error':state='failed'
 elif status=='needs_input':state='needs_input'
 elif status=='partial' or complete is not True:state='partial'
 else:state='completed_candidates' if group.get('findings_candidates') or group.get('verified_candidate_count') else 'completed_empty'
 count=group.get('verified_candidate_count',len(group.get('findings_candidates',[]))) if state in ('completed_empty','completed_candidates') else None
 by_id={f['id']:f for f in files};inputs=group.get('inputs',{});parties=[]
 for side in ('a','b','file_id'):
  fid=inputs.get(side)
  if not fid:continue
  f=by_id.get(fid,{})
  parties.append({'side':side,'file_id':fid,'file_name':f.get('name'),'bidder':f.get('bidder_id'),'lot_id':f.get('lot_id'),'lot_label':'全项目（不划分标段）' if f.get('lot_id')=='__whole_project__' else f.get('lot_id') or '未确认','sha256':f.get('sha'),'parser_version':f.get('parser_version'),'annotation_version':f.get('version')})
 coverage=group.get('coverage',{});metrics=group.get('metrics',{})
 scanned={side:metrics[side].get('effective_characters') for side in ('a','b') if isinstance(metrics.get(side),dict)}
 boundaries=coverage.get('source_boundaries',{})
 view={'version':VERSION,'state':state,'label':LABELS[state],'candidate_count':count,'material_revision':revision,
  'algorithm_version':group.get('version'),'candidate_count_basis':'representative_content_groups' if group.get('tool')=='compare_documents' else 'candidate_records','parties':parties,'progress':progress or {'processed_batches':1,'total_batches':1},
  'coverage':{'complete':state.startswith('completed_') and complete is not False,'scanned_characters':scanned or None,'exact_catalogs_verified':coverage.get('exact_catalogs_checked'),
   'scope':'规范化后连续至少30个Unicode字符；仅可信阅读顺序内，不跨列明边界' if group.get('tool')=='compare_documents' else '工具声明范围','uncovered_boundaries':None if group.get('_progress_stub') else boundaries,'excluded_sources':coverage.get('source_exclusions',{}),'template_exclusion_records':len(group.get('exclusions',[]))},
  'evidence_refs':None if group.get('_progress_stub') else list(group.get('evidence_ids',[]))}
 view['id']=digest([group.get('tool'),inputs,revision,group.get('version'),parties])
 group['contract']=view;return view

def finish(result,manifest,progress):
 from backend.s9.payloads import full_text
 objects=result.get('text_objects',{})
 files=manifest.get('files',[])
 for group in result['results']:
  describe(group,files,result['material_revision'])
  if group.get('tool')=='compare_documents':
   for candidate in group.get('findings_candidates',[]):
    candidate['content_group_id']=digest(['literal-content-v4',full_text(candidate,objects,normalized=True)])
    candidate['contract_version']=VERSION
 result['contract_version']=VERSION;result['execution']=progress;result['input_rules_key']=manifest.get('rules')
 from backend.s9.positions import Directory
 directory=Directory(result,with_nodes=False);content={}
 for group in result['results']:
  if group.get('tool')!='compare_documents' or not group['contract']['state'].startswith('completed_'):continue
  for candidate in group.get('findings_candidates',[]):
   key=candidate['content_group_id'];item=content.setdefault(key,{**candidate,'associations':[]})
   item['associations'].append({'result_id':group['contract']['id'],'parties':group['contract']['parties']})
 for item in content.values():
  spans=directory.content_sources(full_text(item,objects,normalized=True));item['sources']=sorted({s['source'] for s in spans});item['source_spans']=spans
 result['text_content_groups']=list(content.values())
 from backend.tools.business_assessment import assess
 from backend.agent.graph import verify_id
 hashes={}
 result['assessment']=assess(result,lambda eid:verify_id(result['case_id'],eid,hashes))
 from backend.tools.operator_details import present
 result['presentation']=present(result)
 # Delivery identity is content-addressed, keeping resumed/fresh result JSON equal.
 result.pop('snapshot_key',None);result['snapshot_key']=digest(result)
 return result

def render_summary(group):
 value=summary(group);count=value['candidate_count']
 return value['label']+('；候选数量未确定' if count is None else ('；候选代表线索 ' if value.get('candidate_count_basis')=='representative_content_groups' else '；候选 ')+str(count)+' 组')


def agent_projection(group):
    value=summary(group);coverage=value.get('coverage') or {}
    return {**value,'evidence_refs':value.get('evidence_refs',[])[:12] if value.get('evidence_refs') else [],
      'evidence_refs_total':len(value.get('evidence_refs') or []),'evidence_refs_truncated':len(value.get('evidence_refs') or [])>12,
      'coverage':{**{k:coverage.get(k) for k in ('complete','scope','scanned_characters','exact_catalogs_verified')},'boundary_counts':{k:len(v) for k,v in (coverage.get('uncovered_boundaries') or {}).items()},'full_details_in_snapshot':True}}
