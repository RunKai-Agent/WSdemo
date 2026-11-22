"""Case-scoped versioned findings and append-only human decisions."""
import json,uuid
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from typing import Literal
from backend.db import db
router=APIRouter()
class Review(BaseModel):
 decision:Literal['confirmed','excluded','needs_more']
 note:str=Field(default='',max_length=2000)

def version(row,c):
 out=dict(row);out['evidence_ids']=json.loads(out.pop('evidence_json'));out['detail']=json.loads(out.pop('detail_json'))
 out['contract_version']=out['detail'].get('contract_version','legacy')
 out['reviews']=[dict(x) for x in c.execute('SELECT id,decision,note,created_at FROM finding_reviews WHERE version_id=? ORDER BY rowid',(out['id'],))]
 return out
@router.get('/api/cases/{case_id}/findings')
def case_findings(case_id:str,status:str='',subject:str=''):
 from backend.tools.source_verification import session
 with session():return _case_findings(case_id,status,subject)

def _case_findings(case_id,status='',subject='',*,current_result=None):
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if not rev:raise HTTPException(404,'项目不存在')
  rows=c.execute('''SELECT f.id AS finding_id,f.kind,v.* FROM case_findings f JOIN case_finding_versions v ON v.id=(SELECT vv.id FROM case_finding_versions vv WHERE vv.finding_id=f.id ORDER BY vv.material_revision DESC LIMIT 1) WHERE f.case_id=? ORDER BY v.created_at DESC,f.id''',(case_id,)).fetchall()
  if current_result is None:
   recent=c.execute('SELECT result_json FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
   from backend.s9.payloads import loads_snapshot
   current_result=loads_snapshot(recent[0]) if recent else {}
  current_contract=current_result.get('contract_version')
  from backend.agent.assessment_updates import latest as latest_assessment
  investigated=latest_assessment(case_id,rev['revision'],current_result.get('snapshot_key'))
  current_issues={i['id']:i for i in (investigated or current_result.get('assessment') or {}).get('issues',[])}
  out=[];file_hashes={}
  for row in rows:
   item=version(row,c);item['stale']=item['material_revision']!=rev['revision']
   item['schema_outdated']=item['kind']=='compare_documents' and current_contract=='s9-result-v4' and item['contract_version']!='s9-result-v4'
   item['stale']=item['stale'] or item['schema_outdated']
   if item['kind'] in ('compare_documents','screen_bid_handlers','screen_management_members','inspect_mixed_documents','compare_file_metadata'):
    from backend.agent.graph import verify_id
    item['invalid_source']=any(not verify_id(case_id,eid,file_hashes) for eid in item['evidence_ids']);item['stale']=item['stale'] or item['invalid_source']
   if status and item['status']!=status:continue
   if subject:
    holders=[x['bidder_id'] or '' for eid in item['evidence_ids'] for x in c.execute('SELECT m.bidder_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id))]
    if subject not in json.dumps(item['detail'],ensure_ascii=False) and not any(subject in name for name in holders):continue
   if item['detail'].get('id') in current_issues:item['detail']={**item['detail'],**current_issues[item['detail']['id']]}
   item['observation_only']=bool(current_result.get('assessment')) and not item['kind'].startswith('business:')
   out.append(item)
  return {'material_revision':rev['revision'],'findings':out}
@router.get('/api/findings/{finding_id}/versions')
def versions(finding_id:str):
 with db() as c:
  rows=c.execute('SELECT * FROM case_finding_versions WHERE finding_id=? ORDER BY material_revision DESC',(finding_id,)).fetchall()
  if not rows:
   from backend.material_analysis.store import version_item
   if c.execute("SELECT 1 FROM sqlite_master WHERE name='material_publications'").fetchone():
    publications=c.execute('SELECT * FROM material_publications WHERE stable_key=? ORDER BY sequence DESC',(finding_id,)).fetchall()
    if publications:return {'versions':[version_item(r,c) for r in publications]}
   raise HTTPException(404,'线索不存在')
  return {'versions':[version(r,c) for r in rows]}
@router.post('/api/finding-versions/{version_id}/reviews',status_code=201)
def review(version_id:str,body:Review):
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute('''SELECT v.*,r.revision FROM case_finding_versions v JOIN case_revisions r ON r.case_id=v.case_id WHERE v.id=?''',(version_id,)).fetchone()
  if not row:
   if c.execute("SELECT 1 FROM sqlite_master WHERE name='material_publications'").fetchone():
    publication=c.execute('SELECT * FROM material_publications WHERE id=?',(version_id,)).fetchone()
    if publication:
     from backend.material_analysis.store import manifest,digest,verify
     m=manifest(publication['case_id']);latest_pub=c.execute('SELECT id FROM material_publications WHERE stable_key=? AND case_id=? ORDER BY sequence DESC LIMIT 1',(publication['stable_key'],publication['case_id'])).fetchone()
     if publication['revision']!=m['revision'] or publication['input_key']!=digest(m) or latest_pub[0]!=version_id:raise HTTPException(409,'材料或结果已变化，请复核当前版本')
     from backend.agent.graph import verify_id
     if not all(verify_id(publication['case_id'],e,{}) for e in json.loads(publication['evidence_json'])):raise HTTPException(409,'来源已失效，请核对原件')
     rid=uuid.uuid4().hex;c.execute('INSERT INTO finding_reviews(id,version_id,decision,note) VALUES(?,?,?,?)',(rid,version_id,body.decision,body.note.strip()));return {'id':rid,'decision':body.decision}
   raise HTTPException(404,'线索版本不存在')
  latest=c.execute('SELECT id FROM case_finding_versions WHERE finding_id=? ORDER BY material_revision DESC LIMIT 1',(row['finding_id'],)).fetchone()
  if row['material_revision']!=row['revision'] or latest['id']!=version_id:raise HTTPException(409,'材料或线索版本已变化，请重新初筛并复核')
  kind=c.execute('SELECT kind FROM case_findings WHERE id=?',(row['finding_id'],)).fetchone()
  recent=c.execute('SELECT result_json FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(row['case_id'],)).fetchone()
  if kind and kind['kind']=='compare_documents' and recent and json.loads(recent[0]).get('contract_version')=='s9-result-v4' and json.loads(row['detail_json']).get('contract_version')!='s9-result-v4':raise HTTPException(409,'该线索属于历史契约，请复核当前内容组')
  if kind and kind['kind'] in ('compare_documents','screen_bid_handlers','screen_management_members','inspect_mixed_documents','compare_file_metadata'):
   from backend.agent.graph import verify_id
   if any(not verify_id(row['case_id'],eid,{}) for eid in json.loads(row['evidence_json'])):raise HTTPException(409,'来源无效，请重新核对原件')
  rid=uuid.uuid4().hex;c.execute('INSERT INTO finding_reviews(id,version_id,decision,note) VALUES(?,?,?,?)',(rid,version_id,body.decision,body.note.strip()))
 return {'id':rid,'decision':body.decision}
