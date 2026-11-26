import json, uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from backend.db import db
from backend.s9.payloads import loads_snapshot
from backend.db.reviews import insert_snapshot
from backend.tools.service import screen_case,set_metadata

router=APIRouter()
class MaterialRole(BaseModel):
 role: str
 bidder_id: str=Field(default='',max_length=100)
 quote_basis: str | None = None

@router.put('/api/cases/{case_id}/files/{file_id}/role')
def update_role(case_id:str,file_id:str,body:MaterialRole):
 try:
  result=set_metadata(case_id,file_id,body.role,body.bidder_id,body.quote_basis)
  with db() as c:
   row=c.execute('SELECT result_json FROM auto_annotations WHERE file_id=? AND case_id=?',(file_id,case_id)).fetchone()
   if row:
    data=json.loads(row['result_json']);data['manual_confirmed']=True
    c.execute('UPDATE auto_annotations SET result_json=? WHERE file_id=?',(json.dumps(data,ensure_ascii=False),file_id))
  return result
 except ValueError as e:raise HTTPException(422,str(e))
 except LookupError:raise HTTPException(404,'材料不存在')

@router.post('/api/cases/{case_id}/screen')
def run_screen(case_id:str):
 try: result=screen_case(case_id)
 except LookupError:raise HTTPException(404,'项目不存在')
 except InterruptedError as exc:raise HTTPException(409,str(exc))
 return result

@router.get('/api/cases/{case_id}/screen/workbench')
def screen_workbench(case_id:str):
 """Read the published header without deserializing details or text catalogs."""
 from backend.s9.jobs import rules_key
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=? AND NOT EXISTS(SELECT 1 FROM deleted_cases WHERE case_id=?)',(case_id,case_id)).fetchone()
  if not rev:raise HTTPException(404,'项目不存在')
  row=c.execute("""SELECT s.material_revision,s.snapshot_key,j.rules_key
   FROM screen_runs s LEFT JOIN s9_publications p ON p.screen_id=s.id LEFT JOIN s9_jobs j ON j.id=p.job_id
   WHERE s.case_id=? ORDER BY s.rowid DESC LIMIT 1""",(case_id,)).fetchone()
  if not row:return {'result':None,'stale':False}
  history=c.execute("""SELECT 1 FROM case_finding_versions v
    WHERE v.case_id=? AND (v.material_revision<>? OR EXISTS(SELECT 1 FROM finding_reviews r WHERE r.version_id=v.id)) LIMIT 1""",(case_id,rev[0])).fetchone()
 stale=row['material_revision']!=rev[0] or bool(row['rules_key'] and row['rules_key']!=rules_key())
 from backend.api.material_analysis import _summary_identity
 from backend.material_analysis.store import digest
 return {'stale':stale,'summary_token':digest(_summary_identity(case_id)),'result':{'case_id':case_id,'material_revision':row['material_revision'],
  'snapshot_key':row['snapshot_key'],'assessment':{},'has_history':bool(history),'stale':stale,'summary_only':True}}

@router.get('/api/cases/{case_id}/screen/records')
def screen_records(case_id:str,offset:int=0,tool:str='',snapshot_key:str=''):
 if offset<0:raise HTTPException(422,'分页范围无效')
 current=read_screen(case_id,reuse_presentation=True)
 result=current['result']
 if not result:return {'items':[],'total':0,'tools':[]}
 if snapshot_key and snapshot_key!=result.get('snapshot_key'):raise HTTPException(409,'初筛结果已更新，请重试')
 groups=result.get('results',[])
 matches=[(i,g) for i,g in enumerate(groups) if not tool or g['tool']==tool]
 items=[]
 for i,g in matches[offset:offset+6]:
  metrics={k:v for k,v in g.get('metrics',{}).items() if k not in ('source_blocks','match_catalogs')}
  items.append({**g,'metrics':metrics,'original_group_index':i})
 indices={g['original_group_index'] for g in items}
 presentation=result.get('presentation') or {}
 from backend.api.reviews import _case_findings
 from backend.tools.source_verification import session
 kinds={g['tool'] for g in items}
 refs={ref for g in items for ref in g.get('evidence_ids',[])}
 with session():
  findings=[{**{key:f[key] for key in ('id','kind','finding_id','evidence_ids','stale','reviews')},
             'detail':{key:f['detail'][key] for key in ('id','content_group_id','relation','field','kind') if key in f['detail']}}
            for f in _case_findings(case_id,current_result=result)['findings']
            if f['kind'] in kinds and refs.intersection(f['evidence_ids'])]
 return {'findings':findings,'snapshot_key':result.get('snapshot_key'),'items':items,'total':len(matches),'tools':list(dict.fromkeys(g['tool'] for g in groups)),
  'warnings':result.get('warnings',[]),'notice':result.get('notice'),'presentation':{
   'candidate_records':[r for r in presentation.get('candidate_records',[]) if r.get('group_index') in indices],
   'person_tasks':presentation.get('person_tasks',[])}}

@router.get('/api/cases/{case_id}/screen/latest')
def latest_screen(case_id:str):
 return read_screen(case_id,reuse_presentation=True)

def read_screen(case_id:str,*,reuse_presentation=False):
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  row=c.execute('SELECT id,result_json FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  reviewed=c.execute('SELECT 1 FROM case_finding_versions v JOIN finding_reviews r ON r.version_id=v.id WHERE v.case_id=? AND v.material_revision=? LIMIT 1',(case_id,rev[0])).fetchone() if reuse_presentation and rev else None
  publication=c.execute('SELECT j.rules_key FROM s9_publications p JOIN s9_jobs j ON j.id=p.job_id WHERE p.screen_id=?',(row['id'],)).fetchone() if row else None
 if not row:return {'result':None,'stale':False}
 from backend.s9.jobs import rules_key
 result=loads_snapshot(row['result_json'])
 from backend.agent.assessment_updates import latest as latest_assessment
 investigated=latest_assessment(case_id,result['material_revision'],result.get('snapshot_key'))
 if investigated:result['assessment']=investigated
 from backend.tools.operator_details import present
 from backend.tools.screen_presentation import VERSION as presentation_version
 if result.get('assessment') and (not reuse_presentation or investigated or reviewed or (result.get('presentation') or {}).get('version')!=presentation_version):result['presentation']=present(result)
 return {'result':result,'stale':not rev or result['material_revision']!=rev['revision'] or bool((result.get('input_rules_key') or (publication['rules_key'] if publication else None)) and (result.get('input_rules_key') or publication['rules_key'])!=rules_key())}

@router.get('/api/cases/{case_id}/evidence/{evidence_id}')
def get_evidence(case_id:str,evidence_id:str):
 import json
 if evidence_id.startswith('material:'):
  from backend.material_analysis.store import read_source,text
  try:value=read_source(case_id,evidence_id)
  except (LookupError,ValueError,OSError):raise HTTPException(409,'来源已失效，请核对原件')
  payload=value['payload'];loc={**(payload.get('location') or {'page':payload.get('page'),'bbox':payload.get('bbox'),'quality_flags':payload.get('quality',[])}),**payload.get('layout',{})}
  return {'id':evidence_id,'file_id':value['file_id'],'name':value['name'],'source_location':loc,'excerpt':text(case_id,evidence_id),'material_kind':value['kind'],'parent_sources':payload.get('parents',[]),'context_sources':payload.get('context_sources',[]),'region_url':('/api/cases/'+case_id+'/material-regions/'+evidence_id.split(':',1)[1]) if value['kind']=='region' and loc.get('bbox') and (loc['bbox'][2]-loc['bbox'][0])*(loc['bbox'][3]-loc['bbox'][1])<=.65 else None}
 if evidence_id.startswith(('business:','metadata:','s8platform:','annotation:','screen:')):
  from backend.tools.business_screen import read_business_source
  from backend.tools.file_metadata import read_metadata_source
  from backend.api.s8_platform import read_s8_platform_source
  from backend.tools.annotation_sources import read as read_annotation
  from backend.tools.calculation_sources import read as read_calculation
  source=read_calculation(case_id,evidence_id) or read_annotation(case_id,evidence_id) or read_business_source(case_id,evidence_id) or read_metadata_source(case_id,evidence_id) or read_s8_platform_source(case_id,evidence_id)
  if not source:raise HTTPException(404,'业务来源不存在')
  return source
 with db() as c:r=c.execute('SELECT id,file_id,source_location,excerpt,content_hash FROM evidence_records WHERE id=? AND case_id=?',(evidence_id,case_id)).fetchone()
 if not r:raise HTTPException(404,'证据不存在')
 from backend.agent.graph import verify_id
 if not verify_id(case_id,evidence_id,{}):raise HTTPException(409,'原文来源已失效或原件被更改')
 out=dict(r);loc=json.loads(out['source_location'])
 if loc.get('method') in ('docx_text','docx_table') and loc.get('line'):
  with db() as c:parsed=c.execute('SELECT blocks_json FROM document_parses WHERE file_id=?',(out['file_id'],)).fetchone()
  if parsed:
   block=next((b for b in json.loads(parsed[0]) if b.get('line')==loc['line'] and b.get('text')==out['excerpt']),None)
   if block:loc.update({k:block[k] for k in ('flow_section','table_id','table_row','table_column') if k in block})
 out['source_location']=loc
 return out

class QuoteCounterEvidence(BaseModel):
 code: str=Field(min_length=1,max_length=100)
 spec: str=Field(min_length=1,max_length=200)
 unit: str=Field(min_length=1,max_length=50)
 evidence_id: str=Field(min_length=1,max_length=100)
 note: str=Field(min_length=1,max_length=500)

@router.post('/api/cases/{case_id}/quote-counterevidence')
def register_quote_counterevidence(case_id:str,body:QuoteCounterEvidence):
 from backend.agent.graph import verify_id
 if not verify_id(case_id,body.evidence_id,{}):raise HTTPException(422,'无效或不属于本项目的证据')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute("SELECT m.role FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.case_id=? AND e.id=?",(case_id,body.evidence_id)).fetchone()
  if not row or row['role'] not in ('tender_template','supplement'):raise HTTPException(422,'依据须来自标注为招标模板或补充材料的原件')
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
  ident=uuid.uuid4().hex
  c.execute('INSERT INTO quote_counterevidence(id,case_id,code,spec,unit,evidence_id,note,revision) VALUES(?,?,?,?,?,?,?,?)',(ident,case_id,body.code.strip(),body.spec.strip(),body.unit.strip(),body.evidence_id,body.note.strip(),rev))
 return {'id':ident,'material_revision':rev,'notice':'人工标注的依据，仍需核验其适用性'}

@router.get('/api/cases/{case_id}/files/{file_id}/declared-metadata')
def declared_metadata(case_id:str,file_id:str):
 import hashlib,re
 from backend.db.database import DATA_DIR
 from backend.ingestion.file_metadata import extract_file_metadata
 if not re.fullmatch(r'[0-9a-f]{12}',file_id):raise HTTPException(404,'材料不存在')
 with db() as c:row=c.execute('SELECT f.kind,f.sha,f.name FROM files f WHERE f.id=? AND f.case_id=?',(file_id,case_id)).fetchone()
 if not row:raise HTTPException(404,'材料不存在')
 path=DATA_DIR/file_id
 if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(DATA_DIR.resolve()):raise HTTPException(404,'原件不存在')
 from backend.ingestion.limits import file_valid
 if not file_valid(path,row['sha']):raise HTTPException(409,'原件哈希不一致')
 try:result=extract_file_metadata(path if row['kind']=='.pdf' else path.read_bytes(),row['kind'])
 except ValueError as exc:raise HTTPException(422,str(exc))
 return {'source_type':'declared_file_metadata','file_id':file_id,'name':row['name'],'sha256':row['sha'],**result}

class ConfirmedBidderName(BaseModel):
 bidder_id: str=Field(min_length=1,max_length=100)
 name: str=Field(min_length=4,max_length=200)
 evidence_id: str=Field(min_length=1,max_length=100)

@router.post('/api/cases/{case_id}/confirmed-bidder-names')
def confirm_bidder_name(case_id:str,body:ConfirmedBidderName):
 from backend.agent.graph import verify_id
 if not verify_id(case_id,body.evidence_id,{}):raise HTTPException(422,'来源无效或不属于当前项目')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute('SELECT e.excerpt,m.bidder_id,m.role FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(body.evidence_id,case_id)).fetchone()
  if not row or row['role']!='bid' or row['bidder_id']!=body.bidder_id or body.name not in row['excerpt']:raise HTTPException(422,'来源必须是该投标人的投标文件，且原文包含确认名称')
  exists=c.execute('SELECT id FROM confirmed_bidder_names WHERE case_id=? AND bidder_id=? AND name=? AND evidence_id=?',(case_id,body.bidder_id,body.name,body.evidence_id)).fetchone()
  if exists:return {'id':exists['id'],'replayed':True}
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision'];ident=uuid.uuid4().hex
  c.execute('INSERT INTO confirmed_bidder_names(id,case_id,bidder_id,name,evidence_id,revision) VALUES(?,?,?,?,?,?)',(ident,case_id,body.bidder_id,body.name,body.evidence_id,rev))
 return {'id':ident,'replayed':False,'material_revision':rev}

@router.get('/api/cases/{case_id}/confirmed-bidder-names')
def list_confirmed_bidder_names(case_id:str):
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  rows=c.execute('SELECT id,bidder_id,name,evidence_id,revision,created_at FROM confirmed_bidder_names WHERE case_id=? ORDER BY revision',(case_id,)).fetchall()
 return {'names':[dict(row) for row in rows]}

@router.get('/api/cases/{case_id}/files/{file_id}/name-sources')
def list_bid_name_sources(case_id:str,file_id:str):
 from backend.tools.service import load_case
 try:_,docs=load_case(case_id)
 except LookupError:raise HTTPException(404,'项目不存在')
 doc=next((x for x in docs if x['id']==file_id and x['role']=='bid' and x['bidder_id']),None)
 if not doc:raise HTTPException(404,'未找到已绑定主体的投标材料')
 import re
 from backend.ingestion.auto_label import COMPANY
 pattern=re.compile(COMPANY+r'|(?:统一社会信用代码|社会信用代码)|(?<![0-9A-Za-z])[0-9A-Za-z]{18}(?![0-9A-Za-z])')
 sources=[{'id':x['source'],'text':x['text'],'location':x.get('location',{})} for x in doc['blocks'] if pattern.search(x['text'])]
 sources += [{'id':x['source'],'text':str(x['raw']),'location':{'sheet':x.get('sheet'),'address':x.get('address')}} for x in doc['cells'] if pattern.search(str(x.get('raw','')))]
 return {'sources':sources[:100],'truncated':len(sources)>100} 


class ConfirmedBidderIdentifier(BaseModel):
 bidder_id:str=Field(min_length=1,max_length=100)
 identifier:str=Field(min_length=18,max_length=18)
 evidence_id:str=Field(min_length=1,max_length=100)

@router.post('/api/cases/{case_id}/confirmed-bidder-identifiers')
def confirm_bidder_identifier(case_id:str,body:ConfirmedBidderIdentifier):
 from backend.agent.graph import verify_id
 from backend.tools.s8_identity import valid_identifier
 code=body.identifier.upper()
 if not valid_identifier(code,'统一社会信用代码'):raise HTTPException(422,'统一社会信用代码格式或校验位无效')
 if not verify_id(case_id,body.evidence_id,{}):raise HTTPException(422,'来源无效或不属于当前项目')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute('SELECT e.excerpt,m.bidder_id,m.role FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(body.evidence_id,case_id)).fetchone()
  if not row or row['role']!='bid' or row['bidder_id']!=body.bidder_id or code not in row['excerpt'].upper():raise HTTPException(422,'来源必须是该投标人的材料且包含该代码')
  existing=c.execute('SELECT id FROM confirmed_bidder_identifiers WHERE case_id=? AND bidder_id=? AND identifier=? AND evidence_id=?',(case_id,body.bidder_id,code,body.evidence_id)).fetchone()
  if existing:return {'id':existing['id'],'replayed':True}
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision'];ident=uuid.uuid4().hex
  c.execute('INSERT INTO confirmed_bidder_identifiers(id,case_id,bidder_id,identifier,evidence_id,revision) VALUES(?,?,?,?,?,?)',(ident,case_id,body.bidder_id,code,body.evidence_id,rev))
 return {'id':ident,'revision':rev,'replayed':False}
