"""Evidence-backed candidates, explicitly separated from business conclusions."""
import itertools,re
import numpy as np
from backend.material_analysis import store,index,semantic,visual

def comparable(a,b):
 return a['file_id']!=b['file_id'] and a['bidder_id'] and b['bidder_id'] and a['bidder_id']!=b['bidder_id'] and a['payload'].get('lot') and a['payload'].get('lot')==b['payload'].get('lot')
def publish(job,kind,title,reason,refs,**extra):
 payload={'title':title,'reason':reason,'question':title,'limitations':['相似或共同字段本身不等于异常，需核查模板、公共来源及合法引用。'],**extra}
 return store.publish(job['case_id'],job['revision'],job['input_key'],kind,payload,refs)

def text_checks(job,check):
 cid,rev=job['case_id'],job['revision'];items=index.items(cid,rev,'text');templates=[x for x in items if x['role']=='tender_template'];bids=[x for x in items if x['role'] in ('bid','quote','supplement') and x['bidder_id'] and len(x['payload']['text'])>=20]
 if not bids:return {'semantic':'没有足够的可比文字材料','semantic_pairs':0}
 all_items=templates+bids;vectors=semantic.embeddings([x['payload']['text'] for x in all_items],check);template_vectors=vectors[:len(templates)];bv=vectors[len(templates):];count=0
 for i,a in enumerate(bids):
  check();similarities=bv@bv[i]
  # Only the local nearest neighbours are retrieved. Remaining sources remain searchable.
  eligible=[j for j,b in enumerate(bids) if j>i and comparable(a,b)]
  for j in sorted(eligible,key=lambda n:-similarities[n])[:12]:
   j=int(j)
   if j<=i:continue
   b=bids[j]
   if not comparable(a,b):continue
   score=float(similarities[j])
   if score<.64:continue
   left,right=a['payload']['text'],b['payload']['text'];template=False
   if len(templates):template=bool(np.max(template_vectors@bv[i])>=.9 and np.max(template_vectors@bv[j])>=.9)
   refs=[a['id'],b['id']]
   if template:
    store.publish(cid,rev,job['input_key'],'semantic',{'title':'共同要求或模板对应','reason':'双方片段均与已提供招标模板具有较高语义对应，保留为解释，不升级问题。'},refs,state='explained');continue
   publish(job,'semantic','不同投标材料存在语义对应片段','片段在表述或顺序不同的情况下仍具有语义对应，需结合自主内容、具体参数和共同来源核实。',refs,semantic_score=round(score,4));count+=1
 return {'semantic':'已按片段检索并形成可追溯候选','semantic_pairs':count,'semantic_scope':'每片段保留最多12个近邻；其余材料仍可由Agent按问题检索，不声称所有语义关系已排除'}

def common_checks(job,check):
 items=index.items(job['case_id'],job['revision'],'text');template_items=[x for x in items if x['role']=='tender_template'];templates=[x['payload']['text'] for x in template_items];count=0
 from backend.material_analysis.adjudication import candidate_pairs
 lookup={x['id']:x for x in items}
 candidates=[{'ref':x['id'],'file_id':x['file_id'],'bidder':x['bidder_id'],'text':x['payload']['text']} for x in items if x['bidder_id']]
 for left_item,right_item in candidate_pairs(candidates,('引用文件','参考编号','原项目名称','适用项目')):
  a,b=lookup[left_item['ref']],lookup[right_item['ref']]
  check()
  if not comparable(a,b):continue
  left,right=a['payload']['text'],b['payload']['text'];special=[];template_refs=[]
  # Explicit calculations are reproducible. Merely unusual engineering values aren't called wrong.
  for match in re.finditer(r'(\d+(?:\.\d+)?)\s*[×*]\s*(\d+(?:\.\d+)?)\s*[=＝]\s*(\d+(?:\.\d+)?)',left):
   from decimal import Decimal
   if match.groups() in {m.groups() for m in match.re.finditer(right)} and Decimal(match[1])*Decimal(match[2])!=Decimal(match[3]):special.append(match.group())
  for pattern in (r'(?:引用文件|规范编号|参考编号)[：:]\s*([^；;。\n]{3,60})',r'(?:原项目名称|适用项目)[：:]\s*([^；;。\n]{3,60})'):
   for match in re.finditer(pattern,left):
    if match.group() in right:special.append(match.group())
  special=[s for s in special if not any(s in t for t in templates)]
  for label in ('本项目名称','项目名称','项目编号','规范编号'):
   from backend.material_analysis.adjudication import field
   value=field(left,label)
   if value and value==field(right,label):
    ref=next((t for t in template_items if field(t['payload']['text'],label) and field(t['payload']['text'],label)!=value),None)
    if ref:special.append(label+'：'+value);template_refs.append(ref['id'])

  if special and any('ocr' in str(v).lower() for item in (a,b) for v in [*item['payload'].get('quality',[]),*item['payload'].get('location',{}).get('quality_flags',[])]):continue
  if special:
   publish(job,'special','不同投标材料存在共同特殊对应','共同对应内容：'+'；'.join(special)+'。具体异常仍需对照出处，不能仅凭相同就认定异常。',[a['id'],b['id'],*template_refs],shared=special);count+=1
 return {'special_pairs':count}

def visual_checks(job,check):
 items=index.items(job['case_id'],job['revision'],'region');templates=[x for x in items if x['role']=='tender_template'];count=0;checked=0
 with __import__('backend.db',fromlist=['db']).db() as c:
  from backend.s9.jobs import snapshot
  m=snapshot(c,job['case_id']);lots={x['id']:x['lot_id'] or (m['scope']['lot_id'] if x['bidder_id'] and m['scope']['mode']=='single' else '') for x in m['files']}
 for a,b in itertools.combinations([x for x in items if x['role'] in ('bid','quote','supplement') and x['bidder_id']],2):
  check()
  if a['file_id']==b['file_id'] or not a['bidder_id'] or a['bidder_id']==b['bidder_id'] or not lots.get(a['file_id']) or lots.get(a['file_id'])!=lots.get(b['file_id']):continue
  checked+=1;match=visual.compare(a['payload']['image_hash'],b['payload']['image_hash'])
  if not match['matched']:continue
  common=any(visual.compare(a['payload']['image_hash'],t['payload']['image_hash'])['matched'] and visual.compare(b['payload']['image_hash'],t['payload']['image_hash'])['matched'] for t in templates)
  refs=[a['id'],b['id']];payload={'title':'两份材料存在图像对应区域','reason':match['record'],'limitations':['不能据此判断印章真伪、同一签字人或共同扫描设备。','公共图件、厂家资料和合法共同来源仍需核查。',*[q for item in (a,b) for q in item['payload'].get('quality',[]) if re.search(r'[\u3400-\u9fff]',q)]],'comparison':match}
  store.publish(job['case_id'],job['revision'],job['input_key'],'visual',{**payload,'public_template':common},refs,state='explained' if common else 'candidate');count+=1
 return {'visual_pairs':count,'visual_comparisons':checked,'visual_scope':'覆盖可提取图像区域，低纹理/无法提取区域不视为已排除'}
