"""Evidence-specific presentation, without changing stored findings or rule outputs."""
import re
from .assessment_contract import digest,references

def review_key(tool,item):
 return digest([tool,references(item),{k:item.get(k) for k in ('relation','field','kind','roles','subject_names')}])

FIELD_NAMES={'principal':'委托单位','authorization_scope':'授权事项','subject_type':'人员或机构类型','lot_id':'标段','bidder_id':'所属投标人','source_id':'原文来源'}

def common_header(text):
 lines=[x.strip() for x in text.splitlines() if x.strip()]
 def known(line):
  if re.fullmatch(r'(项目名称|项目编号|标段编号|标段名称|投标人名称)\s*[:：][^:：\n]{1,150}',line):return True
  if re.fullmatch(r'【虚构模拟材料[|｜]仅供软件测试】(?:[^:：]{0,80}投标文件)?',line):return True
  return bool(re.fullmatch(r'(?:[^:：\n]{0,70}投标文件|施工组织关键方案说明)(?:[（(]合成演示[）)])?',line))
 return bool(lines) and all(known(line) for line in lines)

def candidate_summary(tool,item):
 if item.get('title') or item.get('interpretation') or item.get('reason'):
  return item.get('title') or item.get('interpretation') or item['reason']
 if tool=='screen_history' and item.get('indicators'):
  names={'R028':'存在相同报价','R024':'存在接近中标价的报价'}
  facts=[label for key,label in names.items() if key in item['indicators']]
  if facts:return '历史项目 '+str(item.get('project_id','未标明'))+'：'+'、'.join(facts)
 if item.get('field') and item.get('value') is not None:
  return str(item['field'])+'相同：'+str(item['value'])
 if item.get('kind') and item.get('value') is not None:
  return str(item['kind'])+'相同：'+str(item['value'])
 return '待核查记录（未提供具体说明）'

def details(snapshot,lookup=None,reviews=None):
 lookup=lookup or (lambda eid:None)
 rows=[];people=[];reviews=reviews or {}
 assessment=snapshot.get('assessment',{})
 for gi,g in enumerate(snapshot.get('results',[])):
  for ci,item in enumerate(g.get('findings_candidates',[])):
   sources=references(item)
   matched_sources=[v.get('source') for side in ('left_sources','right_sources') for v in item.get(side,[]) if v.get('source')] or [item[k] for k in ('left','right') if item.get(k)] or sources
   records=[lookup(eid) for eid in matched_sources]
   general=g['tool']=='compare_documents' and bool(records) and all(r and common_header(r.get('excerpt','')) for r in records)
   oid=digest([snapshot.get('case_id'),g['tool'],g.get('inputs'),item])
   obs=next((o for o in assessment.get('observations',[]) if o.get('id')==oid),{})
   explained=obs.get('investigation_status')=='explained'
   review=reviews.get(item.get('content_group_id') if g['tool']=='compare_documents' else review_key(g['tool'],item),{})
   if obs.get('issue_id'):review=reviews.get('issue:'+obs['issue_id'],review)
   decision=review.get('decision')
   category='excluded' if decision=='excluded' else 'clue' if decision in ('confirmed','needs_more') else 'explained' if explained else 'issue' if obs.get('status')=='supported_for_review' else 'general' if general else 'clue'
   rows.append({'id':oid,'tool':g['tool'],'group_index':gi,'candidate_index':ci,'category':category,'manual_review':review,'reason':('人工排除：'+review.get('note','')) if decision=='excluded' else '调查已有正常解释' if explained else '本段相同内容仅涉及材料标题、项目基本信息或投标人字段，不含实质方案内容' if general else '存在相同正文，尚需核查共同来源及自主编制情况' if g['tool']=='compare_documents' else '','evidence_ids':sources,'summary':(str(item.get('length',len(item.get('text',''))))+'字相同正文') if g['tool']=='compare_documents' else candidate_summary(g['tool'],item),'excerpt':item.get('text',''),'subjects':[p.get('bidder','') for p in g.get('contract',{}).get('parties',[])]})
  if g['tool'] not in ('screen_bid_handlers','screen_management_members'):continue
  for x in g.get('exclusions',[]):
   if x.get('relation')=='identifier_conflict':continue
   sources=x.get('sources',[]);source=lookup(sources[0]) if sources else None
   person=x.get('person') or {}
   if not person and source:
    m=re.search(r'(委托代理人|授权代理人|被授权人|办理人|项目经理|项目负责人)\s*[:：]\s*([\u4e00-\u9fff·]{2,8})',source.get('excerpt',''))
    if m:person={'name':m[2],'role':m[1],'bidder_id':source.get('bidder_id','')}
   if not person:continue
   missing=x.get('missing_fields') or []
   # Legacy automatic extraction contains only the role/name. Do not assume a
   # missing field in the original file; ask to locate/verify its source.
   if not missing and '授权关系不完整' in x.get('reason',''):missing=['principal','authorization_scope']
   if not missing:continue
   known={**(source or {}).get('known_fields',{}),**x.get('known_fields',{})}
   field_sources={**(source or {}).get('field_sources',{}),**x.get('field_sources',{})}
   missing=[k for k in missing if not known.get(k) or (k=='principal' and known[k]!=person.get('bidder_id'))]
   texts=[FIELD_NAMES.get(k,k) for k in missing]
   summary=f"{person.get('bidder_id','投标人未确认')} · {person.get('name','姓名未识别')}（{person.get('role','办理人')}）：请核对并关联"+'、'.join(texts)+'的原文' if missing else f"{person.get('bidder_id','')} · {person.get('name','')}：授权原文已定位，旧结果尚未关联，请重新检查"
   people.append({'id':digest([g['tool'],person,sources,missing]),'summary':summary,'person':person,'source_id':sources[0] if sources else '', 'file_id':(source or {}).get('file_id',''),'missing_fields':missing,'resolved_input':not bool(missing),'record_id':x.get('record_id'),'known_fields':known,'field_sources':field_sources,'action':'personnel' if missing else 'retry','file_ids':[],'files':[]})
 return rows,people

def source_lookup(case_id):
 from backend.db import db
 from backend.agent.graph import verify_id
 cache={};file_cache={};hashes={}
 def read(eid):
  if eid not in cache:
   with db() as c:
    r=c.execute('SELECT e.excerpt,e.file_id,m.bidder_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
   cache[eid]=dict(r) if r and verify_id(case_id,eid,hashes) else None
   if cache[eid]:
    fid=r['file_id']
    if fid not in file_cache:
     with db() as c:blocks=[dict(x) for x in c.execute('SELECT id,excerpt FROM evidence_records WHERE case_id=? AND file_id=?',(case_id,fid))]
     from .s8_identity import ROLE_PATTERN,ROLE_LABELS,HANDLER_ROLES
     names={m[2] for b in blocks for m in ROLE_PATTERN.finditer(b['excerpt']) if ROLE_LABELS[m[1]] in HANDLER_ROLES}
     found={};refs={}
     if len(names)==1:
      for field,labels in [('principal','委托单位|委托主体|委托人名称|授权委托人'),('authorization_scope','授权事项|授权范围')]:
       matches=[]
       for b in blocks:
        m=re.fullmatch(r'(?:'+labels+r')\s*[:：]\s*([^\n；;]{1,200})',b['excerpt'].strip())
        if m and verify_id(case_id,b['id'],hashes):matches.append((m[1].strip(),b['id']))
       if len({v for v,_ in matches})==1:found[field]=matches[0][0];refs[field]=matches[0][1]
     file_cache[fid]={'known_fields':found,'field_sources':refs}
    cache[eid].update(file_cache[fid])
  return cache[eid]
 return read

def present(snapshot):
 from .screen_presentation import summarize
 reviews={}
 from backend.db import db
 import json
 with db() as c:
  for row in c.execute('SELECT f.kind,v.detail_json,r.decision,r.note,r.created_at FROM case_finding_versions v JOIN case_findings f ON f.id=v.finding_id JOIN finding_reviews r ON r.version_id=v.id WHERE v.case_id=? AND v.material_revision=? ORDER BY r.rowid',(snapshot['case_id'],snapshot['material_revision'])):
   item=json.loads(row['detail_json'])
   key=item['content_group_id'] if row['kind']=='compare_documents' and item.get('content_group_id') else 'issue:'+item['id'] if row['kind'].startswith('business:') and item.get('id') else review_key(row['kind'],item)
   reviews[key]={'decision':row['decision'],'note':row['note'],'created_at':row['created_at']}
 return summarize(snapshot,source_lookup(snapshot['case_id']),reviews)
