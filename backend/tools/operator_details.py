"""Evidence-specific presentation, without changing stored findings or rule outputs."""
import re
from .assessment_contract import digest,references

def review_key(tool,item):
 return digest([tool,references(item),{k:item.get(k) for k in ('relation','field','kind','roles','subject_names')}])

FIELD_NAMES={'principal':'委托单位','authorization_scope':'授权事项','subject_type':'人员或机构类型','lot_id':'标段','bidder_id':'所属投标人','source_id':'原文来源'}

def common_header(text,template_context=None):
 """Recognize cover-only fragments, never arbitrary text containing a title.

 Extended cover fields must agree with the supplied tender cover. Plain legacy
 labels retain their old behavior when no template context was available.
 """
 import unicodedata
 def clean(value):return re.sub(r'\s+','',unicodedata.normalize('NFKC',value)).lower()
 context=clean(template_context) if template_context is not None else None
 labels=r'项目名称|项目编号|标段编号|标段名称|标段|投标截止日期|投标截止|投标人名称'
 def known(line):
  value=clean(line)
  if value in ('模拟工程资料仅供测试','模拟工程资料,仅供测试','仅供软件测试','仅供测试'):return True
  if re.fullmatch(r'【虚构模拟材料[|｜]仅供软件测试】(?:[^:：]{0,80}投标文件)?',line):return True
  # Label/value sequences may share a PDF rectangle and have no colon.
  fields=list(re.finditer(r'(?:'+labels+r')[:：]?',value))
  if fields and fields[0].start()==0:
   for i,match in enumerate(fields):
    field=match.group().rstrip(':：');item=value[match.end():fields[i+1].start() if i+1<len(fields) else len(value)]
    if not item or len(item)>150:return False
    if field=='投标人名称':return False  # same owner fields need identity checks
    if context is None:
     if not re.fullmatch(r'(项目名称|项目编号|标段编号|标段名称)\s*[:：][^:：\n]{1,150}',line):return False
    elif item not in context:return False
   return True
  title=re.fullmatch(r'(.*?)(?:投标文件|招标文件)(商务技术卷|商务技术部分|商务卷|技术卷|商务部分|技术部分|正本|副本)?',value)
  if title:
   prefix=title[1]
   return len(prefix)<=70 and (not prefix or context is None or prefix in context)
  if re.fullmatch(r'施工组织关键方案说明(?:[（(]合成演示[）)])?',line):return True
  # Standalone project names are ordinary only with a tender-cover reference.
  return bool(context and len(value)>=6 and value.endswith(('工程','项目')) and value in context)
 lines=[line.strip() for line in text.splitlines() if line.strip()]
 return bool(lines) and all(known(line) for line in lines)

def cover_context(snapshot,lookup):
 """Resolve only first-page tender fragments; do not scan historical references."""
 from backend.s9.payloads import resolve
 refs={};objects=snapshot.get('text_objects',{});declared=False
 for group in snapshot.get('results',[]):
  blocks=group.get('metrics',{}).get('source_blocks',{}).get('templates')
  if blocks is None:continue
  declared=True
  for value in blocks:
   try:block=resolve(value,objects)
   except (KeyError,TypeError):continue
   location={**block.get('location',{}),**block.get('layout',{})}
   if location.get('page') not in (None,1) or location.get('line',0) not in (None,0) and location.get('line',0)>30:continue
   if block.get('source'):refs[block['source']]=True
 return '\n'.join(row['excerpt'] for ref in refs if (row:=lookup(ref))) if declared else None

def specific_text_anomaly(group,item,records,template_docs):
 # Repetition alone is an observation. Keep concrete, source-bound anomalies
 # in the same queue that drives the headline and Agent tasks.
 if any(not record for record in records):return None
 texts=[r.get('excerpt','') for r in records]
 if not any(re.search(r'\d\s*[×*].*[=＝]|本次.*(?:编制|落款|项目经理|技术负责人|保证金)|证件编号|身份编号|付款账户|^(?:项目名称|项目编号|标段编号|规范编号)\s*[:：]',t) for t in texts):return None
 from backend.material_analysis.adjudication import CALCULATION,judge
 docs=[]
 for record in records:
  if not record.get('bidder_id') or not record.get('file_id'):continue
  docs.append({'ref':record.get('source',''),'file_id':record['file_id'],'role':'bid','bidder':record['bidder_id'],'lot':next((p.get('lot_id','') for p in group.get('contract',{}).get('parties',[]) if p.get('file_id')==record['file_id']),''),'text':record['excerpt'],'quality':record.get('quality_flags',[])})
 if not docs or any(not d['lot'] for d in docs):return None
 decision=judge([*docs,*template_docs()],scope='single')
 if decision['decision']!='risk':return None
 if calculation:=decision.get('calculation'):
  excerpts={r['source']:r['excerpt'] for r in records}
  for side in ('left','right'):
   spans=item.get(side+'_sources') or []
   if not spans and item.get(side+'_span') and item.get(side):
    start,end=item[side+'_span']
    spans=[{'source':item[side],'start':start,'end':end}]
   matched=''.join(excerpts.get(span['source'],'')[span['start']:span['end']] for span in spans) if spans else item.get('text','')
   if tuple(calculation) not in {m.groups() for m in CALCULATION.finditer(matched)}:return None
 return decision['fact_key']

def details(snapshot,lookup=None,reviews=None):
 lookup=lookup or (lambda eid:None)
 rows=[];people=[];reviews=reviews or {}
 assessment=snapshot.get('assessment',{});context=cover_context(snapshot,lookup);templates=None
 obs_by_id={o['id']:o for o in assessment.get('observations',[]) if o.get('id')}
 def template_docs():
  nonlocal templates
  if templates is None:
   from backend.s9.payloads import resolve
   templates=[];seen=set()
   for group in snapshot.get('results',[]):
    for value in group.get('metrics',{}).get('source_blocks',{}).get('templates',[]):
     try:block=resolve(value,snapshot.get('text_objects',{}))
     except (KeyError,TypeError):continue
     ref=block.get('source')
     if not ref or ref in seen:continue
     seen.add(ref);row=lookup(ref)
     if row:templates.append({'ref':ref,'role':'tender_template','text':row['excerpt']})
  return templates
 for gi,g in enumerate(snapshot.get('results',[])):
  for ci,item in enumerate(g.get('findings_candidates',[])):
   sources=references(item)
   matched_sources=[v.get('source') for side in ('left_sources','right_sources') for v in item.get(side,[]) if v.get('source')] or [item[k] for k in ('left','right') if item.get(k)] or sources
   records=[({**row,'source':eid} if (row:=lookup(eid)) else None) for eid in matched_sources]
   general=g['tool']=='compare_documents' and bool(records) and all(r and common_header(r.get('excerpt',''),context) for r in records)
   oid=digest([snapshot.get('case_id'),g['tool'],g.get('inputs'),item])
   obs=obs_by_id.get(oid,{})
   explained=obs.get('investigation_status')=='explained'
   review=reviews.get(item.get('content_group_id') if g['tool']=='compare_documents' else review_key(g['tool'],item),{})
   if obs.get('issue_id'):review=reviews.get('issue:'+obs['issue_id'],review)
   decision=review.get('decision')
   fact_key=specific_text_anomaly(g,item,records,template_docs) if g['tool']=='compare_documents' else None
   specific=g['tool']!='compare_documents' or bool(fact_key)
   category='excluded' if decision=='excluded' else 'clue' if decision in ('confirmed','needs_more') else 'explained' if explained else 'issue' if obs.get('status')=='supported_for_review' else 'general' if general else 'clue' if item.get('manual_author_review') else 'observation' if item.get('support_only') else 'clue' if specific else 'observation'
   rows.append({'id':oid,'tool':g['tool'],'group_index':gi,'candidate_index':ci,'category':category,'fact_key':fact_key,'manual_review':review,'source_valid':bool(records) and all(records) if g['tool']=='compare_documents' else None,'quality_unverified':any(r and any('ocr' in q.lower() or 'unverified' in q.lower() for q in r.get('quality_flags',[])) for r in records) if g['tool']=='compare_documents' else False,'reason':('人工排除：'+review.get('note','')) if decision=='excluded' else '调查已有正常解释' if explained else '本段相同内容仅涉及材料标题、项目基本信息或投标人字段，不含实质方案内容' if general else '文件声明作者一致，待人工核对原件属性与模板来源' if item.get('manual_author_review') else '仅记录相同正文，现有依据未形成具体风险线索；原文仍可供深度调查检索' if category=='observation' else '存在具体异常对应，需调查正常解释及相关出处' if g['tool']=='compare_documents' else '','evidence_ids':sources,'summary':(str(item.get('length',len(item.get('text',''))))+'字相同正文') if g['tool']=='compare_documents' else item.get('title') or item.get('interpretation') or item.get('reason') or '记录存在关联','excerpt':item.get('text',''),'subjects':[p.get('bidder','') for p in g.get('contract',{}).get('parties',[])]})
  if g['tool'] not in ('screen_bid_handlers','screen_management_members'):continue
  for x in g.get('exclusions',[]):
   if x.get('relation')=='identifier_conflict':continue
   sources=x.get('sources',[])
   try:source=lookup(sources[0],need_known=True) if sources else None
   except TypeError:source=lookup(sources[0]) if sources else None
   person=x.get('person') or {}
   if not person and source:
    from .s8_identity import clean_person_name
    m=re.search(r'(委托代理人|授权代理人|被授权人|办理人|项目经理|项目负责人)\s*[:：]\s*([\u4e00-\u9fff·•]{2,15})',source.get('excerpt',''))
    if m and (cleaned:=clean_person_name(m[2])):person={'name':cleaned,'role':m[1],'bidder_id':source.get('bidder_id','')}
   elif person.get('name'):
    from .s8_identity import clean_person_name
    cleaned=clean_person_name(person['name'])
    if cleaned:person={**person,'name':cleaned}
    else:person={}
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
   summary=f"{person.get('bidder_id','投标人未确认')} · {person.get('name','姓名未识别')}（{person.get('role','办理人')}）：请核对并关联"+'、'.join(texts)+'的原文' if missing else f"{person.get('bidder_id','')} · {person.get('name','')}：授权原文已定位，旧结果尚未关联，请重新初筛"
   people.append({'id':digest([g['tool'],person,sources,missing]),'summary':summary,'person':person,'source_id':sources[0] if sources else '', 'file_id':(source or {}).get('file_id',''),'missing_fields':missing,'resolved_input':not bool(missing),'record_id':x.get('record_id'),'known_fields':known,'field_sources':field_sources,'action':'personnel' if missing else 'retry','file_ids':[],'files':[]})
 return rows,people

def source_lookup(case_id,preload_ids=None):
 import json,hashlib
 import backend.agent.graph as _graph
 from backend.agent.graph import verify_id
 from .source_verification import connection
 cache={};file_cache={};hashes={}
 if preload_ids:
  ids_list=list(dict.fromkeys(e for e in preload_ids if isinstance(e,str) and e and not e.startswith(('metadata:','material:','calculation:','screen:','annotation:'))))
  rows_by_id={};fids=set();file_shas={}
  with connection() as c:
   for start in range(0,len(ids_list),500):
    batch=ids_list[start:start+500]
    ph=','.join('?' for _ in batch)
    for r in c.execute(f'SELECT e.id,e.excerpt,e.file_id,e.source_location,e.content_hash,f.sha,m.bidder_id FROM evidence_records e JOIN files f ON f.id=e.file_id JOIN document_metadata m ON m.file_id=e.file_id WHERE e.case_id=? AND e.id IN ({ph})',(case_id,*batch)):
     rows_by_id[r['id']]=dict(r);fids.add(r['file_id']);file_shas[r['file_id']]=r['sha']
   parses={}
   if fids:
    fid_list=list(fids);ph=','.join('?' for _ in fid_list)
    for p in c.execute(f'SELECT file_id,blocks_json,cells_json FROM document_parses WHERE file_id IN ({ph})',fid_list):
     parses[p['file_id']]=(
      {(b.get('text'),b.get('page'),b.get('line')) for b in json.loads(p['blocks_json'] or '[]')},
      {(str(cell.get('raw','')),cell.get('sheet'),cell.get('address')) for cell in json.loads(p['cells_json'] or '[]')},
     )
  file_ok={}
  data_root=_graph.DATA_DIR.resolve()
  for fid,sha in file_shas.items():
   if not re.fullmatch(r'[a-f0-9]{12}',fid):file_ok[fid]=False;continue
   src=_graph.DATA_DIR/fid
   if not src.is_file() or src.is_symlink() or not src.resolve().is_relative_to(data_root):file_ok[fid]=False;continue
   try:
    h=_graph.cached_file_hash(src);hashes[fid]=h;file_ok[fid]=(h==sha)
   except OSError:
    file_ok[fid]=False
  for eid,r in rows_by_id.items():
   fid=r['file_id']
   if not file_ok.get(fid):cache[eid]=None;continue
   loc=json.loads(r['source_location'])
   payload=json.dumps([fid,loc,r['excerpt']],ensure_ascii=False,sort_keys=True,separators=(',',':'))
   digest=hashlib.sha256(payload.encode()).hexdigest()
   blocks,cells=parses.get(fid,(set(),set()))
   if digest==r['content_hash'] and digest[:24]==eid and ((r['excerpt'],loc.get('page'),loc.get('line')) in blocks or (r['excerpt'],loc.get('sheet'),loc.get('address')) in cells):
    cache[eid]={'excerpt':r['excerpt'],'file_id':fid,'source_location':r['source_location'],'bidder_id':r['bidder_id'],'quality_flags':loc.get('quality_flags',[])}
   else:
    cache[eid]=None
  for eid in ids_list:
   cache.setdefault(eid,None)
 def _known_for_file(fid):
  if fid not in file_cache:
   with connection() as c:blocks=[dict(x) for x in c.execute('SELECT id,excerpt FROM evidence_records WHERE case_id=? AND file_id=?',(case_id,fid))]
   from .s8_identity import ROLE_PATTERN,ROLE_LABELS,HANDLER_ROLES,clean_person_name
   names={cleaned for b in blocks for m in ROLE_PATTERN.finditer(b['excerpt']) if ROLE_LABELS[m[1]] in HANDLER_ROLES and (cleaned:=clean_person_name(m[2]))}
   found={};refs={}
   if len(names)==1:
    for field,labels in [('principal','委托单位|委托主体|委托人名称|授权委托人'),('authorization_scope','授权事项|授权范围')]:
     matches=[]
     for b in blocks:
      m=re.fullmatch(r'(?:'+labels+r')\s*[:：]\s*([^\n；;]{1,200})',b['excerpt'].strip())
      if m and verify_id(case_id,b['id'],hashes):matches.append((m[1].strip(),b['id']))
     if len({v for v,_ in matches})==1:found[field]=matches[0][0];refs[field]=matches[0][1]
   file_cache[fid]={'known_fields':found,'field_sources':refs}
  return file_cache[fid]
 def read(eid,*,need_known=False):
  if eid not in cache:
   with connection() as c:
    r=c.execute('SELECT e.excerpt,e.file_id,e.source_location,m.bidder_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
   cache[eid]=dict(r) if r and verify_id(case_id,eid,hashes) else None
   if cache[eid]:
    cache[eid]['quality_flags']=json.loads(r['source_location']).get('quality_flags',[])
  entry=cache[eid]
  if entry and need_known and 'known_fields' not in entry:
   entry.update(_known_for_file(entry['file_id']))
  return entry
 return read

def present(snapshot):
 from .screen_presentation import summarize
 from .source_verification import session
 reviews={}
 from backend.db import db
 import json
 with db() as c:
  for row in c.execute('SELECT f.kind,v.detail_json,r.decision,r.note,r.created_at FROM case_finding_versions v JOIN case_findings f ON f.id=v.finding_id JOIN finding_reviews r ON r.version_id=v.id WHERE v.case_id=? AND v.material_revision=? ORDER BY r.rowid',(snapshot['case_id'],snapshot['material_revision'])):
   item=json.loads(row['detail_json'])
   key=item['content_group_id'] if row['kind']=='compare_documents' and item.get('content_group_id') else 'issue:'+item['id'] if row['kind'].startswith('business:') and item.get('id') else review_key(row['kind'],item)
   reviews[key]={'decision':row['decision'],'note':row['note'],'created_at':row['created_at']}
 preload=set()
 for g in snapshot.get('results',[]):
  for item in g.get('findings_candidates',[]):
   preload.update(references(item))
   for side in ('left_sources','right_sources'):
    for v in item.get(side,[]):
     if v.get('source'):preload.add(v['source'])
  for x in g.get('exclusions',[]):
   preload.update(x.get('sources') or [])
 with session():return summarize(snapshot,source_lookup(snapshot['case_id'],preload_ids=preload),reviews)
