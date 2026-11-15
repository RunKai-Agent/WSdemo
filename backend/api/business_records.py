"""Append-only platform event ingestion for the S1 integration boundary."""
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from decimal import Decimal, InvalidOperation
from backend.db import db

router = APIRouter()

class BusinessEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_system: str = Field(min_length=1, max_length=100)
    external_event_id: str = Field(min_length=1, max_length=200)
    case_id: str = Field(min_length=1, max_length=100)
    lot_id: str = Field(min_length=1, max_length=100)
    bidder_id: str = Field(min_length=1, max_length=100)
    event_type: Literal['quote_submitted','quote_revised','document_required','document_reminded','document_submitted','document_deadline_changed','document_requirement_cancelled','presentation_scheduled','presentation_withdrawn','presentation_attended','presentation_cancelled','presentation_absent']
    occurred_at: datetime
    payload: dict[str, Any]
    source_ref: str = Field(min_length=1, max_length=500)
    schema_version: Literal[1] = 1
    supersedes_event_id: str | None = None

    @model_validator(mode='after')
    def validate_payload(self):
        def required(name):
            value = self.payload.get(name)
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError(f'payload 缺少或无效: {name}')
            return value
        if self.event_type in ('quote_submitted', 'quote_revised'):
            for field in ('currency','tax_basis','price_basis'): required(field)
            try:
                amount = Decimal(str(self.payload.get('amount', '')))
                if not amount.is_finite() or amount <= 0 or amount.adjusted() > 18: raise ValueError()
            except (InvalidOperation, ValueError):
                raise ValueError('报价金额必须为有效正数')
        if self.event_type.startswith('document_'):
            required('requirement_id')
            if self.event_type == 'document_required': required('document_type')
            if self.event_type in ('document_required','document_deadline_changed'):
                try:
                    deadline = datetime.fromisoformat(required('deadline').replace('Z','+00:00'))
                    if deadline.tzinfo is None or deadline.utcoffset() is None: raise ValueError()
                except ValueError: raise ValueError('截止时间必须是带时区的 ISO 时间')
        if self.event_type.startswith('presentation_'): required('session_id')
        return self

    @field_validator('occurred_at')
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('时间必须包含时区')
        return value.astimezone(timezone.utc)

    @field_validator('source_system','external_event_id','case_id','lot_id','bidder_id','source_ref')
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value: raise ValueError('字段不能为空')
        return value

@router.post('/api/cases/{case_id}/business-events')
def create_business_event(case_id: str, event: BusinessEvent):
    if event.case_id != case_id:
        raise HTTPException(400, '事件与项目不匹配')
    encoded = event.model_dump(mode='json')
    canonical = json.dumps(encoded, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    if len(canonical.encode()) > 65536:
        raise HTTPException(413, '事件内容超过 64 KB')
    with db() as conn:
        if not conn.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():
            raise HTTPException(404, '项目不存在')
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=? AND source_system=?',(case_id,event.lot_id,event.bidder_id,event.source_system)).fetchone():
            raise HTTPException(400, '投标人未在本项目、标段和来源中登记')
        old = conn.execute('SELECT id, case_id, event_json, received_at FROM business_events WHERE source_system=? AND external_event_id=?',(event.source_system,event.external_event_id)).fetchone()
        if old:
            if old['case_id'] != case_id or old['event_json'] != canonical:
                raise HTTPException(409, '事件来源编号已用于不同内容')
            return {'event_id':old['id'], 'received_at':old['received_at'], 'replayed':True}
        if event.supersedes_event_id:
            prior = conn.execute('SELECT case_id,bidder_id,lot_id,event_type FROM business_events WHERE id=?',(event.supersedes_event_id,)).fetchone()
            if not prior or (prior['case_id'],prior['bidder_id'],prior['lot_id'],prior['event_type']) != (case_id,event.bidder_id,event.lot_id,event.event_type):
                raise HTTPException(400, '被更正事件不存在或身份不一致')
            if conn.execute('SELECT 1 FROM business_events WHERE supersedes_event_id=?',(event.supersedes_event_id,)).fetchone():
                raise HTTPException(409, '该事件已有更正')
        event_id=uuid.uuid4().hex
        received_at=datetime.now(timezone.utc).isoformat()
        conn.execute('INSERT INTO business_events(id,case_id,source_system,external_event_id,bidder_id,lot_id,event_type,occurred_at,received_at,supersedes_event_id,event_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(event_id,case_id,event.source_system,event.external_event_id,event.bidder_id,event.lot_id,event.event_type,event.occurred_at.isoformat(),received_at,event.supersedes_event_id,canonical))
        bump(conn,case_id)
    return {'event_id':event_id,'received_at':received_at,'replayed':False}

@router.get('/api/cases/{case_id}/business-events')
def list_business_events(case_id: str, bidder_id: str | None = None, event_type: str | None = None, start: datetime | None = None, end: datetime | None = None, limit: int = Query(50,ge=1,le=100), offset: int = Query(0,ge=0,le=100000)):
    conditions=['case_id=?']; args: list[Any]=[case_id]
    for field,value in [('bidder_id',bidder_id),('event_type',event_type)]:
        if value is not None: conditions.append(field+'=?'); args.append(value)
    for op,value in [('>=',start),('<',end)]:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None: raise HTTPException(400,'时间必须包含时区')
            conditions.append('occurred_at'+op+'?'); args.append(value.astimezone(timezone.utc).isoformat())
    if start and end and start>=end: raise HTTPException(400,'时间范围无效')
    with db() as conn:
        if not conn.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone(): raise HTTPException(404,'项目不存在')
        rows=conn.execute('SELECT id,received_at,event_json FROM business_events WHERE '+' AND '.join(conditions)+' ORDER BY occurred_at,id LIMIT ? OFFSET ?',(*args,limit+1,offset)).fetchall()
        revision=conn.execute('SELECT revision FROM business_event_revisions WHERE case_id=?',(case_id,)).fetchone()
    items=[{'event_id':r['id'],'received_at':r['received_at'],**json.loads(r['event_json'])} for r in rows[:limit]]
    return {'items':items,'offset':offset,'limit':limit,'has_more':len(rows)>limit,'event_revision':revision['revision'] if revision else 0}

class BidderRegistration(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    lot_id: str=Field(min_length=1,max_length=100)
    bidder_id: str=Field(min_length=1,max_length=100)
    source_system: str=Field(min_length=1,max_length=100)

class Coverage(BidderRegistration):
    kind: Literal['documents','presentations']
    start: datetime
    end: datetime
    source_ref: str=Field(min_length=1,max_length=500)
    @model_validator(mode='after')
    def valid_range(self):
        if not self.start.tzinfo or not self.end.tzinfo or self.start>=self.end: raise ValueError('覆盖范围必须是带时区的有效区间')
        return self

class Control(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    lot_id: str=Field(min_length=1,max_length=100)
    amount: Decimal=Field(gt=0,allow_inf_nan=False,max_digits=20,decimal_places=4)
    currency: str=Field(min_length=1,max_length=100)
    tax_basis: str=Field(min_length=1,max_length=100)
    price_basis: str=Field(min_length=1,max_length=100)
    source_ref: str=Field(min_length=1,max_length=500)

def case_required(conn,case_id):
    if not conn.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone(): raise HTTPException(404,'项目不存在')

def bump(conn,case_id):
    conn.execute('INSERT INTO business_event_revisions(case_id,revision) VALUES(?,1) ON CONFLICT(case_id) DO UPDATE SET revision=revision+1',(case_id,))
    conn.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))

@router.get('/api/cases/{case_id}/business-bidders')
def list_registered_bidders(case_id: str, limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0), lot_id: str | None = Query(None, max_length=100)):
    with db() as conn:
        case_required(conn, case_id)
        where = 'case_id=?'
        params = [case_id]
        if lot_id is not None:
            where += ' AND lot_id=?'
            params.append(lot_id)
        rows = conn.execute(f'SELECT DISTINCT lot_id,bidder_id FROM business_bidders WHERE {where} ORDER BY lot_id,bidder_id LIMIT ? OFFSET ?', (*params, limit+1, offset)).fetchall()
    return {'bidders': [dict(row) for row in rows[:limit]], 'has_more': len(rows)>limit}

@router.post('/api/cases/{case_id}/business-bidders')
def register_bidder(case_id: str, item: BidderRegistration):
    with db() as conn:
        case_required(conn,case_id)
        inserted=conn.execute('INSERT OR IGNORE INTO business_bidders VALUES(?,?,?,?)',(case_id,item.lot_id,item.bidder_id,item.source_system))
        if inserted.rowcount:conn.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
    return {'registered':True, **item.model_dump()}

@router.post('/api/cases/{case_id}/business-coverage')
def add_coverage(case_id: str, item: Coverage):
    with db() as conn:
        case_required(conn,case_id)
        if not conn.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=? AND source_system=?',(case_id,item.lot_id,item.bidder_id,item.source_system)).fetchone(): raise HTTPException(400,'主体未登记')
        id=uuid.uuid4().hex
        conn.execute('INSERT INTO business_coverage VALUES(?,?,?,?,?,?,?,?,?)',(id,case_id,item.lot_id,item.bidder_id,item.source_system,item.kind,item.start.astimezone(timezone.utc).isoformat(),item.end.astimezone(timezone.utc).isoformat(),item.source_ref))
        bump(conn,case_id)
    return {'coverage_id':id}

@router.post('/api/cases/{case_id}/business-controls')
def add_control(case_id: str, item: Control):
    with db() as conn:
        case_required(conn,case_id); id=uuid.uuid4().hex
        conn.execute('INSERT INTO business_controls VALUES(?,?,?,?,?,?,?,?)',(id,case_id,item.lot_id,str(item.amount),item.currency,item.tax_basis,item.price_basis,item.source_ref));bump(conn,case_id)
    return {'control_id':id}

@router.get('/api/cases/{case_id}/participation-summary')
def participation_summary(case_id: str, bidder_id: str, lot_id: str, start: datetime, end: datetime, at: datetime, other_bidder_id: str | None = None, history_mode: Literal['unconnected','synthetic'] = 'unconnected'):
    from backend.tools.participation import summarize, common_projects, UnconnectedHistory, SyntheticHistory
    if any(x.tzinfo is None or x.utcoffset() is None for x in (start,end,at)) or start>=end or end>at:
        raise HTTPException(400,'请提供有效的带时区查询范围，结束时间不能晚于评估时间')
    with db() as conn:
        case_required(conn,case_id)
        if not conn.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=?',(case_id,lot_id,bidder_id)).fetchone(): raise HTTPException(400,'主体未在项目标段登记')
        if other_bidder_id and not conn.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=?',(case_id,lot_id,other_bidder_id)).fetchone(): raise HTTPException(400,'对方主体未在项目标段登记')
        rows=conn.execute('SELECT id,event_json FROM business_events WHERE case_id=? ORDER BY occurred_at,id LIMIT 10001',(case_id,)).fetchall()
        if len(rows)>10000: raise HTTPException(413,'事件超过单次分析上限，请缩小数据范围')
        events=[{'event_id':r['id'],**json.loads(r['event_json'])} for r in rows]
        coverage=[dict(r) for r in conn.execute('SELECT * FROM business_coverage WHERE case_id=? AND lot_id=? AND bidder_id=?',(case_id,lot_id,bidder_id))]
        controls=[dict(r) for r in conn.execute('SELECT * FROM business_controls WHERE case_id=? AND lot_id=?',(case_id,lot_id))]
        rev=conn.execute('SELECT revision FROM business_event_revisions WHERE case_id=?',(case_id,)).fetchone()
    adapter=UnconnectedHistory()
    if history_mode == 'synthetic':
        records=[{'kind':'participation','bidder_id':b,'project_id':'SYNTHETIC-P1','lot_id':'SYNTHETIC-L1','occurred_at':'2026-01-01T00:00:00Z','source_ref':'synthetic:'+b} for b in ('A','B')]
        adapter=SyntheticHistory(records,{'complete':True,'start':'2025-01-01T00:00:00Z','end':'2027-01-01T00:00:00Z','label':'合成演示数据'})
        if bidder_id not in ('A','B') or other_bidder_id not in ('A','B'):
            raise HTTPException(400,'合成历史只支持演示主体 A 与 B')
    history=common_projects(adapter,[bidder_id,other_bidder_id],start.isoformat(),end.isoformat()) if other_bidder_id else {'status':'needs_input','reason':'需指定另一投标主体及历史来源'}
    result=summarize(events,bidder_id,lot_id,at.isoformat(),coverage,controls,history,start.isoformat(),end.isoformat())
    result.update({'case_id':case_id,'lot_id':lot_id,'bidder_id':bidder_id,'event_revision':rev['revision'] if rev else 0,'range':{'start':start.isoformat(),'end':end.isoformat(),'at':at.isoformat()}})
    return result

@router.get('/api/cases/{case_id}/business-events/{event_id}')
def get_business_event(case_id: str, event_id: str):
    """Expose an event as a typed, case-scoped source, not a document excerpt."""
    with db() as conn:
        row=conn.execute('SELECT id,received_at,event_json FROM business_events WHERE case_id=? AND id=?',(case_id,event_id)).fetchone()
    if not row:raise HTTPException(404,'业务记录不存在或不属于当前项目')
    return {'source_type':'business_event','event_id':row['id'],'received_at':row['received_at'],'event':json.loads(row['event_json'])}

class InvestigationScope(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    lot_id: str=Field(min_length=1,max_length=100)
    bidder_id: str=Field(min_length=1,max_length=100)
    other_bidder_id: str | None=None
    start: datetime
    end: datetime
    @model_validator(mode='after')
    def valid_range(self):
        if not self.start.tzinfo or not self.end.tzinfo or self.start>=self.end:raise ValueError('时间范围必须带时区，且起点早于终点')
        if self.other_bidder_id and self.other_bidder_id==self.bidder_id:raise ValueError('投标人不能相同')
        return self

@router.put('/api/cases/{case_id}/business-scope')
def set_investigation_scope(case_id:str,scope:InvestigationScope):
    start=scope.start.astimezone(timezone.utc).isoformat();end=scope.end.astimezone(timezone.utc).isoformat()
    with db() as c:
        c.execute('BEGIN IMMEDIATE');case_required(c,case_id)
        for bidder in [scope.bidder_id,scope.other_bidder_id]:
            if bidder and not c.execute('SELECT 1 FROM business_bidders WHERE case_id=? AND lot_id=? AND bidder_id=?',(case_id,scope.lot_id,bidder)).fetchone():raise HTTPException(422,'投标人未在该标段登记')
        old=c.execute('SELECT lot_id,bidder_id,other_bidder_id,start_at,end_at FROM business_scope WHERE case_id=?',(case_id,)).fetchone()
        new=(scope.lot_id,scope.bidder_id,scope.other_bidder_id,start,end)
        if not old or tuple(old)!=new:
            c.execute('INSERT INTO business_scope VALUES(?,?,?,?,?,?) ON CONFLICT(case_id) DO UPDATE SET lot_id=excluded.lot_id,bidder_id=excluded.bidder_id,other_bidder_id=excluded.other_bidder_id,start_at=excluded.start_at,end_at=excluded.end_at',(case_id,*new));bump(c,case_id)
        rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
    return {'material_revision':rev,'scope':scope.model_dump(mode='json')}

@router.get('/api/cases/{case_id}/business-scope')
def get_investigation_scope(case_id:str):
    with db() as c:
        case_required(c,case_id);row=c.execute('SELECT * FROM business_scope WHERE case_id=?',(case_id,)).fetchone()
    return {'scope':dict(row) if row else None}
