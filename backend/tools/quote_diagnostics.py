"""Lossless, deterministic quote alignment and exclusion diagnostics."""
from collections import Counter
from decimal import Decimal, InvalidOperation

FIELDS=('code','name','spec','unit','amount','quantity','currency','tax_basis','price_basis')
CURRENCY_ALIASES={'人民币':'CNY','RMB':'CNY','CNY':'CNY','￥':'CNY','¥':'CNY','元':'CNY'}
def _norm_field(field,val):
 s=str(val or '').strip()
 return CURRENCY_ALIASES.get(s.upper(),CURRENCY_ALIASES.get(s,s)) if field=='currency' else s

def party(doc):
 return {k:doc.get(v) for k,v in [('file_id','id'),('file_name','name'),('bidder','bidder_id'),('lot_id','lot_id'),('quote_basis','quote_basis'),('quote_basis_revision','quote_basis_revision')]}

def record(row,side,index,context):
 r={k:row.get(k,'') for k in FIELDS}
 r.update(side=side,row_id=row.get('row_id') or f'{side}:{index+1}',source=row.get('source'),field_sources=row.get('field_sources',{}),location=row.get('location'),file=row.get('file') or context or {},review_revision=row.get('review_revision'),basis_origin=row.get('basis_origin'),basis_annotation_revision=row.get('basis_annotation_revision'),missing_fields=row.get('missing_fields',[]))
 return r

def amount(value):
 try:
  n=Decimal(str(value))
 except (InvalidOperation,ValueError):return None,'invalid'
 if not n.is_finite() or n<=0:return None,'invalid'
 if n.adjusted()>18 or n.adjusted() < -8:return None,'range'
 return n,None

def diagnose(rows_a,rows_b,cfg,parties=None):
 parties=parties or {};indexes={};exclusions=[];items=[];pending=[];raw={'a':rows_a,'b':rows_b}
 def entry(key,aa,bb):
  records={s:[record(r,s,i,parties.get(s)) for i,r in values] for s,values in [('a',aa),('b',bb)]}
  e={'key':list(key),'code':key[0] if key else '', 'spec':key[1] if key else '', 'unit':key[2] if key else '', 'a_rows':records['a'],'b_rows':records['b'],'files':{s:parties.get(s) or (records[s][0]['file'] if records[s] else {}) for s in ('a','b')},'missing_sides':[s for s in ('a','b') if not records[s]],'reasons':[],'reason_details':[]}
  for s in ('a','b'):
   r=records[s][0] if records[s] else {}
   for field in ('amount','name','code','spec','unit','quantity','currency','tax_basis','price_basis','source','field_sources','review_revision'):
    e[s+'_'+field]=r.get(field)
  return e
 def reason(e,code,label,sides):
  if code not in [r['code'] for r in e['reason_details']]:
   e['reasons'].append(label);e['reason_details'].append({'code':code,'message':label,'sides':list(dict.fromkeys(sides)),'files':{s:e['files'].get(s,{}) for s in sides}})
 def exclude(e):
  e['reason']='；'.join(e['reasons']);e['reason_codes']=[r['code'] for r in e['reason_details']];e['status']='excluded';exclusions.append(e)
 for side,rows in raw.items():
  index={}
  for i,row in enumerate(rows):
   key=tuple(str(row.get(k,'') if row.get(k) is not None else '').strip() for k in ('code','spec','unit'))
   if not all(key):
    e=entry(key,[(i,row)] if side=='a' else [],[(i,row)] if side=='b' else []);reason(e,'key_missing','缺少清单编码、规格或单位',[side]);pending.append((e,[(i,row)] if side=='a' else [],[(i,row)] if side=='b' else []))
   else:index.setdefault(key,[]).append((i,row))
  indexes[side]=index
 a,b=indexes['a'],indexes['b']
 for key in sorted(a.keys()|b.keys()):
  aa,bb=a.get(key,[]),b.get(key,[]);pending.append((entry(key,aa,bb),aa,bb))
 for e,aa,bb in pending:
  duplicate=[s for s,v in [('a',aa),('b',bb)] if len(v)>1]
  if duplicate:reason(e,'duplicate_key','重复清单键，不能唯一对齐',duplicate)
  if not any(v['code']=='key_missing' for v in e['reason_details']) and (not aa or not bb):reason(e,'unmatched','另一方未匹配',e['missing_sides'])
  structural=bool(e['reasons'])
  x,y=aa[0][1] if aa else {},bb[0][1] if bb else {}
  pair=[(s,row) for s,rows in [('a',aa),('b',bb)] for _,row in rows]
  refs=[]
  for side,r in pair:
   for ref in r.get('counterevidence',[]):
    if ref not in refs:refs.append(ref)
  if refs:
   e['counterevidence']=refs;e['evidence_id']=refs[0]['evidence_id'];e['note']=refs[0]['note'];e['evidence_ids']=sorted({v['evidence_id'] for v in refs})
   reason(e,'public_basis','人工标注共同定额或公开价格依据，待复核',[s for s,r in pair if r.get('counterevidence')])
  for code,label,predicate in [('source_missing','缺少来源单元格',lambda r:not r.get('source')),('controlled_price','统一费率、统一价或暂列金额，待核验来源',lambda r:r.get('category') in ('统一费率','暂列金额','统一价')),('unverified_number','公式结果待核验或识别数字待核验',lambda r:r.get('formula_unverified') or r.get('ocr_unverified'))]:
   sides=[s for s,r in pair if predicate(r)]
   if sides:reason(e,code,label,sides)
  for field,title,valid in [('currency','币种',None),('tax_basis','税口径',None),('price_basis','报价口径',('unit_price','line_total'))]:
   missing=[s for s,r in pair if not str(r.get(field) or '').strip()]
   invalid=[s for s,r in pair if valid and r.get(field) and r[field] not in valid]
   if missing:reason(e,field+'_missing',title+('未明确' if field=='price_basis' else '缺失'),missing)
   if invalid:reason(e,field+'_invalid',title+'无效',invalid)
   if not structural and not missing and not invalid and _norm_field(field,x[field])!=_norm_field(field,y[field]):reason(e,field+'_mismatch',title+'不一致',['a','b'])
  e['missing_basis_sides']=list(dict.fromkeys(s for s,r in pair if not r.get('price_basis')))
  conflict=[s for s,r in pair if r.get('basis_header_conflict')]
  if conflict:reason(e,'price_basis_header_conflict','报价口径与金额列标题不一致',conflict)
  if any(r.get('price_basis')=='line_total' for _,r in pair):
   quantities={};missing=[];invalid=[]
   for side,r in pair:
    if r.get('price_basis')!='line_total':continue
    if not str(r.get('quantity') if r.get('quantity') is not None else '').strip():missing.append(side)
    else:
     quantities[side],error=amount(r['quantity'])
     if error:invalid.append(side)
   if missing:reason(e,'quantity_missing','合价数量缺失',missing)
   if invalid:reason(e,'quantity_invalid','合价数量无效',invalid)
   if not structural and x.get('price_basis')==y.get('price_basis')=='line_total' and not missing and not invalid and quantities['a']!=quantities['b']:reason(e,'quantity_mismatch','合价数量不一致',['a','b'])
  values={};bad=[];unsafe=[]
  for side,r in pair:
   values[side],error=amount(r.get('amount',''))
   if error=='invalid':bad.append(side)
   if error=='range':unsafe.append(side)
  if bad:reason(e,'amount_invalid','金额无效或不是正数',bad)
  if unsafe:reason(e,'amount_range','金额超出安全计算范围',unsafe)
  if e['reasons']:exclude(e);continue
  av,bv=values['a'],values['b'];e.update(status='valid',a_amount=str(av),b_amount=str(bv),currency=x['currency'],tax_basis=x['tax_basis'],price_basis=x['price_basis'],ratio=str(bv/av),difference=str(bv-av));items.append(e)
 counts=Counter(code for e in exclusions for code in e['reason_codes']);labels=Counter(label for e in exclusions for label in e['reasons'])
 excluded_rows={s:sum(len(e[s+'_rows']) for e in exclusions) for s in ('a','b')}
 matched=len(a.keys()&b.keys())
 metrics={'diagnostic_version':'s9-quote-diagnostics-v5','matched_count':matched,'valid_count':len(items),'excluded_entries':len(exclusions),'excluded_matched_count':sum(bool(e['a_rows'] and e['b_rows']) for e in exclusions),'excluded_rows_by_side':excluded_rows,'excluded_row_count':sum(excluded_rows.values()),'exclusion_counts':dict(labels),'reason_counts':dict(counts),'reason_occurrences':sum(counts.values()),'items':items,'rule_config':cfg,'threshold':{'min_items':cfg['min_items'],'source':'quote_rules.json','meaning':'系统计算门槛，不是统计显著性或违法认定门槛'},'count_semantics':{'matched_count':'双方均存在的完整清单键数，重复键仍计匹配但不能计算','valid_count':'唯一对齐且通过全部检查的明细数','excluded_entries':'排除诊断明细数；一个键或一个缺键原始行一条','excluded_row_count':'排除明细所涉及的双方原始行数','reason_occurrences':'原因出现总次数；同一排除明细可有多项原因'}}
 coverage={'aligned':len(items),'a_rows':len(rows_a),'b_rows':len(rows_b),'a_coverage':len(items)/len(rows_a) if rows_a else 0,'b_coverage':len(items)/len(rows_b) if rows_b else 0}
 evidence=set()
 for e in items+exclusions:
  evidence.update(e.get('evidence_ids',[]))
  for s in ('a','b'):
   for r in e[s+'_rows']:
    if r['source']:evidence.add(r['source'])
    evidence.update(v for v in r['field_sources'].values() if v)
 return metrics,coverage,exclusions,sorted(evidence)
