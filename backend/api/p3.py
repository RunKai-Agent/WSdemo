import json, uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from backend.db import db
from backend.db.reviews import insert_snapshot
from backend.tools.service import screen_case,set_metadata

router=APIRouter()
class MaterialRole(BaseModel):
 role: str
 bidder_id: str=Field(default='',max_length=100)

@router.put('/api/cases/{case_id}/files/{file_id}/role')
def update_role(case_id:str,file_id:str,body:MaterialRole):
 try:return set_metadata(case_id,file_id,body.role,body.bidder_id)
 except ValueError as e:raise HTTPException(422,str(e))
 except LookupError:raise HTTPException(404,'材料不存在')

@router.post('/api/cases/{case_id}/screen')
def run_screen(case_id:str):
 try: result=screen_case(case_id)
 except LookupError:raise HTTPException(404,'项目不存在')
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if not rev or rev['revision']!=result['material_revision']:raise HTTPException(409,'材料已变化，请重新初筛')
  insert_snapshot(c,result)
  c.execute('INSERT INTO screen_runs(id,case_id,material_revision,result_json) VALUES(?,?,?,?)',(uuid.uuid4().hex,case_id,result['material_revision'],json.dumps(result,ensure_ascii=False)))
 return result

@router.get('/api/cases/{case_id}/screen/latest')
def latest_screen(case_id:str):
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  row=c.execute('SELECT result_json FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
 if not row:return {'result':None,'stale':False}
 result=json.loads(row['result_json']);return {'result':result,'stale':not rev or result['material_revision']!=rev['revision']}

@router.get('/api/cases/{case_id}/evidence/{evidence_id}')
def get_evidence(case_id:str,evidence_id:str):
 import json
 with db() as c:r=c.execute('SELECT id,file_id,source_location,excerpt,content_hash FROM evidence_records WHERE id=? AND case_id=?',(evidence_id,case_id)).fetchone()
 if not r:raise HTTPException(404,'证据不存在')
 out=dict(r);out['source_location']=json.loads(out['source_location']);return out
