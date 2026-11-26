"""Per-item, source-paged prompts; limits describe provider capacity, not run quotas."""
import json,os
from backend.db import db
from backend.agent.claim_validation import source_text

def active_tasks(state):
 ids=state.get('active_ids')
 return [h for h in state.get('hypotheses',[]) if not ids or h['id'] in ids]

def active_documents(state):
 docs=state.get('documents',[])
 if not state.get('active_ids'):return docs
 tasks=active_tasks(state);file_ids=set()
 for h in tasks:
  file_ids.update(h.get('inputs',{}).get('file_ids',[]))
  file_ids.update(v for k,v in h.get('inputs',{}).items() if k in ('a','b','file_id') and isinstance(v,str))
 ids=set(e for h in tasks for e in h.get('evidence_ids',[]))
 for event in state.get('tool_history',[]):ids.update(event.get('evidence_ids',[]))
 ids=list(ids)
 with db() as c:
  for start in range(0,len(ids),1000):
   page=ids[start:start+1000]
   file_ids.update(r[0] for r in c.execute('SELECT DISTINCT file_id FROM evidence_records WHERE id IN ('+','.join('?' for _ in page)+')',page))
 return [d for d in docs if d['id'] in file_ids or d['role'] in ('tender_template','supplement')]

def request_context(state,phase='evidence'):
 from backend.agent import store
 run=store.check_run(state['run_id']);tasks=active_tasks(state)
 requested=set(e for h in tasks for e in h.get('evidence_ids',[]))
 for event in state.get('tool_history',[]):
  if event.get('status')=='ok':requested.update(e for e in event.get('evidence_ids',[]) if isinstance(e,str) and e and not e.startswith('material-task:'))
 # Put explicitly opened sources first, then the current hypothesis, then
 # supplementary search material. All sources remain addressable by tools.
 opened=list(dict.fromkeys(
  ref for event in reversed(state.get('tool_history',[]))
  for ref in event.get('evidence_ids',[]) if ref in state.get('read_ranges',{})
 ))
 ids=list(dict.fromkeys([*opened,*(ref for task in tasks for ref in task.get('evidence_ids',[])),*sorted(requested)]))
 # Corrections may be in newly uploaded supplements, outside the original task refs.
 if any(h.get('task_kind') in ('request','material_gap','material_analysis','discovery') and not h.get('inputs',{}).get('coordination') for h in tasks):
  supplementary=[d['id'] for d in active_documents(state) if d['role']=='supplement']
  if supplementary:
   with db() as c:
    newer=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE case_id=? AND file_id IN ('+','.join('?' for _ in supplementary)+') ORDER BY rowid DESC',(run['case_id'],*supplementary))]
   ids=list(dict.fromkeys(ids+newer))
  templates=[d['id'] for d in active_documents(state) if d['role']=='tender_template']
  if templates and phase=='conclusion':
   with db() as c:
    tpl_ids=[r[0] for r in c.execute('SELECT id FROM evidence_records WHERE case_id=? AND file_id IN ('+','.join('?' for _ in templates)+') ORDER BY rowid ASC LIMIT 8',(run['case_id'],*templates))]
   ids=list(dict.fromkeys(ids+tpl_ids))
   requested.update(tpl_ids)
 screens=state.get('summary',[])
 if not screens and any(h.get('task_kind')=='material_gap' for h in tasks):
  files={fid for h in tasks for fid in h.get('inputs',{}).get('file_ids',[])}
  screens=[x for x in state.get('case_summary',[]) if files.intersection(v for v in x.get('inputs',{}).values() if isinstance(v,str))]
 snapshot=json.loads(run.get('screen_json') or '{}')
 from backend.tools.calculation_sources import source_id
 calculations={}
 for row in screens:
  for index,group in enumerate(snapshot.get('results',[])):
   if group['tool']==row['tool'] and group.get('inputs',{})==row.get('inputs',{}):calculations[source_id(snapshot['snapshot_key'],index)]=row;break
 ids.extend(calculations)
 if not ids:ids=list(state.get('support_ids',[]))
 last=dict(state.get('tool_summary',{}));omitted={}
 for key in ('candidates','exclusions','items','observations'):
  values=last.get(key)
  if isinstance(values,list) and len(values)>3:
   omitted[key]=len(values)-3;last[key]=values[:3]
 if omitted:
  last['omitted_items']=omitted;last['read_more']='使用对应工具按offset继续读取，未展示部分不能作为已读事实'
  history=state.get('tool_history',[])
  if history:last['next_offset']=history[-1].get('offset',0)+3
 ctx={'hypotheses':[{k:h.get(k) for k in ('id','statement','scope','normal_explanations','unresolved','task_kind','prior_result')} for h in tasks],
      'materials':active_documents(state),'material_index':{'total':len(state.get('documents',[])),'query_tool':'list_evidence','by_role':{role:sum(d['role']==role for d in state.get('documents',[])) for role in sorted({d['role'] for d in state.get('documents',[])})}},'screen':[{k:x.get(k) for k in ('tool','status','inputs','count','general_count','metrics')} for x in screens],
      'actions':state.get('tool_history',[])[-6:],'last_result':last,
      'source_excerpts':{},'source_roles':{},'phase':phase,'source_pages':{},'evidence_ids_total':len(state.get('evidence_ids',[]))}
 # Keep the reason for a prior finding without repeating its evidence catalog.
 for projected,task in zip(ctx['hypotheses'],tasks):
  if task.get('risk'):
   projected['risk']={k:task['risk'][k] for k in ('rule_id','decision','reason') if k in task['risk']}
 if phase=='conclusion':
  for field in ('actions','last_result','materials','material_index'):ctx.pop(field,None)
 from backend.agent.budget import estimate_input
 capacity=7500 if phase=='planning' else 9500
 used=estimate_input(json.dumps(ctx,ensure_ascii=False))
 addressable=set(state.get('evidence_ids',[]))|requested|set(calculations)
 task_required_ids={ref for task in tasks for ref in task.get('evidence_ids',[])}
 seen_excerpt_fps=set()
 for eid in ids:
  if used+300>=capacity:break
  if eid not in addressable or str(eid).startswith('material-task:'):continue
  try:text=source_text(run['case_id'],eid)
  except (ValueError,LookupError,OSError):continue
  # A tool page is persisted in the graph and its receipt. Re-send the
  # latest relevant page rather than concatenating every page ever opened.
  pages=state.get('read_ranges',{}).get(eid,[])
  offset,end=pages[-1] if pages else (0,min(1600,len(text)))
  offset=max(0,offset)
  end=min(len(text),end)
  if end<=offset:offset,end=0,min(1600,len(text))
  if not end:continue
  limit=400 if phase=='planning' else 1000
  page=text[offset:min(end,offset+limit)]
  # Avoid sending duplicate boilerplate/overlapping excerpts for non-primary refs.
  fp=''.join(page.split())
  if eid not in task_required_ids and eid not in opened and len(fp)>=20 and fp in seen_excerpt_fps:continue
  needed=estimate_input(json.dumps({eid:page},ensure_ascii=False))-512+256
  if used+needed>capacity:continue
  if fp:seen_excerpt_fps.add(fp)
  covered=offset+len(page)
  ctx['source_excerpts'][eid]=page;ctx['source_pages'][eid]={'offset':offset,'next_offset':covered if covered<len(text) else None,'total_characters':len(text)};used+=needed
  with db() as c:r=c.execute('SELECT m.role,m.bidder_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,run['case_id'])).fetchone()
  if r:ctx['source_roles'][eid]=dict(r)
  elif eid.startswith('material:'):
   from backend.material_analysis.store import read_source
   value=read_source(run['case_id'],eid)
   with db() as c:owner=c.execute('SELECT role,bidder_id FROM document_metadata WHERE file_id=?',(value['file_id'],)).fetchone()
   if owner:ctx['source_roles'][eid]={**dict(owner),'source_kind':value['kind']}
 # Every source remains addressable through list_evidence / inspect_evidence.
 ctx['source_index']={'total':len(ids),'included':len(ctx['source_excerpts']),'query_tool':'list_evidence','page_tool':'inspect_evidence'}
 ctx['allowed_evidence_ids']=list(ctx['source_excerpts'])
 ctx['source_index']['omitted']=len(ids)-len(ctx['source_excerpts'])
 return ctx
