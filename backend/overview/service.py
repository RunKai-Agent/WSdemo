import hashlib,json,math,re
from datetime import datetime,timezone
from collections import Counter
from backend.db import db,database
from collections import OrderedDict
_file_checks=OrderedDict()
from backend.api.p3 import latest_screen
from backend.api.reviews import case_findings

class Changed(ValueError):pass
STATE={'queued':'正在等待初筛','running':'正在进行规则初筛','paused':'初筛已暂停','cancelled':'初筛已取消','failed':'本次初筛未完成','completed':'规则初筛已完成','none':'尚未进行规则初筛'}
REVIEW={'pending':'待复核','confirmed':'确认线索','excluded':'排除线索','needs_more':'需要补充','stale':'旧版本待核实'}
ROLE={'bid':'投标文件','quote':'报价材料','tender_template':'招标模板','supplement':'补充材料','history':'历史记录','unconfirmed':'未确认用途'}

def stamp(case_id):
 with db() as c:
  row=c.execute('SELECT revision FROM case_revisions WHERE case_id=? AND NOT EXISTS(SELECT 1 FROM deleted_cases WHERE case_id=?)',(case_id,case_id)).fetchone()
  if not row:raise LookupError('项目不存在')
  screen=c.execute('SELECT id FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  review=c.execute('SELECT MAX(r.rowid) FROM finding_reviews r JOIN case_finding_versions v ON v.id=r.version_id WHERE v.case_id=?',(case_id,)).fetchone()[0]
  overlay=c.execute('SELECT MAX(id) FROM investigation_assessment_history WHERE case_id=?',(case_id,)).fetchone()[0]
  from backend.s9.jobs import rules_key
  from backend.material_analysis.store import publication_stamp
  extra,extra_review=publication_stamp(c,case_id)
  review=max(review or 0,extra_review)
  return (row[0],screen[0] if screen else '',review,overlay,rules_key(),extra)

def invalid_files(files):
 bad=[]
 for f in files:
  if not re.fullmatch(r'[a-f0-9]{12}',f['id']):bad.append(f['id']);continue
  path=database.DATA_DIR/f['id']
  try:
   stat=path.stat();key=(str(path),f['sha'],stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
   if path.is_symlink() or not path.is_file():raise OSError()
   valid=_file_checks.get(key)
   if valid is None:
    with path.open('rb') as stream:valid=hashlib.file_digest(stream,'sha256').hexdigest()==f['sha']
    _file_checks[key]=valid
    while len(_file_checks)>256:_file_checks.popitem(last=False)
   if not valid:bad.append(f['id'])
  except OSError:bad.append(f['id'])
 return bad

def public_time(value):
 try:
  date=datetime.fromisoformat(str(value).replace('Z','+00:00'));return (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).isoformat()
 except (ValueError,TypeError):return None

def read(case_id):
 for _ in range(2):
  before=stamp(case_id);latest=latest_screen(case_id);findings=case_findings(case_id)['findings']
  with db() as c:
   from backend.material_analysis.jobs import enabled
   if enabled() and c.execute("SELECT 1 FROM sqlite_master WHERE name='material_publications'").fetchone():
    from backend.material_analysis.store import current,version_item
    for publication in current(case_id):
     row=c.execute('SELECT * FROM material_publications WHERE id=?',(publication['id'],)).fetchone();item=version_item(row,c);item['stale']=publication['stale'];findings.append(item)
   files=[dict(r) for r in c.execute('SELECT f.id,f.name,f.sha,m.role,m.bidder_id FROM files f LEFT JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? ORDER BY f.id',(case_id,))]
   evidence_files={r['id']:r['file_id'] for r in c.execute('SELECT id,file_id FROM evidence_records WHERE case_id=?',(case_id,))}
   case=dict(c.execute('SELECT name,created FROM cases WHERE id=?',(case_id,)).fetchone())
   job=c.execute('SELECT status,completed_batches,total_batches FROM s9_jobs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
   time=c.execute('SELECT created_at FROM screen_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
   demo=False;origins={};demo_busy=False
   if c.execute("SELECT 1 FROM sqlite_master WHERE name='user_demo_cases'").fetchone():demo=bool(c.execute('SELECT 1 FROM user_demo_cases WHERE case_id=?',(case_id,)).fetchone())
   if demo:
    origins={r['file_id']:r['origin'] for r in c.execute('SELECT file_id,origin FROM user_demo_materials WHERE case_id=?',(case_id,))}
    demo_busy=bool(c.execute("SELECT 1 FROM user_demo_jobs WHERE case_id=? AND status IN ('queued','importing','screening')",(case_id,)).fetchone())
  if before==stamp(case_id):
   token=hashlib.sha256(json.dumps(before).encode()).hexdigest()
   return {'stamp':before,'token':token,'latest':latest,'result':latest.get('result') or {},'files':files,'invalid_files':invalid_files(files),'evidence_files':evidence_files,'findings':findings,'job':dict(job) if job else None,'created_at':public_time(time[0]) if time else None,'case':case,'is_demo':demo,'demo_busy':demo_busy,'origins':origins}
 raise Changed('材料或复核记录正在更新，请刷新后查看。')

def safe_summary(value):
 text=str(value or '')
 if re.search(r'\b(?:undefined|null|NaN|Traceback|request_key|case_id|file_id|evidence_id|needs_input)\b|[\{\}]|/(?:Users|opt|root)/|sk-',text):return '请到调查工作台查看待处理事项。'
 return text[:300]

def group_ref(g):return hashlib.sha256(json.dumps([g.get('tool'),g.get('inputs')],sort_keys=True).encode()).hexdigest()[:24]
def number(v):
 if v is None or isinstance(v,bool):return None
 try:n=float(v)
 except (ValueError,TypeError):return None
 return n if math.isfinite(n) else None

def parties(g,files):
 result=[];saved=g.get('contract',{}).get('parties',[])
 for side in ('a','b'):
  p=next((p for p in saved if p.get('side')==side),{})
  f=files.get(g.get('inputs',{}).get(side),{})
  result.append({'name':p.get('bidder') or f.get('bidder_id') or '投标人未确认','file':p.get('file_name') or f.get('name') or '材料未确认','lot':'项目整体范围' if p.get('lot_id')=='__whole_project__' else p.get('lot_label') or p.get('lot_id') or '标段未确认'})
 return result

def decimal_text(v):return str(v) if number(v) is not None else None

def quote_rows(g,offset,limit):
 rows=g.get('metrics',{}).get('items') or [];out=[]
 for r in rows[offset:offset+limit]:
  # Only already validated aligned entries; never infer amounts from summaries.
  out.append({'name':' / '.join(str(v) for v in r.get('key',[]) if v is not None),'a':decimal_text(r.get('a_amount')),'b':decimal_text(r.get('b_amount')),'ratio':decimal_text(r.get('ratio')),'difference':decimal_text(r.get('difference')),'unit':str(r.get('unit') or (r.get('key') or ['','',''])[2] if len(r.get('key') or [])>2 else r.get('unit') or ''),'currency':str(r.get('currency') or ''),'basis':{'unit_price':'单价','line_total':'合价'}.get(r.get('price_basis'),'报价口径待核对'),'a_source':r.get('a_source'),'b_source':r.get('b_source')})
 return {'items':out,'total':len(rows),'offset':offset,'has_more':offset+limit<len(rows),'available':isinstance(g.get('metrics',{}).get('items'),list)}

def overview(case_id,offset=0,limit=5):
 data=read(case_id);result=data['result'];p=result.get('presentation') or {};filemap={f['id']:f for f in data['files']}
 state=(data['job'] or {}).get('status') or ('completed' if result else 'none')
 if state not in STATE:state='failed'
 from backend.material_analysis.jobs import enabled
 extra_count=0
 if enabled():
  from backend.api.material_analysis import view
  extra_view=view(case_id);extra_count=extra_view['extended_count']
 if stamp(case_id)!=data['stamp']:raise Changed('核查结果正在更新，请刷新后查看。')
 stale=bool(data['latest']['stale']);counts={k:int(p[k+'_count']) if result and p.get(k+'_count') is not None else None for k in ('issue','clue','gap','general')}
 reviews=Counter()
 for f in data['findings']:
  key='stale' if f['stale'] else (f['reviews'][-1]['decision'] if f['reviews'] else 'pending')
  reviews[REVIEW.get(key,'待复核')]+=1
 tasks=[]
 for t in p.get('tasks',[]):
  tasks.append({'title':safe_summary(t.get('summary')),'person_task_ref':t.get('id') if t.get('action')=='personnel' and t.get('source_id') else None,'action':'investigation' if t.get('action') in ('retry','personnel') else 'documents','file_id':(t.get('file_ids') or [None])[0],'source_id':t.get('source_id') if t.get('source_id') in data['evidence_files'] else None})
 for clue in p.get('issues',[])+p.get('clues',[]):
  matching=[f for f in data['findings'] if not f['stale'] and (f.get('detail',{}).get('id')==clue.get('id') or (clue.get('evidence_ids') and set(f['evidence_ids'])==set(clue['evidence_ids'])))]
  tasks.append({'title':safe_summary(clue.get('summary')),'version_id':matching[0]['id'] if len(matching)==1 else None,'action':'investigation','source_id':next((eid for eid in clue.get('evidence_ids',[]) if eid in data['evidence_files']),None)})
 quotes=[];texts=[]
 for g in result.get('results',[]):
  if g.get('tool')=='analyze_quote_pattern':
   if not all(g.get('inputs',{}).get(side) in filemap for side in ('a','b')):continue
   rows=quote_rows(g,0,3)
   quotes.append({'ref':group_ref(g),'parties':parties(g,filemap),'status':'已完成比较' if g.get('status')=='ok' else '报价比较未完成','rows':rows,'excluded':g.get('metrics',{}).get('excluded_entries'),'notice':'图表仅列出已对齐的有效报价，是否异常仍需核对计价依据。'})
  elif g.get('tool')=='compare_documents':
   if not all(g.get('inputs',{}).get(side) in filemap for side in ('a','b')):continue
   sides=[]
   for side in ('a','b'):
    metrics=g.get('metrics',{}).get(side) or {};raw=number(metrics.get('raw_coverage'));net=number(metrics.get('non_template_coverage'))
    sides.append({'raw':raw if raw is not None and 0<=raw<=1 else None,'net':net if net is not None and 0<=net<=1 else None,'characters':metrics.get('effective_characters')})
   side_sources=[]
   for side in ('a','b'):
    file_id=g.get('inputs',{}).get(side);ref=None
    ref=next((eid for eid in g.get('evidence_ids',[]) if data['evidence_files'].get(eid)==file_id),None)
    side_sources.append(ref)
   texts.append({'parties':parties(g,filemap),'coverage':sides,'sources':side_sources,'notice':'比例按各自材料的有效文本计算；原始重合与剔除模板后的重合分别列出，不代表串通认定。','limited':g.get('status')!='ok' or bool(g.get('warnings')) or any((g.get('contract',{}).get('coverage',{}).get('uncovered_boundaries') or {}).values())})
 origin_labels={'anonymized_source':'脱敏原文','synthetic':'合成情节','synthetic_supplement':'合成补充模板'}
 origins=Counter(origin_labels.get(data['origins'].get(f['id']),'用户补充材料') for f in data['files']) if data['is_demo'] else {}
 roles=Counter(ROLE.get(f.get('role'),'未确认用途') for f in data['files'])
 return {'project_name':data['case']['name'],'current_revision':data['stamp'][0],'result_revision':result.get('material_revision'),'updated_at':data['created_at'],'snapshot_ref':data['token'],'state':state,'state_label':STATE[state],'stale':stale,'source_issue':bool(data['invalid_files']),'is_demo':data['is_demo'],'demo_busy':data['demo_busy'],'summary_available':bool(p),'additional_clues':extra_count,'unified_active_count':extra_view['active_count'] if enabled() else None,'unified_material_count':extra_view['material_count'] if enabled() else None,'counts':{'materials':len(data['files']),'bidders':len({f['bidder_id'] for f in data['files'] if f.get('bidder_id') and f.get('role') in ('bid','quote')}),**counts},'origins':[{'label':k,'count':v} for k,v in origins.items()],'reviews':[{'label':k,'count':v} for k,v in reviews.items()],'roles':[{'label':k,'count':v} for k,v in roles.items()],'tasks':tasks[:10],'task_total':len(tasks),'quotes':{'items':quotes[offset:offset+limit],'offset':offset,'total':len(quotes),'has_more':offset+limit<len(quotes)},'texts':{'items':texts[offset:offset+limit],'offset':offset,'total':len(texts),'has_more':offset+limit<len(texts)},'notice':'总览展示现有检查记录，待核查线索不构成串通或违法认定。'}

def rows(case_id,ref,token,offset,limit):
 data=read(case_id)
 if data['invalid_files']:raise Changed('部分原文暂不可用，请核对材料后再查看。')
 if token!=data['token']:raise Changed('结果已更新，请返回总览刷新后查看。')
 for g in data['result'].get('results',[]):
  if g.get('tool')=='analyze_quote_pattern' and group_ref(g)==ref:return quote_rows(g,offset,limit)
 raise LookupError('报价比较记录不存在')
