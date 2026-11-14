"""Comparable, explicit-context history screening; patterns remain investigation observations."""
import csv,io,datetime
VERSION='history-patterns-v1'
FIELDS={'occurred_at','project_type','region','project_id','bidder_id','bid_status','winner'}
def analyze(text):
 reader=csv.DictReader(io.StringIO(text));missing=FIELDS-set(reader.fieldnames or [])
 if missing:return {'version':VERSION,'state':'not_evaluated','missing_fields':sorted(missing),'patterns':[]}
 projects={};excluded=[]
 for n,row in enumerate(reader,2):
  if n>5001:return {'version':VERSION,'state':'partial','reason':'超过5000行','patterns':[]}
  try:
   date=datetime.datetime.fromisoformat(row['occurred_at'].replace('Z','+00:00'))
   if date.tzinfo is None or not row['project_type'].strip() or not row['region'].strip():raise ValueError()
   date=date.astimezone(datetime.timezone.utc)
   key=row['project_id'];projects.setdefault(key,[]).append((row,date,n))
  except (ValueError,KeyError,TypeError):excluded.append(n)
 groups={}
 for pid,rows in projects.items():
  context={(r['project_type'].strip(),r['region'].strip(),date) for r,date,_ in rows};bidders=[r.get('bidder_id','').strip() for r,_,_ in rows]
  winners=[r['bidder_id'].strip() for r,_,_ in rows if r.get('winner','').lower()=='true']
  if len(context)!=1 or len(winners)!=1 or len(set(bidders))!=len(bidders) or len(bidders)<2 or any(r.get('bid_status')!='valid' for r,_,_ in rows):continue
  kind,region,date=next(iter(context));groups.setdefault((kind,region,tuple(sorted(bidders))),[]).append({'project_id':pid,'date':date.isoformat(),'winner':winners[0],'source_rows':[n for _,_,n in rows]})
 patterns=[]
 for (kind,region,subjects),events in groups.items():
  events.sort(key=lambda e:(e['date'],e['project_id']));period=len(subjects);winners=[e['winner'] for e in events]
  if len(events)<max(4,2*period) or len({e['date'] for e in events})!=len(events):continue
  if set(winners[:period])==set(subjects) and all(w==winners[i%period] for i,w in enumerate(winners)):
   patterns.append({'pattern':'repeated_award_rotation','project_ids':[e['project_id'] for e in events],'subjects':list(subjects),'source_rows':sorted(n for e in events for n in e['source_rows']),'scope':{'kind':'historical_projects','project_type':kind,'region':region,'start':events[0]['date'],'end':events[-1]['date']},'cycles':len(events)//period,'interpretation':'在明确同类型、区域及相同有效参投主体的上传记录中出现重复中标顺序；需核查资格、产能、成本和其他独立事实，不认定串通'})
 return {'version':VERSION,'state':'partial' if excluded else 'completed','excluded_rows':excluded,'comparable_groups':len(groups),'patterns':patterns}
