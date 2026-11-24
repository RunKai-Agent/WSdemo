"""Evidence-bound business decisions. Similarity is never a publication criterion."""
import json,re,hashlib
from functools import lru_cache
from decimal import Decimal
from backend.material_analysis.presentation import prose
from backend.material_analysis import coordination
VERSION='risk-adjudication-v3'
RULES={'R01':'本次投标编制或办理人员关联','R02':'本次拟派管理人员身份关联','R03':'本次投标主体信息错置','R04':'自主材料共同异常','R05':'自主报价呈异常规律','R06':'保证金付款来源关联','R07':'可比历史行为异常',coordination.RULE_ID:coordination.TITLE}

@lru_cache(maxsize=8192)
def norm(s):return re.sub(r'\s+','',str(s)).strip('。；;')
@lru_cache(maxsize=32768)
def field(text,label):
 m=re.search(r'(?:'+label+r')[：:]\s*([^；;，,。\n]{1,100})',text)
 return m.group(1).strip() if m else ''
def key(*values):return hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:32]
def ordinary(text):
 value=norm(text)
 if not value:return True
 title=re.sub(r'(?:招标|投标|采购|响应)文件|项目名称[：:]|项目编号[：:]|标段编号[：:]|第\d+页','',value)
 if len(value)<65 and re.search(r'(?:招标|投标|采购|响应)文件$',value) and not re.search(r'[；。×=]',value):return True
 if re.fullmatch(r'(?:项目名称|项目编号|标段编号)[：:][^；。]+',value):return True
 generic=('洒水','喷雾','降尘','抑尘','扬尘','运输车辆','运料车辆','遮盖','覆盖','安全文明施工','保质保量','质量管理','环境保护','售后服务','按时完成')
 return len(value)<80 and sum(w in value for w in generic)>=2 and not re.search(r'\d|型号|编号|计算|错|项目名称',value)
def history(text):return bool(re.search(r'历史业绩|往年|上年度|其他项目|另一标段|仅作示例|参考示例',text)) and not bool(re.search(r'本次(?:职责|拟派|项目经理|编制|授权|办理)',text))
def result(status,reason,docs=(),rule=None,signature='',criteria=(),normal=(),missing=()):
 refs=list(dict.fromkeys(d['ref'] for d in docs if d.get('ref')))
 subjects=sorted({d['bidder'] for d in docs if d.get('bidder')})
 return {'version':VERSION,'decision':status,'fact_state':'grounded' if refs else 'unverified','rule_id':rule,'title':RULES.get(rule,'材料检查结论'),'reason':prose(reason),'subjects':subjects,'lot_id':next((d.get('lot') for d in docs if d.get('lot')),''),'evidence_ids':refs,'criteria':list(criteria),'normal_checks':list(normal),'missing':list(missing),'fact_key':key(rule,subjects,next((d.get('lot') for d in docs if d.get('lot')),''),signature) if rule else key(status,signature,refs)}
CALCULATION = re.compile(r'(\d+(?:\.\d+)?)\s*[×*]\s*(\d+(?:\.\d+)?)\s*[=＝]\s*(\d+(?:\.\d+)?)')
SUM_CALCULATION = re.compile(r'(\d+(?:\.\d+)?(?:\s*[+＋]\s*\d+(?:\.\d+)?){1,5})\s*[=＝]\s*(\d+(?:\.\d+)?)')
ID_LABELS = '证件编号|身份编号|身份证号|身份证号码|居民身份证号|执业证号|注册证号'
PAYER_ACCOUNT_LABELS = '付款账户|付款账号|付方账号|转出账号|汇款账号'
PAYER_NAME_LABELS = '付款户名|付方户名|付款人|汇款人'
OTHER_COMPANY_LABELS = r'本次编制单位|本次投标落款|本次投标人联系方式单位|投标人（盖章）|投标人\(盖章\)|落款单位'
SELF_COMPANY_LABELS = '本次投标人名称|投标人名称|投标单位|竞标人名称'

def _extract_id(text):
 value=field(text,ID_LABELS)
 if value:
  m=re.search(r'[0-9A-Za-z]{15,18}',value)
  if m:return m.group(0)
 m=re.search(r'(?:身份证号?|证件号?)[^\dA-Za-z]{0,4}([0-9]{17}[0-9Xx])',text)
 return m.group(1) if m else ''

def calculation_groups(bids,templates):
 # One exact erroneous expression per lot, with only directly supporting sources.
 template_values={m.groups() for d in templates for m in CALCULATION.finditer(d['text'])}
 template_sums={(re.sub(r'\s+','',m[1]),m[2]) for d in templates for m in SUM_CALCULATION.finditer(d['text'])}
 groups={}
 for d in bids:
  if d.get('role') not in ('bid','quote','supplement') or not d.get('bidder') or history(d['text']):continue
  if any('ocr' in str(v).lower() or 'verify' in str(v).lower() for v in d.get('quality',[])):continue
  for m in CALCULATION.finditer(d['text']):
   if m.groups() in template_values or Decimal(m[1])*Decimal(m[2])==Decimal(m[3]):continue
   group=groups.setdefault((d.get('lot') or 'unconfirmed:'+d['bidder'],m.groups()),{})
   group.setdefault(d['ref'],(d,m))
  for m in SUM_CALCULATION.finditer(d['text']):
   expr_key=(re.sub(r'\s+','',m[1]),m[2])
   terms=[Decimal(t) for t in re.split(r'\s*[+＋]\s*',m[1].strip())]
   if expr_key in template_sums or sum(terms)==Decimal(m[2]):continue
   group=groups.setdefault((d.get('lot') or 'unconfirmed:'+d['bidder'],('sum',*expr_key)),{})
   group.setdefault(d['ref'],(d,m))
 return groups

def calculation_decision(group,templates):
 entries=list(group.values());docs=[d for d,m in entries]
 first=entries[0][1]
 if len(first.groups())==3:
  actual=Decimal(first[1])*Decimal(first[2])
 else:
  actual=sum(Decimal(t) for t in re.split(r'\s*[+＋]\s*',first[1].strip()))
 parties=sorted({d['bidder'] for d in docs})
 expression=first.group()
 common=len(parties)>1
 reason=f'原件记载“{expression}”，复算应为{actual}。'
 if common:reason+=('已核对上传模板，模板未记载同一计算错误。' if templates else '共同模板待补充核对。')
 counter=[d for d in templates if re.search(r'计算|测算|工程量|数量和单价',d['text']) or any(m.groups()[:2]==first.groups()[:2] for m in CALCULATION.finditer(d['text']))]
 verdict=result('risk' if common else 'insufficient',reason,docs+counter,'R04' if common else None,norm(expression),criteria=['Decimal已复算'])
 verdict.update(title='共同计算错误' if common else parties[0]+'的材料计算结果与复算不符',
     fact_key=key('calculation',docs[0].get('lot') or 'unconfirmed:'+docs[0]['bidder'],first.groups()),calculation=list(first.groups()),
     source_facts=[{'bidder_id':d['bidder'],'evidence_id':d['ref'],'value':m.group(),'start':m.start(),'end':m.end()} for d,m in entries])
 return verdict

def judge(docs,kind='semantic',payload=None,scope='single',quote=None):
 """Pure, testable rules over verified source records, never model-authored metadata."""
 payload=payload or {};bids=[d for d in docs if d.get('role')!='tender_template'];templates=[d for d in docs if d.get('role')=='tender_template']
 if payload.get('invalid') or payload.get('execution')=='incomplete':return result('incomplete','来源或检查尚未完成，不能作出风险结论。',docs)
 if len({d.get('bidder') for d in bids if d.get('bidder')})<2:return result('insufficient','现有对应未建立两个竞争投标主体的本次异常事实。',docs)
 lots={d.get('lot') for d in bids if d.get('lot')}
 if len(lots)>1 or scope!='single' and (len(lots)!=1 or any(not d.get('lot') for d in bids)):return result('insufficient','双方未建立同一本次标段范围，不发布风险。',docs)
 if any(d.get('quality') and any('ocr' in str(q).lower() or 'verify' in str(q).lower() for q in d['quality']) for d in bids):
  verdict=result('insufficient','识别内容尚需对照原图确认，不将识别差异当成共同错误。',docs)
  # Preserve substantive OCR correspondences as review/investigation candidates instead of silently dropping them.
  ocr_texts=[d.get('text','') for d in bids]
  if not all(ordinary(t) for t in ocr_texts) and (any(CALCULATION.search(t) or SUM_CALCULATION.search(t) or _extract_id(t) or field(t,OTHER_COMPANY_LABELS) for t in ocr_texts) or min(len(norm(t)) for t in ocr_texts)>=24):
   verdict['ocr_candidate']=True
  return verdict
 texts=[d.get('text','') for d in bids];ttexts=[d.get('text','') for d in templates]
 # A matching requirement is an explanation only when that requirement actually exists.
 if payload.get('public_template') or texts and all(any(norm(t)==norm(text) for t in ttexts) for text in texts):return result('explained','双方内容来自已提供的共同要求或模板。',docs,normal=['已定位相同的招标或共同来源'])
 has_departure=any(field(t,label) and any(field(d['text'],label) and field(d['text'],label)!=field(t,label) for d in templates) for t in texts for label in ('本项目名称','项目名称','项目编号','规范编号'))
 if all(ordinary(t) for t in texts) and not has_departure:return result('explained','项目名称、文种或常用技术表述属于普通共同内容。',docs,normal=['正常标题、项目字段或常见表述'])
 if all(history(t) for t in texts):return result('insufficient','对应来自历史或其他项目，未建立本次职责关联。',docs)
 if all(re.search(r'依法组成联合体|本次联合体共同投标|合法共同供应|公共标准图|制造商[：:]|厂家资料[：:]|招标代理联系人[：:]',t) for t in texts) and not any(re.search(r'本次(?:拟派)?(?:项目经理|技术负责人|管理人员)|本次(?:编制人|办理人|授权代表)|本次投标落款|[×*].*=',t) for t in texts):return result('explained','材料明确记载联合体、厂家或公共资料语境，单凭该对应不构成本次异常。',docs,normal=['明确的引用或共同服务语境'])
 for group in calculation_groups(bids,templates).values():
  if len({d['bidder'] for d,m in group.values()})>1:return calculation_decision(group,templates)
 # Full declared identifiers, not names or masked suffixes. Claim only what records establish.
 for i,a in enumerate(bids):
  for b in bids[i+1:]:
   if a['bidder']==b['bidder'] or a.get('file_id',a['ref'])==b.get('file_id',b['ref']):continue
   x,y=a.get('text',''),b.get('text','');pair=[a,b];code=_extract_id(x)
   same=bool(re.fullmatch(r'[0-9A-Za-z]{15,18}',code)) and code==_extract_id(y)
   if same and not history(x) and not history(y):
    for rule,pattern in [('R01',r'(?:本次|本项目)?(?:编制人|办理人|授权代表|委托代理人|受托人)|本次职责[：:]\s*(?:编制|办理).*?(?:本次|本标段|投标)|兹委托.{1,20}(?:参与|办理)本项目'),('R02',r'(?:本次|本项目)?拟派(?:项目经理|技术负责人|管理人员|施工员|安全员|质量员)|本次(?:项目经理|技术负责人|管理人员)')]:
     if re.search(pattern,x) and re.search(pattern,y):
      return result('risk','、'.join(sorted({a['bidder'],b['bidder']}))+'的本次'+('编制/办理记录' if rule=='R01' else '拟派管理人员记载')+'使用同一完整证件编号；已核对本次职责及标段，非仅同名或历史任职。',pair,rule,code,criteria=['两个不同投标人','本次职责明确','完整编号一致','相同标段'],normal=['已检查姓名巧合、历史职责和不同标段'])
   account=field(x,PAYER_ACCOUNT_LABELS);payer=field(x,PAYER_NAME_LABELS)
   if account and payer and account==field(y,PAYER_ACCOUNT_LABELS) and payer==field(y,PAYER_NAME_LABELS) and re.fullmatch(r'[0-9]{10,32}',account) and all('保证金' in t and re.search(r'(?:资金方向|交易方向|借贷标志)[：:]\s*(?:支出|转出|借方?)|(?:保证金)?(?:支出|转出|汇出|借方发生额)',t) for t in (x,y)):
    return result('risk','双方上传保证金记录记载相同完整付款账户和付款户名，均为本次保证金支出；不是相同收款账户。',pair,'R06',key(account,payer),criteria=['完整付款账户及户名一致','保证金性质','支出方向','项目标段一致'],normal=['已区分付款与收款'])
   for label in ('本项目名称','项目名称','项目编号','规范编号','要求参数'):
    v=field(x,label)
    if not v or v!=field(y,label) or history(x) or history(y):continue
    ref=next((d for d in templates if field(d['text'],label) and field(d['text'],label)!=v),None)
    if ref and (label!='要求参数' or re.search(r'必须等于|不得偏离|固定参数|仅允许|精确规定',ref['text'])) and not (label=='要求参数' and re.search(r'至少|不低于|最低|允许|≥|≤',ref['text'])):
     return result('risk',f"双方本次材料的{label}均写为“{v}”，而招标原文为“{field(ref['text'],label)}”；相同偏离有明确参照，已排除历史业绩语境。",pair+[ref],'R04',label+v,criteria=['相同本次字段','招标参照不同','不是标题文种变化'],normal=['已核对招标要求和历史引用'])
 # Explicit competitor content in a current compilation field, not general company mentions.
 owners={d.get('bidder') for d in bids}
 for a in bids:
  text=a.get('text','');other=field(text,OTHER_COMPANY_LABELS)
  declared=field(text,SELF_COMPANY_LABELS)
  if other and other in owners and other!=a['bidder'] and declared==a['bidder'] and not history(text):
   counterparts=[d for d in bids if d['bidder']==other]
   if counterparts:return result('risk',f"{a['bidder']}的本次投标声明仍记载自身，但本次编制/落款字段写入竞争投标人{other}；不是一般厂家或业绩名称引用。",[a,counterparts[0]],'R03',other,criteria=['本次自主字段','自身声明与竞争方字段同时存在','另一投标人有来源'],normal=['不是仅凭人工标注推断归属'])
 if quote:
  if quote.get('normal_rate'):return result('explained','该报价规律由已提供的统一费率或指定计价依据解释。',docs,normal=['明确的统一计价依据'])
  rows=quote.get('rows',[])
  if quote.get('autonomous') and len(rows)>=5 and quote.get('valid_count',0)>=5 and len({Decimal(str(r[0])) for r in rows})>=5 and all(Decimal(str(r[0]))>0 and Decimal(str(r[1]))>0 for r in rows):
   ratios={Decimal(str(b))/Decimal(str(a)) for a,b in rows};diffs={Decimal(str(b))-Decimal(str(a)) for a,b in rows}
   if len(ratios)==1 or len(diffs)==1:
    proportion=len(ratios)==1
    values=ratios if proportion else diffs
    value=next(iter(values))
    currencies=quote.get('currencies',[])
    detail=f'（报价比值约 {value:.6g} 倍）' if proportion else ''
    if not proportion and len(currencies)==1:
     unit='元' if currencies[0]=='CNY' else currencies[0]
     detail=f'（每项相差 {abs(value):.2f} {unit}）'
    parties='、'.join(sorted({d['bidder'] for d in bids if d.get('bidder')}))
    pattern='固定比例' if proportion else '固定价差'
    reason=f'{parties}的 {len(rows)} 项可比自主报价呈{pattern}{detail}。已对齐计价口径，并核对本次自主报价要求。'
    return result('risk',reason,docs,'R05',str(sorted(values)),criteria=['足量独立条目','币种单位口径已对齐','本次自主报价要求','规律已复算'],normal=['统一费率/指定价与舍入按上传依据核查'])
 if kind=='visual':return result('insufficient','仅建立图像复用或几何对应事实，尚无具体本次异常依据。',docs)
 if all(re.search(r'作者[：:]\s*(?:User|Admin)|WPS Office|Microsoft Word',t) for t in texts):return result('explained','默认作者或通用生成软件一致，不作为共同编制依据。',docs)
 return result('insufficient','现有材料仅支持相同字段、文字或语义对应，未建立具体异常事实。',docs)

def documents(cid,refs):
 from .batch import current
 prepared=current(cid)
 if prepared is not None and all(r in prepared['docs'] for r in refs):return [dict(prepared['docs'][r]) for r in dict.fromkeys(refs)]
 from backend.tools.source_verification import session
 with session():
  if prepared is not None:
   loaded=_documents(cid,[r for r in refs if r not in prepared['docs']])
   prepared['docs'].update({d['ref']:d for d in loaded})
   if all(r in prepared['docs'] for r in refs):return [dict(prepared['docs'][r]) for r in dict.fromkeys(refs)]
  return _documents(cid,refs)

def _documents(cid,refs):
 from backend.tools.source_verification import connection
 from backend.material_analysis import store
 result=[];hashes={}
 for ref in dict.fromkeys(refs):
  if ref.startswith('material:'):
   s=store.read_source(cid,ref);p=s['payload']
   if s['kind']=='relation':
    result.extend(documents(cid,p.get('parents',[])));continue
   with connection() as c:meta=c.execute('SELECT role,bidder_id,NULL AS lot_id FROM document_metadata WHERE file_id=?',(s['file_id'],)).fetchone()
   result.append({'ref':ref,'file_id':s['file_id'],'text':p.get('text',p.get('record','')),'role':meta['role'],'bidder':meta['bidder_id'] or field(p.get('text',''),'投标人名称|投标人'),'lot':meta['lot_id'] or p.get('lot',''),'page':p.get('location',{}).get('page'),'quality':p.get('quality',[]) or p.get('location',{}).get('quality_flags',[])})
  else:
   from backend.agent.graph import verify_id
   if not verify_id(cid,ref,hashes):raise ValueError('invalid_evidence_reference')
   with connection() as c:s=c.execute('SELECT e.excerpt,e.file_id,e.source_location,m.role,m.bidder_id,NULL AS lot_id FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(ref,cid)).fetchone()
   if s:result.append({'ref':ref,'file_id':s['file_id'],'text':s['excerpt'],'role':s['role'],'bidder':s['bidder_id'],'lot':s['lot_id'],'quality':json.loads(s['source_location']).get('quality_flags',[])})
 with connection() as c:
  for d in result:
   lot=c.execute('SELECT lot_id FROM s8_document_lots WHERE case_id=? AND file_id=? ORDER BY id DESC LIMIT 1',(cid,d['file_id'])).fetchone()
   if lot:d['lot']=lot[0]
 return list({d['ref']:d for d in result}.values())

def evaluate(cid,refs,kind='semantic',payload=None,extra_refs=()):
 from backend.db import db
 try:
  from .batch import templates
  prepared=templates(cid)
  if prepared is not None and all(r in prepared['docs'] for r in [*refs,*extra_refs]):
   docs=[dict(prepared['docs'][r]) for r in dict.fromkeys([*refs,*extra_refs])]
  else:docs=documents(cid,[*refs,*extra_refs])
 except (LookupError,ValueError,OSError):return result('incomplete','来源暂不可用，未作出风险判断。')
 if prepared is not None:scope=prepared['scope']
 else:
  with db() as c:scope=c.execute('SELECT mode,lot_id FROM project_lot_scope WHERE case_id=?',(cid,)).fetchone()
 if scope and scope['mode']=='single':
  for d in docs:
   if not d.get('lot'):d['lot']=scope['lot_id'] or '__whole_project__'
 return judge(docs,kind,payload,scope['mode'] if scope else 'unknown')

def template_refs(cid,revision):
 from .batch import current
 prepared=current(cid,revision)
 if prepared is not None:return prepared['refs']
 from .index import items
 return [d['id'] for d in items(cid,revision,'text') if d['role']=='tender_template']

def row_decision(cid,row):
 """Read only a decision that is bound to current source hashes; legacy states aren't proofs."""
 from backend.material_analysis import store,index
 refs=row.get('evidence_ids',[]);p=row.get('payload',{})
 current=p.get('judgment')
 if current and current.get('version')==VERSION:
  if not all(store.verify(cid,e) if e.startswith('material:') else __import__('backend.agent.graph',fromlist=['verify_id']).verify_id(cid,e,{}) for e in dict.fromkeys(refs+current.get('evidence_ids',[]))):return result('incomplete','来源暂不可用，未作出风险判断。')
  return current
 templates=template_refs(cid,row['revision'])
 return evaluate(cid,refs,row.get('kind','semantic'),p,templates)

def candidate_pairs(bids,extra_fields=()):
 """Index exact prerequisites of judge(); unrelated table cells need no pair scan."""
 from collections import defaultdict
 from itertools import combinations
 buckets=defaultdict(list);owners={}
 for d in bids:
  if not d.get('bidder'):continue
  owners.setdefault(d['bidder'],d);text=d.get('text','')
  for label in (ID_LABELS,PAYER_ACCOUNT_LABELS,'本项目名称','项目名称','项目编号','规范编号','要求参数',*extra_fields):
   value=field(text,label)
   if value:buckets[(label,value)].append(d)
  id_val=_extract_id(text)
  if id_val:buckets[('extracted_id',id_val)].append(d)
  for m in CALCULATION.finditer(text):buckets[('calculation',m.groups())].append(d)
  for m in SUM_CALCULATION.finditer(text):buckets[('sum_calculation',(re.sub(r'\s+','',m[1]),m[2]))].append(d)
 seen=set()
 def valid(a,b):
  signature=tuple(sorted((a['ref'],b['ref'])))
  if a['bidder']==b['bidder'] or a['file_id']==b['file_id'] or signature in seen:return False
  seen.add(signature);return True
 for values in buckets.values():
  for a,b in combinations(values,2):
   if valid(a,b):yield a,b
 for a in bids:
  other=field(a.get('text',''),OTHER_COMPANY_LABELS);b=owners.get(other)
  if b and valid(a,b):yield a,b


def scan(job,check):
 from backend.material_analysis import store,index
 from backend.db import db
 sources=index.items(job['case_id'],job['revision'],'text');refs=[s['id'] for s in sources];all_docs=documents(job['case_id'],refs)
 with db() as c:scope=c.execute('SELECT mode,lot_id FROM project_lot_scope WHERE case_id=?',(job['case_id'],)).fetchone()
 # Match the original document assignments before the pair rules fill unassigned lots.
 coordination_candidates=coordination.find_candidates(all_docs,dict(scope) if scope else None,check)
 for d in all_docs:
  if not d.get('lot') and scope and scope['mode']=='single':d['lot']=scope['lot_id'] or '__whole_project__'
 templates=[d for d in all_docs if d['role']=='tender_template'];bids=[d for d in all_docs if d['role']!='tender_template'];seen=set();n=0
 for group in calculation_groups(bids,templates).values():
  check();decision=calculation_decision(group,templates)
  if decision['decision']=='risk':
   store.publish(job['case_id'],job['revision'],job['input_key'],'special',{'title':decision['title'],'reason':decision['reason']},decision['evidence_ids'],stable_key=decision['fact_key']);n+=1
  else:
   store.publish(job['case_id'],job['revision'],job['input_key'],'special',{'title':decision['title'],'reason':decision['reason'],'manual_calculation_review':True,'facts':decision['source_facts']},decision['evidence_ids'],stable_key=decision['fact_key'],_group_decision=decision)
  seen.add(decision['fact_key'])
 for a,b in candidate_pairs(bids):
  check()
  if a['file_id']==b['file_id'] or not any(re.search(r'本次|本项目|兹委托|盖章|落款|保证金|[×*+＋]|项目名称|项目编号|规范编号|身份证|证件号',d['text']) for d in (a,b)):continue
  decision=judge([a,b,*templates],scope=scope['mode'] if scope else 'unknown')
  if decision['decision']!='risk' or decision['fact_key'] in seen:continue
  seen.add(decision['fact_key']);store.publish(job['case_id'],job['revision'],job['input_key'],'discovery',{'title':decision['title'],'reason':decision['reason']},decision['evidence_ids'],stable_key=decision['fact_key']);n+=1
 for candidate in coordination_candidates:
  check()
  refs=candidate['evidence_ids']
  stable=key(coordination.RULE_ID,candidate['subjects'],candidate['lot_id'])
  pending={**result('insufficient',candidate['reason'],[{'ref':ref} for ref in refs]),'fact_key':stable}
  store.publish(job['case_id'],job['revision'],job['input_key'],'discovery',
                {'title':coordination.TITLE,'reason':candidate['reason'],'coordination':candidate},refs,
                stable_key=stable,_group_decision=pending)
 # Cross-dimension aggregation per (lot_id, bidder_pair): combine >=2 independent
 # non-explained signals into one investigation-ready candidate without inventing risk.
 current_pubs=store.current(job['case_id'],input_key=job['input_key'])
 pair_dims={}
 for pub in current_pubs:
  check()
  if pub['kind'] not in ('semantic','visual','special','discovery'):continue
  if pub['state']=='explained' or pub['payload'].get('cross_dimension'):continue
  dec=pub['payload'].get('judgment') or {}
  if dec.get('decision')=='explained':continue
  subs=tuple(sorted(set(dec.get('subjects') or [])))
  if len(subs)<2:continue
  lot_id=dec.get('lot_id') or ''
  dim=pub['kind']
  for i_s in range(len(subs)):
   for j_s in range(i_s+1,len(subs)):
    pair_key=(lot_id,(subs[i_s],subs[j_s]))
    entry=pair_dims.setdefault(pair_key,{'dims':set(),'refs':[]})
    entry['dims'].add(dim)
    for eid in pub.get('evidence_ids',[])[:4]:
     if eid not in entry['refs'] and len(entry['refs'])<12:entry['refs'].append(eid)
 for (lot_id,subs),entry in pair_dims.items():
  if len(entry['dims'])<2 or not entry['refs']:continue
  dim_labels={'semantic':'语义对应','visual':'图件复用','special':'特殊字段/计算对应','discovery':'专项发现'}
  dim_names='、'.join(dim_labels.get(d,d) for d in sorted(entry['dims']))
  stable=key('cross-dimension',lot_id,list(subs))
  reason=f'{"、".join(subs)}在同标段同时存在多维度对应信号（{dim_names}），建议联合核查是否存在共同编制或围串标关联，并逐项排查正常解释。'
  pending={**result('insufficient',reason,[{'ref':r} for r in entry['refs']]),'subjects':list(subs),'lot_id':lot_id,'fact_key':stable,'cross_dimension':True,'dimensions':sorted(entry['dims'])}
  store.publish(job['case_id'],job['revision'],job['input_key'],'discovery',
                {'title':f'{"、".join(subs)}跨维度协同核查候选','reason':reason,'cross_dimension':True,'dimensions':sorted(entry['dims'])},
                entry['refs'],stable_key=stable,_group_decision=pending)
 current=store.current(job['case_id'],migration_key=job['input_key']);existing={r['stable_key'] for r in current if r['input_key']==job['input_key']}
 migrated=0
 for old in current:
  check()
  if old['input_key']==job['input_key'] or old['stable_key'] in existing:continue
  if old['payload'].get('coordination'):continue
  decision=row_decision(job['case_id'],old)
  p={**old['payload'],'title':decision['title'],'reason':decision['reason'],'reclassified_from':old['id']};p.pop('agent_judgment',None)
  store.publish(job['case_id'],job['revision'],job['input_key'],old['kind'],p,old['evidence_ids'],stable_key=old['stable_key']);existing.add(old['stable_key']);migrated+=1
 return {'risk_facts':n,'reclassified_records':migrated,'judgment_version':VERSION}

def coordination_gate(cid,task,outcome,review):
 from backend.material_analysis import jobs,store
 job=jobs.get(cid)
 stable=task['inputs']['publication']
 row=next((r for r in store.current(cid,job['input_key']) if r['stable_key']==stable),None)
 candidate=row['payload'].get('coordination') if row else None
 if not candidate or job.get('stale') or row['revision']!=task['material_revision']:
  return result('incomplete','相应材料或判断范围已变化，请重新调查。')
 refs=candidate['evidence_ids']
 if not all(store.verify(cid,ref) for ref in refs):
  return result('incomplete','往来或报价来源暂不可核验。')
 base={**result('insufficient',candidate['reason'],[{'ref':ref} for ref in refs]),
       'title':coordination.TITLE,'subjects':candidate['subjects'],'lot_id':candidate['lot_id'],
       'fact_key':stable,'rule_id':coordination.RULE_ID}
 if not candidate['established']:
  if outcome.get('status')=='explained' and review.get('valid') is True:
   return {**base,'decision':'explained','reason':prose(outcome['reason'])}
  return {**base,'decision':'needs_materials','missing':candidate['missing']}
 if outcome.get('status')=='supported' and review.get('valid') is True and review.get('risk_valid') is True:
  # Independent review must see the cited coordination record and both submissions.
  from backend.agent.claim_validation import source_text
  facts=[q for q in outcome.get('facts',[]) if q['evidence_id'] in refs
         and len(q['quote'])>=4 and q['quote'] in source_text(cid,q['evidence_id'])]
  cited=documents(cid,[q['evidence_id'] for q in facts])
  parties={d['bidder'] for d in cited if d['role'] in ('bid','quote')}
  if set(candidate['subjects'])<=parties and any(
          d['role'] in ('supplement','unconfirmed') and coordination.DIRECT.search(coordination.clean(d['text'])) for d in cited):
   return {**base,'decision':'risk'}
 if outcome.get('status')=='explained' and review.get('valid') is True:
  return {**base,'decision':'explained','reason':prose(outcome['reason'])}
 return {**base,'decision':'incomplete','reason':'已定位报价沟通记录，仍需核实往来内容与双方正式投标的对应关系。'}


def model_gate(cid,task,outcome,review):
 """The second model reviews the risk inference; content membership alone cannot approve it."""
 if task.get('inputs',{}).get('coordination'):
  return coordination_gate(cid,task,outcome,review)
 from backend.material_analysis import index
 from backend.db import db
 refs=list(dict.fromkeys([*task.get('evidence_ids',[]),*[q['evidence_id'] for q in outcome.get('facts',[])],*[q['evidence_id'] for q in outcome.get('normal_checks',[])]]))
 with db() as c:rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(cid,)).fetchone()[0]
 templates=template_refs(cid,rev)
 decision=evaluate(cid,refs,'discovery',{},templates)
 proposal=outcome.get('risk') or {}
 if decision['decision']=='risk':
  # A valid factual assessment doesn't undo a deterministic error; actual contrary
  # source content is included above and can explain it before this point.
  return decision
 if proposal.get('decision') not in ('risk','needs_materials'):return decision
 rule=proposal.get('rule_id')
 if rule not in RULES or rule==coordination.RULE_ID:return decision
 if not review.get('valid') or review.get('risk_valid') is not True:return decision
 # All asserted criteria need their own literal quotes, including scope and normal explanations.
 from backend.agent.claim_validation import source_text
 from backend.tools.assessment_contract import RULES as REQUIREMENTS
 conditions=proposal.get('criteria',[]);normal=proposal.get('normal_checks',[])
 if {v.get('condition') for v in conditions}!={*REQUIREMENTS[rule][1]}:return decision
 allowed=set(refs)
 def grounded(values):
  return bool(values) and all(v.get('evidence_id') in allowed and len(v.get('quote',''))>=4 and v['quote'] in source_text(cid,v['evidence_id']) for v in values)
 if not grounded(conditions) or not grounded(normal):return decision
 docs=documents(cid,refs);bids=[d for d in docs if d.get('role')!='tender_template'];owners={d.get('bidder') for d in bids if d.get('bidder')}
 if len(owners)<2 or not decision.get('lot_id'):return decision
 # The model must cite a substantive anomaly, not merely affirm two equal excerpts.
 joined='\n'.join(v.get('quote','') for v in conditions)
 anomaly=proposal.get('anomaly',{})
 if not grounded([anomaly]):return decision
 content=anomaly['quote']
 if ordinary(content) or re.fullmatch(r'.*(?:语义相似|图像对应|文字重复|姓名相同).*',content):return decision
 if rule=='R04':
  # Autonomous, specific matching choices need direct non-mandatory scope evidence.
  autonomy=any(re.search(r'自主(?:设计|编制)|自行(?:设计|确定)|不作统一规定',v.get('quote','')) for v in conditions)
  specifics=len(set(re.findall(r'\d+(?:\.\d+)?(?:米|台|人|天|小时|毫米|吨)',joined)))>=3
  if not autonomy or not specifics or len(norm(content))<60:return decision
 elif rule not in ('R03','R05','R07'):
  # Identity and outgoing-payment rules have exact local gates above. A language
  # model cannot invent a verified identity or bank direction that the tools lack.
  return decision
 if proposal['decision']=='needs_materials':
  missing=proposal.get('missing',[])
  if not missing or any(re.search(r'全部|证明.*没有|工商|社保|真实性|所有公共|是否模板',str(m)) for m in missing):return decision
  return {**decision,'decision':'needs_materials','rule_id':rule,'title':RULES[rule],'missing':[prose(m) for m in missing],'reason':prose(proposal.get('reason',outcome['reason']))}
 return {**decision,'decision':'risk','rule_id':rule,'title':RULES[rule],'reason':prose(proposal.get('reason',outcome['reason'])),'criteria':conditions,'normal_checks':normal,'fact_key':key(rule,sorted(owners),norm(content))}

def legacy_decision(cid,item,screen):
 """Re-evaluate old raw findings; old model 'supported' isn't a new risk decision."""
 from backend.agent.graph import verify_id
 from backend.tools.business_assessment import assess
 from backend.material_analysis import index
 from backend.db import db
 detail=item.get('detail',{});refs=item.get('evidence_ids',[])
 if item.get('kind')=='compare_file_metadata':return result('insufficient','文件声明属性仅用于人工核对编制来源。',[{'ref':ref} for ref in refs])
 from .batch import current
 from backend.tools.source_verification import session
 prepared=current(cid);cache=prepared.setdefault('assessments',{}) if prepared is not None else {}
 assessment_key=screen.get('snapshot_key') or id(screen)
 if assessment_key not in cache:
  hashes={}
  with session():cache[assessment_key]=assess(screen,lambda e:verify_id(cid,e,hashes)) if screen.get('results') else {'issues':[]}
 fresh=cache[assessment_key]
 strong=next((i for i in fresh['issues'] if i['id']==detail.get('id') or set(i['evidence_ids'])==set(refs)),None)
 if strong:
  value=result('risk',strong['reason'],rule=strong['rule_id'],signature=strong['id'],criteria=strong.get('roles',[]))
  return {**value,'title':strong['title'],'evidence_ids':refs,'subjects':strong['subjects'],'lot_id':strong['lot_id'],'fact_key':strong['id'],'fact_state':'grounded'}
 with db() as c:rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(cid,)).fetchone()[0]
 templates=template_refs(cid,rev)
 docs=documents(cid,[*refs,*templates])
 if item.get('kind')=='analyze_quote_pattern':
  group=next((g for g in screen.get('results',[]) if g['tool']=='analyze_quote_pattern' and set(refs)<=set(g.get('evidence_ids',[]))),None)
  if group:
   ts='\n'.join(d['text'] for d in docs if d['role']=='tender_template');metrics=group.get('metrics',{});rows=[[r['a_amount'],r['b_amount']] for r in metrics.get('items',[]) if r.get('a_amount') is not None and r.get('b_amount') is not None]
   quote={'rows':rows,'currencies':sorted({r['currency'] for r in metrics.get('items',[]) if r.get('currency')}),'valid_count':metrics.get('valid_count',0),'autonomous':bool(re.search(r'自主报价|自主填报|独立报价|自行填报',ts)),'normal_rate':bool(re.search(r'(?<!不采用)(?<!不按)(?<!无)统一费率|指定单价',ts))}
   with db() as c:scope=c.execute('SELECT mode,lot_id FROM project_lot_scope WHERE case_id=?',(cid,)).fetchone()
   for d in docs:
    if not d.get('lot') and scope and scope['mode']=='single':d['lot']=scope['lot_id'] or '__whole_project__'
   return judge(docs,'quote',scope=scope['mode'] if scope else 'unknown',quote=quote)
 return evaluate(cid,refs,'semantic',{},templates)

def needs_investigation(cid,row,decision):
 if decision['decision']=='risk':return True
 if decision['decision']!='insufficient':return False
 if decision.get('cross_dimension') or row.get('payload',{}).get('cross_dimension'):return True
 if decision.get('ocr_candidate'):return True
 docs=documents(cid,row['evidence_ids']);bids=[d for d in docs if d['role']!='tender_template'];texts=[d['text'] for d in bids]
 if len(texts)<2 or all(ordinary(t) for t in texts):return False
 # Identity ambiguity is investigated only in explicit current roles, not all names.
 if all(re.search(r'(?:本次|本项目)?(?:拟派|项目经理|编制|办理|授权代表|委托代理人)',t) for t in texts):return True
 # A text embedding or an isolated image match is never itself a reason to ask a user.
 if row['kind'] in ('visual','discovery'):return False
 shared=set(re.findall(r'\d+(?:\.\d+)?(?:米|台|人|天|小时|毫米|吨)',texts[0]))
 for text in texts[1:]:shared&=set(re.findall(r'\d+(?:\.\d+)?(?:米|台|人|天|小时|毫米|吨)',text))
 return len(shared)>=3 and min(map(len,texts))>=80
