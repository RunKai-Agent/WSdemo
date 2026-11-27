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
 cid,rev=job['case_id'],job['revision'];items=index.items(cid,rev,'text');templates=[x for x in items if x['role']=='tender_template'];bids=[x for x in items if x['role'] in ('bid','quote','supplement') and x['bidder_id'] and len(x['payload']['text'])>=20 and not x['payload'].get('is_template')]
 if not bids:return {'semantic':'没有足够的可比文字材料','semantic_pairs':0}
 all_items=templates+bids;vectors=semantic.embeddings([x['payload'].get('retrieval_text',x['payload']['text']) for x in all_items],check);template_vectors=vectors[:len(templates)];bv=vectors[len(templates):];count=0
 template_matches=np.zeros(len(bids),dtype=bool)
 if len(templates):
  for start in range(0,len(bids),64):
   check();template_matches[start:start+64]=np.max(bv[start:start+64]@template_vectors.T,axis=1)>=.9
 from . import adjudication
 templates_refs=adjudication.template_refs(cid,rev);groups={}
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
   if len(templates):template=bool(template_matches[i] and template_matches[j])
   refs=[a['id'],b['id']]
   payload={'title':'共同要求或模板对应' if template else '不同投标材料存在语义对应片段','reason':'双方片段均与已提供招标模板具有较高语义对应，保留为解释，不升级问题。' if template else '片段在表述或顺序不同的情况下仍具有语义对应，需结合自主内容、具体参数和共同来源核实。','semantic_score':round(score,4)}
   decision=adjudication.evaluate(cid,refs,'semantic',payload,templates_refs)
   if decision['decision']=='risk':
    store.publish(cid,rev,job['input_key'],'semantic',payload,refs)
   else:
    # Preserve every evaluated pair in one compact positional catalog; ordinary
    # matches do not need thousands of copies of the same template evidence.
    key=store.dumps([sorted((a['file_id'],b['file_id'])),decision['decision'],decision['reason'],decision['rule_id'],decision['normal_checks'],decision['missing']])
    group=groups.setdefault(key,{'payload':payload,'decision':decision,'pairs':[],'refs':set()})
    group['pairs'].append([a['id'],b['id'],round(score,4)]);group['refs'].update(refs)
   if not template:count+=1
 for key,group in groups.items():
  check();sources=sorted(group['refs']);positions={ref:n for n,ref in enumerate(sources)}
  catalog={'version':'semantic-pairs-v1','sources':sources,'pairs':[[positions[a],positions[b],score] for a,b,score in group['pairs']]}
  evidence=list(dict.fromkeys([*sources,*group['decision']['evidence_ids']]))
  decision={**group['decision'],'evidence_ids':evidence,'fact_key':store.digest(['semantic-group-v1',key])[:32]}
  store.publish(cid,rev,job['input_key'],'semantic',{**group['payload'],'comparison_count':len(catalog['pairs']),'comparison_catalog':catalog},evidence,stable_key=decision['fact_key'],_group_decision=decision)
 return {'semantic':'已按片段检索并形成可追溯候选','semantic_pairs':count,'semantic_scope':'每片段保留最多12个近邻；其余材料仍可由Agent按问题检索，不声称所有语义关系已排除'}

def common_checks(job,check):
 items=index.items(job['case_id'],job['revision'],'text');template_items=[x for x in items if x['role']=='tender_template'];templates=[x['payload']['text'] for x in template_items];count=0
 from backend.material_analysis.adjudication import candidate_pairs
 lookup={x['id']:x for x in items}
 candidates=[{'ref':x['id'],'file_id':x['file_id'],'bidder':x['bidder_id'],'text':x['payload']['text']} for x in items if x['bidder_id'] and not x['payload'].get('is_template')]
 for left_item,right_item in candidate_pairs(candidates,('引用文件','参考编号','原项目名称','适用项目')):
  a,b=lookup[left_item['ref']],lookup[right_item['ref']]
  check()
  if not comparable(a,b):continue
  left,right=a['payload']['text'],b['payload']['text'];special=[];template_refs=[]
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

  is_ocr=any('ocr' in str(v).lower() for item in (a,b) for v in [*item['payload'].get('quality',[]),*item['payload'].get('location',{}).get('quality_flags',[])])
  if special:
   publish(job,'special','不同投标材料存在共同特殊对应','共同对应内容：'+'；'.join(special)+'。'+('（含OCR来源，须对照原图复核）' if is_ocr else '')+'具体异常仍需对照出处，不能仅凭相同就认定异常。',[a['id'],b['id'],*template_refs],shared=special,ocr_unverified=is_ocr);count+=1
 return {'special_pairs':count}

def visual_checks(job,check):
 import numpy as np
 items=index.items(job['case_id'],job['revision'],'region');templates=[x for x in items if x['role']=='tender_template'];count=0;checked=0;skipped_plain=0
 with __import__('backend.db',fromlist=['db']).db() as c:
  from backend.s9.jobs import snapshot
  m=snapshot(c,job['case_id']);lots={x['id']:x['lot_id'] or (m['scope']['lot_id'] if x['bidder_id'] and m['scope']['mode']=='single' else '') for x in m['files']}
 bid_items=[x for x in items if x['role'] in ('bid','quote','supplement') and x['bidder_id'] and lots.get(x['file_id'])]
 # Stage 1: O(N) lightweight visual signature (zero SHA-256 or SIFT in loop).
 lf_cache={}
 def _lf(sha):
  if sha not in lf_cache:
   try:lf_cache[sha]=visual.light_features(sha,verify_hash=False)
   except (ValueError,OSError):lf_cache[sha]=None
  return lf_cache[sha]
 tpl_lf=[(t,lf) for t in templates if (lf:=_lf(t['payload']['image_hash'])) is not None and lf['std']>=8]
 visual_items=[]
 exact_by_hash={}
 for x in bid_items:
  check()
  sha=x['payload']['image_hash'];lf=_lf(sha)
  if lf is None or lf['std']<8:continue
  exact_by_hash.setdefault(sha,[]).append((x,lf))
  if lf['is_plain_text']:
   skipped_plain+=1;continue
  visual_items.append((x,lf))
 # Stage 2: Vectorized candidate pre-filtering (4-rotation pHash + histogram correlation).
 candidate_pairs=[]
 seen_pairs=set()
 # 2a) O(1) exact hash matches across distinct bidders (even if plain-text).
 for sha,group in exact_by_hash.items():
  if len(group)<2:continue
  for (a,la),(b,lb) in itertools.combinations(group,2):
   if a['file_id']==b['file_id'] or a['bidder_id']==b['bidder_id'] or lots.get(a['file_id'])!=lots.get(b['file_id']):continue
   pk=(min(a['id'],b['id']),max(a['id'],b['id']))
   if pk not in seen_pairs:seen_pairs.add(pk);candidate_pairs.append((0,a,b,la,lb))
 # 2b) Matrix-vectorized perceptual + histogram recall on true visual items.
 n_vis=len(visual_items)
 if n_vis>=2:
  pm0=np.stack([lf['pm1'][0] for _,lf in visual_items],axis=0)
  min_dist=np.full((n_vis,n_vis),64.0,dtype=np.float32)
  for r in range(4):
   pmr=np.stack([lf['pm1'][r] for _,lf in visual_items],axis=0)
   d=(64.0-(pm0@pmr.T))*0.5
   np.minimum(min_dist,d,out=min_dist)
  hz=np.stack([lf['hist_z'] for _,lf in visual_items],axis=0)
  hcorr=hz@hz.T
  iu,ju=np.triu_indices(n_vis,k=1)
  mask=(min_dist[iu,ju]<=26.0)|(hcorr[iu,ju]>=0.85)
  for i,j in zip(iu[mask].tolist(),ju[mask].tolist()):
   a,la=visual_items[i];b,lb=visual_items[j]
   if a['file_id']==b['file_id'] or a['bidder_id']==b['bidder_id'] or lots.get(a['file_id'])!=lots.get(b['file_id']):continue
   pk=(min(a['id'],b['id']),max(a['id'],b['id']))
   if pk not in seen_pairs:seen_pairs.add(pk);candidate_pairs.append((float(min_dist[i,j]),a,b,la,lb))
 # Sort closest candidates first; cap geometric verifications to keep large cases bounded.
 candidate_pairs.sort(key=lambda row:row[0])
 MAX_SIFT_VERIFY=4000
 verified_ok={}
 def _verify_once(sha):
  if sha not in verified_ok:verified_ok[sha]=visual.verify_region(sha)
  return verified_ok[sha]
 try:
  for _,a,b,la,lb in candidate_pairs[:MAX_SIFT_VERIFY]:
   check();checked+=1
   sa,sb=a['payload']['image_hash'],b['payload']['image_hash']
   match=visual.compare_pair(sa,sb,la,lb)
   if not match['matched']:continue
   # Stage 3: Verify cryptographic integrity ONLY on confirmed matches before publishing.
   if not (_verify_once(sa) and _verify_once(sb)):continue
   common=any(visual.compare_pair(sa,t['payload']['image_hash'],la,lt)['matched'] and visual.compare_pair(sb,t['payload']['image_hash'],lb,lt)['matched'] for t,lt in tpl_lf if _verify_once(t['payload']['image_hash']))
   refs=[a['id'],b['id']];payload={'title':'两份材料存在图像对应区域','reason':match['record'],'limitations':['不能据此判断印章真伪、同一签字人或共同扫描设备。','公共图件、厂家资料和合法共同来源仍需核查。',*[q for item in (a,b) for q in item['payload'].get('quality',[]) if re.search(r'[\u3400-\u9fff]',q)]],'comparison':match}
   store.publish(job['case_id'],job['revision'],job['input_key'],'visual',{**payload,'public_template':common},refs,state='explained' if common else 'candidate');count+=1
 finally:
  visual.clear_cache()
 return {'visual_pairs':count,'visual_comparisons':checked,'visual_plain_text_skipped':skipped_plain,'visual_scope':'覆盖可提取图像区域，低纹理/纯黑白文字扫描页或无法提取区域不视为已排除'}
