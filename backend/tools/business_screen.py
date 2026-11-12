"""Fixed-scope deterministic business review; sources are typed IDs."""
import json, hashlib, re
from backend.db import db
from backend.tools.contracts import ToolResult
from backend.tools.participation import summarize,common_projects,UnconnectedHistory,dt

def business_screen(case_id,revision):
 with db() as c:
  scope=c.execute('SELECT * FROM business_scope WHERE case_id=?',(case_id,)).fetchone()
  if not scope:return ToolResult(status='needs_input',tool='screen_participation',material_revision=revision,warnings=['尚未设置业务核查主体与时间范围']).model_dump()
  scope=dict(scope)
  rows=c.execute('SELECT * FROM business_events WHERE case_id=? ORDER BY occurred_at,id LIMIT 10001',(case_id,)).fetchall()
  if len(rows)>10000:return ToolResult(status='partial',tool='screen_participation',material_revision=revision,warnings=['业务事件超过10000条，未执行核查']).model_dump()
  events=[{'event_id':r['id'],**json.loads(r['event_json'])} for r in rows]
  coverage=[dict(r) for r in c.execute('SELECT * FROM business_coverage WHERE case_id=? AND lot_id=? AND bidder_id=?',(case_id,scope['lot_id'],scope['bidder_id']))]
  controls=[dict(r) for r in c.execute('SELECT * FROM business_controls WHERE case_id=? AND lot_id=?',(case_id,scope['lot_id']))]
 start,end=scope['start_at'],scope['end_at']
 history=common_projects(UnconnectedHistory(),[scope['bidder_id'],scope['other_bidder_id']],start,end) if scope['other_bidder_id'] else {'status':'needs_input','reason':'历史平台未接入，需指定另一主体'}
 metrics=summarize(events,scope['bidder_id'],scope['lot_id'],end,coverage,controls,history,start,end)
 # Conservatively attach all case-scoped events and applicable controls/coverage;
 # they are supporting records for human review, not proof of collusion.
 relevant=[e for e in events if e['lot_id']==scope['lot_id'] and dt(e['occurred_at'])<=dt(end) and (e['bidder_id']==scope['bidder_id'] or e['event_type'] in ('quote_submitted','quote_revised'))]
 event_rows={r['id']:dict(r) for r in rows}
 ids=[source_id('event',event_rows[e['event_id']]) for e in relevant]+[source_id('control',x) for x in controls]+[source_id('coverage',x) for x in coverage]
 if len(ids)>200:return ToolResult(status='partial',tool='screen_participation',material_revision=revision,warnings=['业务来源超过200条，未执行核查']).model_dump()
 candidates=[];high=metrics['high_quote']
 def event_ref(ident):return source_id('event',event_rows[ident]) if ident in event_rows else None
 def refs(values):return sorted(set(v for v in values if v))
 if any(x.get('candidate') for x in high.get('checks',[])):
  sources=[event_ref(high['quote_event_id'])]
  for check in high['checks']:
   if check.get('candidate'):
    sources.extend(event_ref(x) for x in check.get('event_ids',[]))
    sources.extend(source_id('control',x) for x in controls if x['source_ref']==check.get('source_ref'))
  candidates.append({'kind':'high_quote','subject':scope['bidder_id'],'evidence_ids':refs(sources),'detail':high})
 for item in metrics['missing_documents']['requirements']:
  if item.get('overdue'):
   sources=[event_ref(item['requirement_event_id'])]+[event_ref(x) for x in item['reminder_ids']+item['submission_ids']]
   sources.extend(source_id('coverage',x) for x in coverage if x['kind']=='documents')
   candidates.append({'kind':'overdue_document','subject':scope['bidder_id'],'evidence_ids':refs(sources),'detail':item})
 if metrics['withdrawals'].get('count'):
  sources=[event_ref(x) for x in metrics['withdrawals']['event_ids']]+[source_id('coverage',x) for x in metrics['withdrawals']['coverage']]
  candidates.append({'kind':'withdrawals','subject':scope['bidder_id'],'evidence_ids':refs(sources),'detail':metrics['withdrawals']})
 return ToolResult(status='ok' if candidates else 'partial',tool='screen_participation',material_revision=revision,inputs={'scope':scope},metrics=metrics,evidence_ids=ids,findings_candidates=candidates,coverage={'start':start,'end':end},warnings=['历史平台尚未接入，无法判断是否共同参投。仅凭这些业务记录无法认定串通。']).model_dump()

def source_id(kind,row):
 digest=hashlib.sha256(json.dumps(dict(row),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 return f"business:{kind}:{row['id']}:{digest}"

def read_business_source(case_id,eid):
 parts=eid.split(':')
 if len(parts)!=4 or parts[0]!='business' or parts[1] not in ('event','control','coverage') or not re.fullmatch(r'[0-9a-f]{64}',parts[3]):return None
 table={'event':'business_events','control':'business_controls','coverage':'business_coverage'}[parts[1]]
 with db() as c: row=c.execute(f'SELECT * FROM {table} WHERE case_id=? AND id=?',(case_id,parts[2])).fetchone()
 if not row or source_id(parts[1],dict(row))!=eid:return None
 data=dict(row)
 if parts[1]=='event':data['event']=json.loads(data.pop('event_json'))
 return {'id':eid,'source_type':'business_'+parts[1],'data':data}
