"""Append-only, case-bound input contract for S8 platform and manual records."""
import json,uuid
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel,ConfigDict,Field,model_validator
from backend.db import db

router=APIRouter()
class S8Record(BaseModel):
 model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
 case_id:str=Field(min_length=1,max_length=100)
 lot_id:str=Field(min_length=1,max_length=100)
 bidder_id:str=Field(min_length=1,max_length=100)
 source_system:str=Field(min_length=1,max_length=100)
 external_id:str=Field(min_length=1,max_length=200)
 kind:Literal['handler','member','attachment']
 role:str=Field(default='',max_length=100)
 original_role:str=Field(default='',max_length=100)
 effective_range:str=Field(default='',max_length=200)
 confirmation_method:str=Field(default='',max_length=200)
 name:str=Field(default='',max_length=200)
 subject_type:Literal['person','organization','unknown']='unknown'
 identifier_type:str=Field(default='',max_length=100)
 identifier_value:str=Field(default='',max_length=100)
 issuer:str=Field(default='',max_length=100)
 principal:str=Field(default='',max_length=200)
 authorization_scope:str=Field(default='',max_length=200)
 verification_status:Literal['unverified','confirmed']='unverified'
 source_type:Literal['document','platform_event']
 source_id:str=Field(min_length=1,max_length=200)
 manual_ocr_correction:bool=False
 ocr_original_name:str=Field(default='',max_length=200)
 ocr_original_identifier:str=Field(default='',max_length=100)
 correction_note:str=Field(default='',max_length=500)
 field_sources:dict[str,str]=Field(default_factory=dict)
 supersedes_id:str|None=None
 @model_validator(mode='after')
 def valid(self):
  if self.manual_ocr_correction and (self.verification_status!='confirmed' or not self.correction_note or not (self.ocr_original_name or self.ocr_original_identifier)):raise ValueError('OCR 校正须已确认并记录原值和说明')
  if any(k not in ('role','principal','authorization_scope','identifier_value','identifier_type','issuer') or len(v)>200 for k,v in self.field_sources.items()):raise ValueError('字段来源无效')
  if self.kind=='handler' and self.role not in ('authorization_agent','bid_handler'):raise ValueError('办理人角色无效')
  if self.kind=='member' and self.role not in ('project_manager','project_lead','technical_lead','safety_officer','construction_officer','quality_officer','other_labeled'):raise ValueError('管理成员角色无效')
  if self.kind!='attachment' and not self.name:raise ValueError('姓名或机构名称不能为空')
  return self

@router.post('/api/cases/{case_id}/s8-records')
def add_s8_record(case_id:str,body:S8Record):
 if body.case_id!=case_id:raise HTTPException(400,'案件不匹配')
 from backend.agent.graph import verify_id
 if body.source_type=='document':
  if not verify_id(case_id,body.source_id,{}):raise HTTPException(422,'原文来源无效')
  with db() as c:r=c.execute('SELECT m.bidder_id,m.role,e.excerpt,e.source_location FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(body.source_id,case_id)).fetchone()
  if not r or r['bidder_id']!=body.bidder_id or r['role'] not in ('bid','quote'):raise HTTPException(422,'原文不属于该投标人的投标材料')
  with db() as c:lot=c.execute('SELECT l.lot_id FROM s8_document_lots l JOIN evidence_records e ON e.file_id=l.file_id WHERE l.case_id=? AND e.id=? ORDER BY l.id DESC LIMIT 1',(case_id,body.source_id)).fetchone()
  if lot and lot['lot_id']!=body.lot_id:raise HTTPException(422,'标段与材料绑定不一致')
  location=json.loads(r['source_location'])
  source_name=body.ocr_original_name if body.manual_ocr_correction and body.ocr_original_name else body.name
  if body.ocr_original_name and (not body.manual_ocr_correction or location.get('method')!='ocr'):raise HTTPException(422,'姓名校正须来自 OCR 原文')
  if source_name and source_name not in r['excerpt']:raise HTTPException(422,'姓名或 OCR 原值必须出现在提供的原文中')
  if body.identifier_value and body.verification_status=='confirmed':
   identifier_source_id=body.field_sources.get('identifier_value',body.source_id)
   if not verify_id(case_id,identifier_source_id,{}):raise HTTPException(422,'证件来源无效')
   with db() as c:identifier_source=c.execute('SELECT m.bidder_id,m.role,e.excerpt,e.source_location FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(identifier_source_id,case_id)).fetchone()
   if not identifier_source or identifier_source['bidder_id']!=body.bidder_id or identifier_source['role'] not in ('bid','quote'):raise HTTPException(422,'证件来源不属于该投标人')
   if body.ocr_original_identifier and (not body.manual_ocr_correction or json.loads(identifier_source['source_location']).get('method')!='ocr'):raise HTTPException(422,'编号校正须来自 OCR 原文')
   source_identifier=body.ocr_original_identifier if body.manual_ocr_correction and body.ocr_original_identifier else body.identifier_value
   if source_identifier not in identifier_source['excerpt']:raise HTTPException(422,'证件编号或 OCR 原值必须出现在原文中')
  if body.manual_ocr_correction and not body.ocr_original_name and not body.ocr_original_identifier:raise HTTPException(422,'校正缺少 OCR 原值')
  if body.kind=='member':
   role_source_id=body.field_sources.get('role',body.source_id)
   if not verify_id(case_id,role_source_id,{}):raise HTTPException(422,'角色来源无效')
   with db() as c:role_source=c.execute('SELECT m.bidder_id,m.role,e.excerpt FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(role_source_id,case_id)).fetchone()
   if not role_source or role_source['bidder_id']!=body.bidder_id or role_source['role'] not in ('bid','quote'):raise HTTPException(422,'角色来源不属于该投标人')
   labels={'project_manager':('项目经理',),'project_lead':('项目负责人',),'technical_lead':('技术负责人',),'safety_officer':('安全员',),'construction_officer':('施工员',),'quality_officer':('质量员',),'other_labeled':(body.original_role,)}[body.role]
   if not any(label and label in role_source['excerpt'] for label in labels):raise HTTPException(422,'角色标签没有原文支持')
   if body.original_role and body.original_role not in role_source['excerpt']:raise HTTPException(422,'原岗位名称没有原文支持')
  if body.kind=='handler' and body.principal and body.authorization_scope:
   for field in ('principal','authorization_scope','role'):
    source_id=body.field_sources.get(field,body.source_id)
    if not verify_id(case_id,source_id,{}):raise HTTPException(422,'授权字段来源无效')
    with db() as c:field_source=c.execute('SELECT e.excerpt,m.bidder_id,m.role FROM evidence_records e JOIN document_metadata m ON e.file_id=m.file_id WHERE e.id=? AND e.case_id=?',(source_id,case_id)).fetchone()
    if not field_source or field_source['bidder_id']!=body.bidder_id or field_source['role'] not in ('bid','quote'):raise HTTPException(422,'授权字段来源不属于该投标人')
    terms={'role':('授权代理人','委托代理人','被授权人','办理人','经办人','受托单位','受托机构'),'principal':(body.principal,),'authorization_scope':(body.authorization_scope,)}[field]
    if not any(term and term in field_source['excerpt'] for term in terms):raise HTTPException(422,'授权字段没有原文支持')
    if field=='role' and body.original_role and body.original_role not in field_source['excerpt']:raise HTTPException(422,'原岗位名称没有原文支持')

  for source_id in set(body.field_sources.values()):
   if not verify_id(case_id,source_id,{}):raise HTTPException(422,'字段原文来源无效')
   with db() as c:
    binding=c.execute('SELECT m.bidder_id,m.role FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(source_id,case_id)).fetchone()
    bound_lot=c.execute('SELECT l.lot_id FROM s8_document_lots l JOIN evidence_records e ON e.file_id=l.file_id WHERE l.case_id=? AND e.id=? ORDER BY l.id DESC LIMIT 1',(case_id,source_id)).fetchone()
   if not binding or binding['bidder_id']!=body.bidder_id or binding['role'] not in ('bid','quote'):raise HTTPException(422,'字段原文不属于该投标人')
   if bound_lot and bound_lot['lot_id']!=body.lot_id:raise HTTPException(422,'字段原文标段不一致')
 elif body.verification_status=='confirmed':
  raise HTTPException(422,'未接入平台的记录不能声称已核验')
 payload=body.model_dump();encoded=json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':'))
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  if body.source_type=='platform_event' and not c.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=? AND source_system=?',(case_id,body.lot_id,body.bidder_id,body.source_system)).fetchone():raise HTTPException(400,'投标人未在该来源的项目及标段登记')
  old=c.execute('SELECT id,case_id,record_json FROM s8_records WHERE source_system=? AND external_id=?',(body.source_system,body.external_id)).fetchone()
  if old:
   if old['case_id']!=case_id or old['record_json']!=encoded:raise HTTPException(409,'来源编号冲突')
   return {'id':old['id'],'replayed':True}
  if body.supersedes_id:
   prior=c.execute('SELECT case_id,lot_id,bidder_id,kind FROM s8_records WHERE id=?',(body.supersedes_id,)).fetchone()
   if not prior or tuple(prior)!=(case_id,body.lot_id,body.bidder_id,body.kind):raise HTTPException(422,'更正来源不匹配')
   if c.execute("SELECT 1 FROM s8_records WHERE json_extract(record_json,'$.supersedes_id')=?",(body.supersedes_id,)).fetchone():raise HTTPException(409,'记录已有更正')
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision'];ident=uuid.uuid4().hex
  c.execute('INSERT INTO s8_records(id,case_id,lot_id,bidder_id,source_system,external_id,kind,revision,record_json) VALUES(?,?,?,?,?,?,?,?,?)',(ident,case_id,body.lot_id,body.bidder_id,body.source_system,body.external_id,body.kind,rev,encoded))
 return {'id':ident,'revision':rev,'replayed':False}

@router.get('/api/cases/{case_id}/s8-records')
def list_s8_records(case_id:str,lot_id:str='',bidder_id:str='',limit:int=100,offset:int=0,current_only:bool=False):
 if offset<0 or not 1<=limit<=100:raise HTTPException(422,'单次最多100条')
 with db() as c:
  if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():raise HTTPException(404,'项目不存在')
  rows=c.execute('''SELECT s.id,s.revision,s.record_json,s.created_at FROM s8_records s WHERE s.case_id=? AND (?='' OR s.lot_id=?) AND (?='' OR s.bidder_id=?) AND (?=0 OR NOT EXISTS (SELECT 1 FROM s8_records n WHERE n.case_id=s.case_id AND json_extract(n.record_json,'$.supersedes_id')=s.id)) ORDER BY s.revision LIMIT ? OFFSET ?''',(case_id,lot_id,lot_id,bidder_id,bidder_id,int(current_only),limit+1,offset)).fetchall()
 result=[]
 for row in rows[:limit]:
  item=json.loads(row['record_json']);item.pop('identifier_value',None);item.pop('ocr_original_identifier',None);result.append({'id':row['id'],'revision':row['revision'],'created_at':row['created_at'],**item})
 return {'records':result,'limit':limit,'offset':offset,'has_more':len(rows)>limit,'notice':'号码不在列表中返回；平台记录待核验'}

@router.get('/api/cases/{case_id}/s8-person-sources')
def person_sources(case_id:str,file_id:str,offset:int=0,limit:int=30,search:str=Query(default='',max_length=100)):
 """Source picker for manual corrections; identities and ownership stay server-checked."""
 if offset<0 or not 1<=limit<=100:raise HTTPException(422,'分页范围无效')
 from backend.tools.service import load_case
 from backend.agent.graph import verify_id
 from backend.ingestion.lot_scope import project_scope
 with db() as c:
  row=c.execute('SELECT m.role,m.bidder_id FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? AND f.id=?',(case_id,file_id)).fetchone()
  if not row or row['role'] not in ('bid','quote') or not row['bidder_id']:raise HTTPException(404,'未找到本项目已绑定投标人的材料')
  scope=project_scope(c,case_id)
 _,docs=load_case(case_id,[file_id])
 doc=docs[0]
 if doc.get('parse_limit_exceeded'):raise HTTPException(422,'材料超出核对范围，请拆分材料后再核对')
 sources=[{'id':b['source'],'text':b['text'],'location':b['location']} for b in doc['blocks']]
 sources += [{'id':v['source'],'text':str(v.get('raw','')),'location':{k:v.get(k) for k in ('sheet','row','address')},'quality_flags':v.get('quality_flags',[])} for v in doc['cells']]
 sources=[s for s in sources if s['text'].strip() and (not search or search.casefold() in s['text'].casefold())]
 page=sources[offset:offset+limit];hashes={}
 if any(not verify_id(case_id,s['id'],hashes) for s in page):raise HTTPException(409,'原件或来源已变化，请重新导入后核对')
 for s in page:
  s['truncated']=len(s['text'])>5000;s['text']=s['text'][:5000]
 lot=doc.get('lot_id') or (scope['lot_id'] if scope['mode']=='single' else '')
 return {'sources':page,'offset':offset,'has_more':offset+limit<len(sources),'file_id':file_id,'file_name':doc['name'],'bidder_id':doc['bidder_id'],'lot_id':lot,'scope_mode':scope['mode']}


class DocumentLot(BaseModel):
 file_id:str=Field(min_length=1,max_length=100)
 lot_id:str=Field(min_length=1,max_length=100)

@router.post('/api/cases/{case_id}/s8-document-lots')
def bind_document_lot(case_id:str,body:DocumentLot):
 from backend.demo.service import guard as guard_demo
 guard_demo(case_id)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  doc=c.execute("SELECT m.role FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? AND f.id=?",(case_id,body.file_id)).fetchone()
  if not doc or doc['role'] not in ('bid','quote'):raise HTTPException(422,'请先绑定本项目投标人材料')
  old=c.execute('SELECT lot_id FROM s8_document_lots WHERE case_id=? AND file_id=? ORDER BY id DESC LIMIT 1',(case_id,body.file_id)).fetchone()
  if old and old['lot_id']==body.lot_id:return {'replayed':True}
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
  c.execute('INSERT INTO s8_document_lots(case_id,file_id,lot_id,revision) VALUES(?,?,?,?)',(case_id,body.file_id,body.lot_id,rev))
 return {'replayed':False,'revision':rev}
