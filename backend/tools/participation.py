"""Deterministic S1 facts. No model or external data access."""
from datetime import datetime, timezone
import os
from decimal import Decimal
from statistics import median
from typing import Protocol

THRESHOLD = Decimal(os.environ.get('BIAOZHENG_HIGH_QUOTE_THRESHOLD', '0.10'))
if not THRESHOLD.is_finite() or THRESHOLD < 0 or THRESHOLD > 10:
    raise ValueError('BIAOZHENG_HIGH_QUOTE_THRESHOLD 必须介于 0 和 10')

def dt(value):
    d=datetime.fromisoformat(value.replace('Z','+00:00'))
    if d.tzinfo is None or d.utcoffset() is None: raise ValueError('时区缺失')
    return d.astimezone(timezone.utc)

class HistoryAdapter(Protocol):
    def query(self, bidder_ids: list[str], start: str, end: str, kind: str) -> dict: ...

class UnconnectedHistory:
    def query(self, bidder_ids, start, end, kind):
        return {'status':'needs_input','reason':'历史记录未接入','records':[], 'coverage':None}

class SyntheticHistory:
    def __init__(self, records, coverage):
        self.records=records; self.coverage=coverage
    def query(self, bidder_ids, start, end, kind):
        if not self.coverage.get('complete') or dt(self.coverage['start'])>dt(start) or dt(self.coverage['end'])<dt(end):
            return {'status':'needs_input','reason':'历史覆盖不足','records':[],'coverage':self.coverage}
        items=[x for x in self.records if x['bidder_id'] in bidder_ids and x['kind']==kind and dt(start)<=dt(x['occurred_at'])<dt(end)]
        return {'status':'ok','records':items,'coverage':self.coverage}

def common_projects(adapter, bidder_ids, start, end):
    if len(set(bidder_ids)) != 2:
        return {'status':'needs_input','reason':'需两个不同稳定主体ID'}
    result=adapter.query(bidder_ids,start,end,'participation')
    if result['status']!='ok': return result
    groups={}
    for r in result['records']:
        if not all(r.get(k) for k in ('project_id','lot_id','bidder_id','source_ref')): return {'status':'needs_input','reason':'历史记录缺字段'}
        key=(r['project_id'],r['lot_id']); group=groups.setdefault(key,{})
        group.setdefault(r['bidder_id'],[]).append(r['source_ref'])
    projects=[{'project_id':p,'lot_id':l,'sources':group} for (p,l),group in sorted(groups.items()) if all(b in group for b in bidder_ids)]
    return {'status':'ok','count':len(projects),'projects':projects,'coverage':result['coverage']}

def summarize(events, bidder, lot, at, coverages, controls, history, start, end):
    when=dt(at)
    # All historical snapshots are evaluated as of the requested time, not after it.
    visible=[e for e in events if dt(e['occurred_at'])<=when]
    superseded={e['supersedes_event_id'] for e in visible if e.get('supersedes_event_id')}
    active=[e for e in visible if e['event_id'] not in superseded]
    active.sort(key=lambda e:(dt(e['occurred_at']),e['event_id']))
    subject=[e for e in active if e['bidder_id']==bidder and e['lot_id']==lot]
    cov=lambda kind, source, since: any(c['kind']==kind and c['source_system']==source and dt(c['start'])<=since and dt(c['end'])>=when for c in coverages)
    quotes=[e for e in subject if e['event_type'] in ('quote_submitted','quote_revised')]
    high={'status':'needs_input','history':quotes,'reason':'缺少报价或可比基准'}
    if quotes:
        q=quotes[-1]; p=q['payload']; amount=Decimal(str(p['amount'])); checks=[]
        comparable=lambda x: all(x.get(k)==p.get(k) for k in ('currency','tax_basis','price_basis'))
        for c in controls:
            if c['lot_id']==lot and comparable(c):
                base=Decimal(c['amount']); delta=(amount-base)/base
                checks.append({'basis':'control','baseline':str(base),'deviation':str(delta),'candidate':delta>=THRESHOLD,'source_ref':c['source_ref'],'sample_size':1})
        latest={}
        for e in active:
            if e['lot_id']==lot and e['bidder_id']!=bidder and e['event_type'] in ('quote_submitted','quote_revised'):
                latest[e['bidder_id']]=e
        peers=[e for e in latest.values() if e['payload'].get('bid_status')=='valid' and comparable(e['payload'])]
        if len(peers)>=2:
            base=median([Decimal(str(e['payload']['amount'])) for e in peers]); delta=(amount-base)/base
            checks.append({'basis':'peers','baseline':str(base),'deviation':str(delta),'candidate':delta>=THRESHOLD,'event_ids':[e['event_id'] for e in peers],'sample_size':len(peers)})
        if checks: high={'status':'ok','quote_event_id':q['event_id'],'history':quotes,'checks':checks,'threshold':str(THRESHOLD),'warning':'演示阈值，不代表陪标认定'}
    missing=[]
    for req in (e for e in subject if e['event_type']=='document_required'):
        rid=req['payload']['requirement_id']; relevant=[e for e in subject if e['payload'].get('requirement_id')==rid and e['source_system']==req['source_system']]
        if any(e['event_type']=='document_requirement_cancelled' for e in relevant):
            missing.append({'requirement_id':rid,'status':'ok','cancelled':True,'requirement_event_id':req['event_id']}); continue
        changes=[e for e in relevant if e['event_type']=='document_deadline_changed']
        deadline=dt(changes[-1]['payload']['deadline'] if changes else req['payload']['deadline'])
        reminders=[e for e in relevant if e['event_type']=='document_reminded' and dt(req['occurred_at'])<=dt(e['occurred_at'])<=deadline]
        submissions=[e for e in relevant if e['event_type']=='document_submitted' and dt(e['occurred_at'])>=dt(req['occurred_at'])]
        covered=cov('documents',req['source_system'],dt(req['occurred_at']))
        row={'requirement_id':rid,'requirement_event_id':req['event_id'],'deadline':deadline.isoformat(),'reminder_ids':[e['event_id'] for e in reminders],'submission_ids':[e['event_id'] for e in submissions],'coverage_complete':covered}
        if not covered: row.update(status='needs_input',overdue=None,currently_missing=None)
        else: row.update(status='ok',overdue=bool(reminders) and when>deadline and not any(dt(e['occurred_at'])<=deadline for e in submissions),currently_missing=not bool(submissions))
        missing.append(row)
    sources={e['source_system'] for e in subject if e['event_type'].startswith('presentation_')}
    # A complete range must be explicitly asserted even if there are no events.
    pcover=[c for c in coverages if c['kind']=='presentations' and dt(c['start'])<=dt(start) and dt(c['end'])>=dt(end)]
    complete=bool(pcover) and all(any(c['source_system']==s for c in pcover) for s in sources)
    sessions={}
    for e in subject:
        if e['event_type'] in ('presentation_withdrawn','presentation_cancelled','presentation_attended','presentation_absent') and dt(start)<=dt(e['occurred_at'])<dt(end): sessions[(e['source_system'],e['payload']['session_id'])]=e
    withdrawn={key:e for key,e in sessions.items() if e['event_type']=='presentation_withdrawn'}
    return {'high_quote':high,'common_projects':history,'missing_documents':{'status':'ok' if missing and all(x['status']=='ok' for x in missing) else 'needs_input','requirements':missing},'withdrawals':{'status':'ok' if complete else 'needs_input','count':len(withdrawn) if complete else None,'event_ids':[e['event_id'] for e in withdrawn.values()],'coverage':pcover},'notice':'仅供人工复核，不构成陪标或串标认定'}
