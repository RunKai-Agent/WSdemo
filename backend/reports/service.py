"""Immutable, case-scoped report snapshots; no model-generated facts."""
import hashlib,json,uuid,threading
from datetime import datetime,timezone
from pathlib import Path
from backend.db import db
from backend.s9.results import VERSION
from backend.agent.graph import verify_id
from backend.tools.redaction import redact_identifiers

FONT=Path(__file__).resolve().parents[2]/'third_party/fonts/NotoSansSC-Regular.ttf'
REPORT_LOCK=threading.Lock()

def report_stamp(case_id):
 from backend.material_analysis.store import publication_stamp
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  screen=c.execute('SELECT id FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  review=c.execute('SELECT COALESCE(MAX(r.rowid),0) FROM finding_reviews r JOIN case_finding_versions v ON v.id=r.version_id WHERE v.case_id=?',(case_id,)).fetchone()[0]
  extra,extra_review=publication_stamp(c,case_id)
  investigation=c.execute('SELECT id,status,final_json,(SELECT COALESCE(MAX(seq),0) FROM agent_events WHERE run_id=agent_runs.id) event_seq FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
 return (rev[0] if rev else None,max(review,extra_review),extra,screen[0] if screen else None,tuple(investigation) if investigation else None)

def snapshot(case_id,synthetic):
 initial_stamp=report_stamp(case_id)
 with db() as c:
  c.execute('BEGIN')
  case=c.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone();revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if not case or not revision:raise LookupError('项目不存在')
  rev=revision['revision'];screen=c.execute('SELECT id,result_json FROM screen_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,rev)).fetchone()
  if not screen:raise ValueError('请先对当前材料版本完成确定性初筛')
  publication=c.execute('SELECT j.rules_key FROM s9_publications p JOIN s9_jobs j ON j.id=p.job_id WHERE p.screen_id=?',(screen['id'],)).fetchone()
  from backend.s9.jobs import rules_key
  if publication and publication['rules_key']!=rules_key():raise ValueError('规则已变化，请重新初筛')
  if c.execute("SELECT 1 FROM s9_jobs WHERE case_id=? AND status IN ('queued','running','paused')",(case_id,)).fetchone():raise ValueError('初筛尚未完成，请完成或取消当前任务后生成报告')
  result=__import__('backend.s9.payloads',fromlist=['loads_snapshot']).loads_snapshot(screen['result_json'])
  if result.get('input_rules_key') and result['input_rules_key']!=rules_key():raise ValueError('规则已变化，请重新初筛')
  from backend.agent.assessment_updates import latest as latest_assessment
  investigated=latest_assessment(case_id,rev,result.get('snapshot_key'))
  if investigated:result['assessment']=investigated
  from backend.tools.operator_details import present
  if result.get('assessment'):result['presentation']=present(result)
  files=[dict(x) for x in c.execute('SELECT f.id,f.name,f.sha,f.kind,m.role,m.bidder_id FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? ORDER BY f.id',(case_id,))]
  rows=c.execute('''SELECT f.kind,f.id finding_id,v.* FROM case_findings f JOIN case_finding_versions v ON v.id=(SELECT vv.id FROM case_finding_versions vv WHERE vv.finding_id=f.id ORDER BY material_revision DESC LIMIT 1) WHERE f.case_id=? AND v.material_revision=? ORDER BY f.kind,f.id''',(case_id,rev)).fetchall()
  findings=[];historical=[];ids=set()
  for row in rows:
   v=dict(row);v['evidence_ids']=json.loads(v.pop('evidence_json'));v['detail']=json.loads(v.pop('detail_json'));v['reviews']=[dict(r) for r in c.execute('SELECT id,decision,note,created_at FROM finding_reviews WHERE version_id=? ORDER BY rowid',(v['id'],))]
   if result.get('contract_version')==VERSION and v['kind']=='compare_documents' and v['detail'].get('contract_version')!=VERSION:
    historical.append(v);continue
   ids.update(v['evidence_ids']);ids.update(v['detail'].get('template_evidence_ids',[]));findings.append(v)
  if any(x.get('findings_candidates') for x in result['results']) and not findings:raise ValueError('当前初筛尚未建立线索版本，请重新初筛')
  for group in result['results']:
   ids.update(group.get('evidence_ids',[]))
  # Text positions remain complete in immutable snapshot directories. Render
  # source references once; do not expand occurrence products into PDF pages.
  ids.update(result.get('assessment',{}).get('procurement_context',{}).get('evidence_ids',[]))
  for h in result.get('assessment',{}).get('hypotheses',[]):ids.update(h.get('support',[])+h.get('counterevidence',[]))
  evidence={};file_hashes={}
  for eid in sorted(ids):
   if eid.startswith('material:'):
    from backend.material_analysis.store import read_source,text
    source=read_source(case_id,eid);payload=source['payload'];evidence[eid]={'id':eid,'file_id':source['file_id'],'name':source['name'],'excerpt':text(case_id,eid),'source_location':payload.get('location') or {'page':payload.get('page'),'bbox':payload.get('bbox')}}
    continue
   if eid.startswith(('business:','metadata:','s8platform:','annotation:','screen:')):
    from backend.tools.business_screen import read_business_source
    from backend.tools.file_metadata import read_metadata_source
    from backend.api.s8_platform import read_s8_platform_source
    from backend.tools.annotation_sources import read as read_annotation
    from backend.tools.calculation_sources import read as read_calculation
    source=read_calculation(case_id,eid) or read_annotation(case_id,eid) or read_business_source(case_id,eid) or read_metadata_source(case_id,eid) or read_s8_platform_source(case_id,eid)
    if not source:raise ValueError('业务来源不存在或不属于本项目')
    evidence[eid]={'id':eid,'name':source.get('name','业务记录'),'source_location':{},'excerpt':json.dumps(source,ensure_ascii=False),'source_type':source['source_type']}
    continue
   e=c.execute('SELECT e.id,e.file_id,e.source_location,e.excerpt,e.content_hash,f.name,f.sha FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
   if not e or not verify_id(case_id,eid,file_hashes):raise ValueError('存在无效或不属于项目的证据，不能生成报告')
   e=dict(e);e['source_location']=json.loads(e['source_location']);evidence[eid]=e
  unresolved=[dict(x) for x in c.execute('''SELECT f.id,f.kind,MAX(v.material_revision) last_revision FROM case_findings f JOIN case_finding_versions v ON v.finding_id=f.id WHERE f.case_id=? GROUP BY f.id HAVING MAX(v.material_revision)<>?''',(case_id,rev))]
  max_review=c.execute('SELECT COALESCE(MAX(r.rowid),0) FROM finding_reviews r JOIN case_finding_versions v ON v.id=r.version_id WHERE v.case_id=?',(case_id,)).fetchone()[0]
  run=c.execute('SELECT id,status,material_revision FROM agent_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,rev)).fetchone()
 from backend.material_analysis.jobs import enabled
 extra=[];analysis_revision=0;risk_summary=None
 if enabled():
  from backend.material_analysis.store import current,read_source,text,manifest,digest
  from backend.api.material_analysis import view
  projection=view(case_id);risk_summary={k:projection[k] for k in ('summary','active_count','material_count','pending_clue_count','pending_items','items','material_requests','status','deep_status','scope_notice','reviewed_exclusions','specified_results','investigation')}
  risk_summary['investigation']={k:projection['investigation'][k] for k in ('run_id','material_revision','status','label','summary','historical','published','conclusions','scope_notice') if k in projection['investigation']}
  # Reports include all pages, bound to the same projection snapshot.
  offset=projection['next_offset']
  while offset is not None:
   page=view(case_id,offset,snapshot_ref=projection['snapshot_ref']);risk_summary['items']+=page['items'];offset=page['next_offset']
  visible={r['id'] for r in risk_summary['items']};findings=[f for f in findings if f['id'] in visible]
  extra=[r for r in current(case_id,digest(manifest(case_id))) if r['id'] in visible]
  for item in extra:
   for eid in item['evidence_ids']:
    if eid.startswith('material:'):
     source=read_source(case_id,eid);payload=source['payload'];evidence[eid]={'id':eid,'file_id':source['file_id'],'name':source['name'],'excerpt':text(case_id,eid),'source_location':payload.get('location') or {'page':payload.get('page'),'bbox':payload.get('bbox')}}
  for item in [*risk_summary['items'],*risk_summary.get('pending_items',[]),*risk_summary.get('specified_results',[]),*risk_summary.get('investigation',{}).get('conclusions',[])]:
   for eid in item['evidence_ids']:
    if eid in evidence:continue
    if eid.startswith('material:'):
     source=read_source(case_id,eid);p=source['payload'];evidence[eid]={'id':eid,'file_id':source['file_id'],'name':source['name'],'excerpt':text(case_id,eid),'source_location':p.get('location') or {'page':p.get('page'),'bbox':p.get('bbox')}}
    elif eid.startswith(('business:','metadata:','s8platform:','annotation:','screen:')):
     from backend.tools.business_screen import read_business_source
     from backend.tools.file_metadata import read_metadata_source
     from backend.api.s8_platform import read_s8_platform_source
     from backend.tools.annotation_sources import read as read_annotation
     from backend.tools.calculation_sources import read as read_calculation
     source=read_calculation(case_id,eid) or read_annotation(case_id,eid) or read_business_source(case_id,eid) or read_metadata_source(case_id,eid) or read_s8_platform_source(case_id,eid)
     if not source or not verify_id(case_id,eid,{}):raise ValueError('报告依据已失效')
     evidence[eid]={'id':eid,'name':source.get('name','业务记录'),'source_location':{},'excerpt':json.dumps(source,ensure_ascii=False),'source_type':source['source_type']}
    else:
     with db() as c:original=c.execute('SELECT e.*,f.name FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
     if not original or not verify_id(case_id,eid,{}):raise ValueError('报告依据已失效')
     evidence[eid]={**dict(original),'source_location':json.loads(original['source_location'])}
  with db() as c:analysis_revision=c.execute('SELECT COALESCE(MAX(sequence),0) FROM material_publications WHERE case_id=?',(case_id,)).fetchone()[0]
 if report_stamp(case_id)!=initial_stamp:raise ValueError('读取期间材料、核查或复核已变化，请重试')
 max_review=initial_stamp[1]
 return redact_snapshot({'risk_summary':risk_summary,'material_analysis':extra,'analysis_revision':analysis_revision,'case':dict(case),'material_revision':rev,'screen_id':screen['id'],'review_revision':max_review,'run':dict(run) if run else None,'synthetic':bool(synthetic),'created_at':datetime.now(timezone.utc).isoformat(),'files':files,'screen':result,'findings':findings,'historical_findings':historical,'unresolved':unresolved,'evidence':evidence})

def redact_snapshot(value):
 if isinstance(value,dict):return {key:redact_snapshot(item) for key,item in value.items()}
 if isinstance(value,list):return [redact_snapshot(item) for item in value]
 return redact_identifiers(value) if isinstance(value,str) else value

# Reading views use only the frozen report data. Stored originals remain untouched.
from backend.reports.reading import render_html,render_pdf

def create(case_id,synthetic=False):
 if not REPORT_LOCK.acquire(blocking=False):raise ValueError('已有报告正在生成，请稍后重试')
 try:return _create(case_id,synthetic)
 finally:REPORT_LOCK.release()

def _create(case_id,synthetic=False):
 s=snapshot(case_id,synthetic);raw=json.dumps(s,ensure_ascii=False,sort_keys=True,separators=(',',':'));hash_=hashlib.sha256(raw.encode()).hexdigest();html_data=render_html(s,hash_);pdf_data=render_pdf(s,hash_);rid=uuid.uuid4().hex
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  now=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  last=report_stamp(case_id)[1]
  latest=c.execute('SELECT id FROM screen_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,s['material_revision'])).fetchone()
  if not now or now['revision']!=s['material_revision'] or last!=s['review_revision'] or not latest or latest['id']!=s['screen_id']:raise ValueError('生成期间材料或复核已变化，请重试')
  if c.execute("SELECT 1 FROM sqlite_master WHERE name='material_publications'").fetchone():
   latest_analysis=c.execute('SELECT COALESCE(MAX(sequence),0) FROM material_publications WHERE case_id=?',(case_id,)).fetchone()[0]
   if latest_analysis!=s['analysis_revision']:raise ValueError('生成期间核查结果已变化，请重试')
  c.execute('INSERT INTO report_snapshots(id,case_id,material_revision,review_revision,snapshot_hash,snapshot_json,html_blob,pdf_blob,created_at) VALUES(?,?,?,?,?,?,?,?,?)',(rid,case_id,s['material_revision'],s['review_revision'],hash_,raw,html_data,pdf_data,s['created_at']))
 return {'id':rid,'material_revision':s['material_revision'],'snapshot_hash':hash_,'created_at':s['created_at']}
