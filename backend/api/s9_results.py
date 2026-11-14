from fastapi import APIRouter,HTTPException
from backend.s9.positions import snapshot,Directory
router=APIRouter()

def read(case,key,operation):
 try:
  result,stale=snapshot(case,key);page=operation(Directory(result))
  from backend.agent.graph import verify_id
  hashes={}
  refs={span['source'] for item in page['items'] for span in item.get('sources',[])}
  for eid in refs:
   if not verify_id(case,eid,hashes):raise ValueError('来源已失效，请核对原件')
  return {**page,'snapshot_key':result['snapshot_key'],'material_revision':result['material_revision'],'stale':stale}
 except LookupError as e:raise HTTPException(404,str(e))
 except ValueError as e:raise HTTPException(409,str(e))

@router.get('/api/cases/{case_id}/screen/snapshots/{key}/groups')
def groups(case_id:str,key:str,cursor:str='',limit:int=20):return read(case_id,key,lambda d:d.groups(cursor,limit))
@router.get('/api/cases/{case_id}/screen/snapshots/{key}/groups/{group_id}/occurrences')
def occurrences(case_id:str,key:str,group_id:str,cursor:str='',limit:int=20,reference:str=''):return read(case_id,key,lambda d:d.occurrences(group_id,cursor,limit,reference))

from backend.api.reviews import Review
@router.post('/api/cases/{case_id}/screen/snapshots/{key}/groups/{group_id}/reviews',status_code=201)
def review_content(case_id:str,key:str,group_id:str,body:Review,reference:str=''):
 try:
  result,stale=snapshot(case_id,key)
  if stale:raise ValueError('材料或规则已变化，历史内容组不能作为当前版本复核')
  directory=Directory(result);text=directory.find(group_id,reference);spans=directory.content_sources(text);ids=sorted({s['source'] for s in spans})
  from backend.agent.graph import verify_id
  hashes={}
  if any(not verify_id(case_id,eid,hashes) for eid in ids):raise ValueError('来源已失效，请核对原件')
  from backend.db import db
  from backend.db.reviews import insert_snapshot,digest
  from backend.s9.results import VERSION
  from backend.s9.jobs import rules_key
  import uuid
  item={'content_group_id':group_id,'contract_version':VERSION,'text':text,'normalized_text':text,'sources':ids,'source_spans':spans,'associations':[{'parties':directory.documents(text)}]}
  with db() as c:
   c.execute('BEGIN IMMEDIATE');rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
   if not rev or rev[0]!=result['material_revision'] or result['input_rules_key']!=rules_key():raise ValueError('材料或规则已变化，请重新初筛')
   insert_snapshot(c,{'case_id':case_id,'material_revision':rev[0],'contract_version':VERSION,'text_content_groups':[item],'results':[]})
   stable=digest('compare_documents',ids+[group_id]);version=c.execute('SELECT v.id FROM case_findings f JOIN case_finding_versions v ON v.finding_id=f.id WHERE f.case_id=? AND f.stable_key=? AND v.material_revision=?',(case_id,stable,rev[0])).fetchone()
   rid=uuid.uuid4().hex;c.execute('INSERT INTO finding_reviews(id,version_id,decision,note) VALUES(?,?,?,?)',(rid,version[0],body.decision,body.note.strip()))
  return {'id':rid,'version_id':version[0],'decision':body.decision}
 except LookupError as e:raise HTTPException(404,str(e))
 except ValueError as e:raise HTTPException(409,str(e))

@router.get('/api/cases/{case_id}/assessment/observations')
def assessment_observations(case_id:str,offset:int=0,limit:int=20):
 if offset<0 or not 1<=limit<=50:raise HTTPException(422,'分页范围无效')
 from backend.api.p3 import latest_screen
 latest=latest_screen(case_id);result=latest.get('result') or {};assessment=result.get('assessment')
 if not assessment:raise HTTPException(409,'尚无业务快照，请重新规则初筛')
 values=assessment['observations'];items=values[offset:offset+limit]
 from backend.agent.graph import verify_id
 hashes={}
 if any(not verify_id(case_id,eid,hashes) for obs in items for eid in obs['evidence_ids']):raise HTTPException(409,'原文来源失效')
 return {'version':assessment['version'],'material_revision':result['material_revision'],'snapshot_key':result.get('snapshot_key'),'stale':latest['stale'],'items':items,'total':len(values),'next_offset':offset+limit if offset+limit<len(values) else None}
