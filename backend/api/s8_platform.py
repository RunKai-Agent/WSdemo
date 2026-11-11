"""Case-scoped synthetic/platform adapter; imports only supplied records, no collection."""
import hashlib,json,re,uuid,os,hmac
from datetime import datetime
from typing import Literal
from fastapi import APIRouter,HTTPException,Header
from pydantic import BaseModel,ConfigDict,Field,model_validator
from backend.db import db

router=APIRouter()
class PlatformRecord(BaseModel):
 model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
 case_id:str=Field(min_length=1,max_length=100)
 lot_id:str=Field(min_length=1,max_length=100)
 bidder_id:str=Field(min_length=1,max_length=100)
 source_system:str=Field(min_length=1,max_length=100)
 external_record_id:str=Field(min_length=1,max_length=200)
 kind:Literal['handler','member','attachment']
 source_ref:str=Field(min_length=1,max_length=500)
 occurred_at:datetime
 synthetic:bool
 role:str=''
 name:str=''
 subject_id:str=''
 subject_type:Literal['person','organization','unknown']='unknown'
 action_type:str=''
 account_id:str=''
 principal:str=''
 authorization_scope:str=''
 identifier_type:str=''
 identifier_value:str=''
 issuer:str=''
 verification_status:Literal['unverified','confirmed']='unverified'
 file_sha256:str=''
 document_type:str=''
 supersedes_id:str|None=None
 @model_validator(mode='before')
 @classmethod
 def map_contract_names(cls,raw):
  if not isinstance(raw,dict):return raw
  values=dict(raw)
  aliases={'external_event_id':'external_record_id','external_document_id':'external_record_id','handler_subject_id':'subject_id','person_subject_id':'subject_id','handler_type':'subject_type','uploaded_at':'occurred_at'}
  for source,target in aliases.items():
   if source in values:
    if target in values and values[target]!=values[source]:raise ValueError('同义字段冲突')
    values[target]=values.pop(source)
  return values
 @model_validator(mode='after')
 def validate_record(self):
  if not self.occurred_at.tzinfo or self.occurred_at.utcoffset() is None:raise ValueError('时间必须包含时区')
  if self.kind=='handler' and (not self.subject_id or not self.action_type or self.subject_type=='unknown'):raise ValueError('办理记录需提供主体、类别和动作')
  if self.kind=='member' and (not self.role or not self.subject_id or not self.name):raise ValueError('成员记录需提供角色、主体编号和姓名')
  if self.kind=='attachment' and (not re.fullmatch(r'[a-f0-9]{64}',self.file_sha256) or not self.document_type):raise ValueError('附件需提供 SHA-256 和类型')
  return self

class Batch(BaseModel):
 records:list[PlatformRecord]=Field(min_length=1,max_length=100)

def source_id(row):
 return 's8platform:'+row['id']+':'+hashlib.sha256(json.dumps(dict(row),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def read_s8_platform_source(case_id,eid):
 parts=eid.split(':')
 if len(parts)!=3 or parts[0]!='s8platform' or not re.fullmatch('[0-9a-f]{32}',parts[1]) or not re.fullmatch('[0-9a-f]{64}',parts[2]):return None
 with db() as c:row=c.execute('SELECT * FROM s8_platform_records WHERE case_id=? AND id=?',(case_id,parts[1])).fetchone()
 if not row or source_id(row)!=eid or hashlib.sha256(row['payload'].encode()).hexdigest()!=row['payload_hash']:return None
 data=json.loads(row['payload']);data.pop('identifier_value',None);data.pop('subject_id',None);data.pop('account_id',None)
 return {'id':eid,'source_type':'s8_platform','name':'合成平台记录' if data['synthetic'] else '平台记录','data':data}

def insert_record(c,case_id,record):
 if record.case_id!=case_id:raise HTTPException(400,'项目不匹配')
 if not c.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=? AND source_system=?',(case_id,record.lot_id,record.bidder_id,record.source_system)).fetchone():raise HTTPException(400,'投标人未在本项目标段及来源登记')
 if c.execute("SELECT 1 FROM s8_platform_records WHERE case_id=? AND json_extract(payload,'$.synthetic')!=? LIMIT 1",(case_id,int(record.synthetic))).fetchone():raise HTTPException(409,'合成与真实平台记录不能导入同一项目')
 payload=json.dumps(record.model_dump(mode='json'),ensure_ascii=False,sort_keys=True,separators=(',',':'))
 old=c.execute('SELECT * FROM s8_platform_records WHERE source_system=? AND external_record_id=?',(record.source_system,record.external_record_id)).fetchone()
 if old:
  if old['case_id']!=case_id or old['payload']!=payload:raise HTTPException(409,'来源编号冲突')
  return {'id':old['id'],'evidence_id':source_id(old),'replayed':True}
 if record.supersedes_id:
  prior=c.execute('SELECT * FROM s8_platform_records WHERE id=? AND case_id=?',(record.supersedes_id,case_id)).fetchone()
  if not prior or (prior['source_system'],prior['lot_id'],prior['bidder_id'],prior['kind'])!=(record.source_system,record.lot_id,record.bidder_id,record.kind):raise HTTPException(422,'更正来源不匹配')
  if c.execute('SELECT 1 FROM s8_platform_records WHERE supersedes_id=?',(record.supersedes_id,)).fetchone():raise HTTPException(409,'记录已被更正')
 if record.kind=='attachment' and not c.execute("SELECT 1 FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? AND f.sha=? AND m.bidder_id=? AND m.role IN ('bid','quote')",(case_id,record.file_sha256,record.bidder_id)).fetchone():raise HTTPException(422,'附件哈希不对应本项目已上传原件')
 ident=uuid.uuid4().hex;c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
 c.execute('INSERT INTO s8_platform_records(id,case_id,lot_id,bidder_id,source_system,external_record_id,kind,supersedes_id,revision,payload,payload_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(ident,case_id,record.lot_id,record.bidder_id,record.source_system,record.external_record_id,record.kind,record.supersedes_id,rev,payload,hashlib.sha256(payload.encode()).hexdigest()))
 row=c.execute('SELECT * FROM s8_platform_records WHERE id=?',(ident,)).fetchone()
 return {'id':ident,'evidence_id':source_id(row),'revision':rev,'replayed':False}

@router.post('/api/cases/{case_id}/s8-platform-records')
def add_platform_records(case_id:str,body:Batch,x_s8_token:str|None=Header(default=None)):
 real_sources={r.source_system for r in body.records if not r.synthetic}
 if real_sources:
  try:tokens=json.loads(os.getenv('BIAOZHENG_S8_PLATFORM_TOKENS','{}'))
  except (ValueError,TypeError):raise HTTPException(503,'平台来源认证尚未配置')
  if not isinstance(tokens,dict) or any(not isinstance(tokens.get(source),str) or not tokens[source] for source in real_sources):raise HTTPException(503,'平台来源认证尚未配置')
  if not x_s8_token or any(not hmac.compare_digest(tokens[source],x_s8_token) for source in real_sources):raise HTTPException(403,'平台来源认证失败')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  return {'records':[insert_record(c,case_id,record) for record in body.records]}

@router.get('/api/cases/{case_id}/s8-platform-records')
def list_platform_records(case_id:str,lot_id:str='',bidder_id:str='',offset:int=0,limit:int=50):
 if offset<0 or not 1<=limit<=100:raise HTTPException(422,'分页范围无效')
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  rows=c.execute("SELECT * FROM s8_platform_records WHERE case_id=? AND (?='' OR lot_id=?) AND (?='' OR bidder_id=?) ORDER BY revision LIMIT ? OFFSET ?",(case_id,lot_id,lot_id,bidder_id,bidder_id,limit+1,offset)).fetchall()
 return {'records':[read_s8_platform_source(case_id,source_id(r)) for r in rows[:limit]],'has_more':len(rows)>limit,'offset':offset,'connection_status':'not_connected','notice':'仅列出主动导入的记录；尚未接入外部平台'}
