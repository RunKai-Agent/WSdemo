"""Human-confirmed OCR quote rows; originals and review versions are immutable."""
import json
import uuid
from decimal import Decimal, InvalidOperation
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from backend.db import db

router=APIRouter()
FIELDS=('code','spec','unit','quantity','amount','currency','tax_basis','price_basis')

class ReviewedField(BaseModel):
 model_config=ConfigDict(extra='forbid')
 value: str=Field(max_length=200)
 evidence_id: str=Field(min_length=1,max_length=100)

class ReviewInput(BaseModel):
 model_config=ConfigDict(extra='forbid')
 row_id: str=Field(min_length=1,max_length=100)
 status: Literal['draft','confirmed']
 fields: dict[str,ReviewedField]
 method: Literal['manual_visual_review'] = 'manual_visual_review'

@router.post('/api/cases/{case_id}/files/{file_id}/ocr-quote-reviews')
def save_ocr_quote_review(case_id:str,file_id:str,body:ReviewInput):
 from backend.agent.graph import verify_id
 if any(k not in FIELDS for k in body.fields):raise HTTPException(422,'存在不支持的字段')
 if body.status=='confirmed':
  if set(body.fields)!=set(FIELDS) or any(not f.value.strip() for f in body.fields.values()):raise HTTPException(422,'确认前必须填写全部字段并关联来源')
  if body.fields['price_basis'].value not in ('unit_price','line_total'):raise HTTPException(422,'报价口径无效')
  for field in ('amount','quantity'):
   try:
    n=Decimal(body.fields[field].value)
    if not n.is_finite() or n<=0 or n.adjusted()>18:raise ValueError()
   except (InvalidOperation,ValueError):raise HTTPException(422,field+' 必须是有效正数')
 ids={f.evidence_id for f in body.fields.values()}
 hashes={}
 for eid in ids:
  if not verify_id(case_id,eid,hashes):raise HTTPException(422,'来源无效、被修改或不属于当前项目')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  doc=c.execute('SELECT f.kind,m.role FROM files f JOIN document_metadata m ON f.id=m.file_id WHERE f.id=? AND f.case_id=?',(file_id,case_id)).fetchone()
  if not doc or doc['kind'] not in ('.pdf','.png','.jpg','.jpeg') or doc['role']!='quote':raise HTTPException(422,'须选择当前项目已标注的图片或PDF报价材料')
  for eid in ids:
   row=c.execute('SELECT file_id,source_location,excerpt FROM evidence_records WHERE id=? AND case_id=?',(eid,case_id)).fetchone()
   if not row or row['file_id']!=file_id:raise HTTPException(422,'每个字段必须关联该材料的原文来源')
   loc=json.loads(row['source_location'])
   if not loc.get('page') or not loc.get('bbox'):raise HTTPException(422,'字段来源缺少可定位区域')
  values=body.model_dump();values['fields']={key:{**field.model_dump(),'ocr_raw':c.execute('SELECT excerpt FROM evidence_records WHERE id=?',(field.evidence_id,)).fetchone()['excerpt']} for key,field in body.fields.items()}
  c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision'];ident=uuid.uuid4().hex
  c.execute('INSERT INTO ocr_quote_reviews(id,case_id,file_id,row_id,revision,status,payload_json) VALUES(?,?,?,?,?,?,?)',(ident,case_id,file_id,body.row_id,rev,body.status,json.dumps(values,ensure_ascii=False)))
 return {'id':ident,'revision':rev,'status':body.status}

@router.get('/api/cases/{case_id}/files/{file_id}/ocr-quote-reviews')
def list_ocr_quote_reviews(case_id:str,file_id:str):
 with db() as c:
  if not c.execute('SELECT 1 FROM files WHERE case_id=? AND id=?',(case_id,file_id)).fetchone():raise HTTPException(404,'材料不存在')
  rows=c.execute('SELECT id,row_id,revision,status,payload_json,created_at FROM ocr_quote_reviews WHERE case_id=? AND file_id=? ORDER BY revision,id',(case_id,file_id)).fetchall()
 return {'reviews':[{**dict(r),'payload':json.loads(r['payload_json'])} for r in rows]}

@router.get('/api/cases/{case_id}/files/{file_id}/ocr-quote-sources')
def list_ocr_quote_sources(case_id:str,file_id:str):
 from backend.tools.service import load_case
 try: _,docs=load_case(case_id)
 except LookupError:raise HTTPException(404,'项目不存在')
 doc=next((d for d in docs if d['id']==file_id),None)
 if not doc or doc['role']!='quote' or doc['kind'] not in ('.pdf','.jpg','.jpeg','.png'):raise HTTPException(404,'未找到图片或PDF报价材料')
 return {'sources':[{'evidence_id':b['source'],'text':b['text'],'location':b['location']} for b in doc['blocks'] if b['location'].get('bbox') and b['location'].get('page')]}
