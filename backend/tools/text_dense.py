"""Canonical grouped comparison for all inputs, without occurrence products."""
import itertools
from backend.s9.control import check
from .text_sources import SourceText,prepare_text,VERSION
from .text_index import fingerprint_index,exact_catalog
from .contracts import ToolResult
from .text_session import memo
from .text_sparse import build_sparse
from .text_index import key as index_key


def compare_grouped(a,b,templates,revision,prepared=None,source_inputs=None):
 prepared=prepared or {k:prepare_text(v) for k,v in [('a',a),('b',b),('templates',templates)]}
 runs={k:p['runs'] for k,p in prepared.items()};catalogs=[];exclusions=[];candidates=[];cache_hits=0;checked=0;indexes={};registered=set()
 def index(run,role):
  nonlocal cache_hits
  identity=(run.text,role)
  ref_identity=(id(run),role)
  if ref_identity not in registered:
   def build_index():return run,fingerprint_index(run.text,role,run.locate(0,len(run.text)))
   _,(value,key,hit)=memo('run_index',(role,id(run)),len(run.text),build_index); indexes[identity]=(value,key);cache_hits+=int(hit);registered.add(ref_identity)
  return indexes[identity][0]
 for side in ('a','b','templates'):
  for run in runs[side]:index(run,'template' if side=='templates' else 'bid')
 def shared(x,y,role):return not index(x,'bid').keys().isdisjoint(index(y,role))
 def exact(left,right,role='bid'):
  def build():
   cat=build_sparse(left.text,right.text,index(left,'bid'),index(right,role))
   return (cat,index_key('sparse-v1',left.text,right.text),False) if cat is not None else exact_catalog(left.text,right.text)
  return memo('exact',('adaptive',left.text,right.text),(len(left.text)+len(right.text))*12,build)
 def groups(items):
  result={}
  for identity,run,start in items:result.setdefault(run.text,[]).append((identity,run,start))
  return result
 def group_record(scope,cat,identity,left,right):
  record={'id':identity,'scope':scope,'catalog':cat.compact(),
   'left_occurrences':[{'run':i,'normalized_span':[start,start+len(run.text)]} for i,run,start in left],
   'right_occurrences':[{'run':i,'normalized_span':[start,start+len(run.text)]} for i,run,start in right]}
  catalogs.append(record);return record
 raw_coverage={k:[[] for r in runs[k]] for k in ('a','b')}
 masks={k:[bytearray(len(r.text)) for r in runs[k]] for k in ('a','b')}
 # Templates have their own fingerprint namespace and exact evidence catalog.
 template_groups=groups([(i,run,0) for i,run in enumerate(runs['templates'])])
 for side in ('a','b'):
  built=False
  def template_side():
   nonlocal cache_hits,checked,built
   built=True;saved_checked=checked
   saved_catalogs,saved_exclusions=len(catalogs),len(exclusions)
   bid_groups=groups([(i,run,0) for i,run in enumerate(runs[side])])
   for left in bid_groups.values():
    run=left[0][1]
    for right in template_groups.values():
     check()
     template=right[0][1]
     if not shared(run,template,'template'):continue
     cat,identity,hit=exact(run,template,'template');cache_hits+=int(hit);checked+=1
     witness=cat.longest()
     if witness is None:continue
     group_record('template_'+side,cat,identity,left,right)
     for i,_,_ in left:
      for start,end in cat.coverage(0):masks[side][i][start:end]=b'\1'*(end-start)
     x,y,u,v=witness
     ts=[span for _,t,_ in right for span in t.locate(u,v)]
     for _,r,_ in left:
      ds=r.locate(x,y)
      for span in ds:
       exclusions.append({'document':span['source'],'template':ts[0]['source'],'text':run.text[x:y],
        'document_sources':ds,'template_sources':ts,'catalog_id':identity,'scope':side,'representative':True,'complete_occurrences_in_catalog':True})
   return masks[side],catalogs[saved_catalogs:],exclusions[saved_exclusions:],checked-saved_checked,tuple(runs[side]+runs['templates'])
  cache_key=(side,tuple(id(r) for r in runs[side]),tuple(id(r) for r in runs['templates']))
  mask,records,excluded,verified,retained=memo('template',cache_key,sum(len(r.text) for r in runs[side]),template_side)
  masks[side]=mask
  if not built:catalogs.extend(records);exclusions.extend(excluded);checked+=verified
 for scope in ('raw','non_template'):
  inputs={}
  for side in ('a','b'):
   def segment_side():
    items=[]
    for i,run in enumerate(runs[side]):
     if scope=='raw' or not any(masks[side][i]):items.append((i,run,0));continue
     start=0;mask=masks[side][i]
     while start<len(mask):
      if mask[start]:start+=1;continue
      end=start+1
      while end<len(mask) and not mask[end]:end+=1
      if end-start>=30:items.append((i,SourceText(run.text[start:end],run.origins[start:end]),start))
      start=end
    return groups(items)
   inputs[side]=memo('segments',(scope,tuple(id(r) for r in runs[side]),tuple(id(r) for r in runs['templates'])),sum(len(r.text) for r in runs[side]),segment_side)
  for left in inputs['a'].values():
   for right in inputs['b'].values():
    check()
    la,rb=left[0][1],right[0][1]
    if not shared(la,rb,'bid'):continue
    cat,identity,hit=exact(la,rb);cache_hits+=int(hit);checked+=1
    witness=cat.longest()
    if witness is None:continue
    group_record(scope,cat,identity,left,right)
    if scope=='raw':
     for side,occurrences,num in [('a',left,0),('b',right,1)]:
      for i,run,start in occurrences:
       for x,y in cat.coverage(num):raw_coverage[side][i].append([start+x,start+y])
     continue
    # One family with a complete suffix/LCP directory; all content nodes and
    # all occurrences are retained, not Top-K or probabilistic truncation.
    x,y,u,v=witness;ls=la.locate(x,y);rs=rb.locate(u,v)
    all_sources=[]
    for occurrences,num in [(left,0),(right,1)]:
     cover=cat.coverage(num)
     for _,run,_ in occurrences:
      for start,end in cover:all_sources.extend(s['source'] for s in run.locate(start,end))
    original_blocks={v['source']:v for values in (source_inputs or {'a':a,'b':b,'templates':templates}).values() for v in values}
    # A small representative may be rendered as independently qualified source
    # blocks. This preserves review identity without duplicating cross-line
    # findings. The authoritative catalog still retains the unsplit interval.
    boundaries={0,y-x}
    if y-x<=4000 and len(left)==1 and len(right)==1:
     for run,start,end in [(la,x,y),(rb,u,v)]:
      for n in range(start+1,end):
       if run.origins[n].source!=run.origins[n-1].source:boundaries.add(n-start)
    cuts=sorted(boundaries)
    parts=list(zip(cuts,cuts[1:]))
    if any(end-start<30 for start,end in parts):parts=[(0,y-x)]
    for begin,end in parts:
     part_x,part_y=x+begin,x+end;part_u,part_v=u+begin,u+end
     ls=la.locate(part_x,part_y);rs=rb.locate(part_u,part_v)
     lspan=[min(s['start'] for s in ls if s['source']==ls[0]['source']),max(s['end'] for s in ls if s['source']==ls[0]['source'])]
     rspan=[min(s['start'] for s in rs if s['source']==rs[0]['source']),max(s['end'] for s in rs if s['source']==rs[0]['source'])]
     display=original_blocks[ls[0]['source']]['text'][lspan[0]:lspan[1]] if len({s['source'] for s in ls})==1 else la.text[part_x:part_y]
     sources=list(dict.fromkeys(s['source'] for s in ls+rs)) if len(parts)>1 else list(dict.fromkeys(all_sources))
     candidates.append({'left':ls[0]['source'],'right':rs[0]['source'],'left_span':lspan,
      'right_span':rspan,'left_sources':ls,'right_sources':rs,
      'sources':sources,'text':display,'normalized_text':la.text[part_x:part_y],'length':end-begin,'novel_characters':end-begin,'longest_non_template_run':end-begin,
      'cross_block':len({s['source'] for s in ls})>1 or len({s['source'] for s in rs})>1,
      'grouped_occurrences':True,'catalog_id':identity,'catalog_scope':'non_template','catalog_witness':[part_x,part_y,part_u,part_v],'complete_occurrences':True})

 metrics={'match_catalogs':catalogs,'source_blocks':(source_inputs or {'a':a,'b':b,'templates':templates}) if catalogs else {},'index_cache_hits':cache_hits}
 evidence_ids=set()
 for side in ('a','b'):
  total=sum(len(r.text) for r in runs[side]);raw=novel=0
  for run,intervals,mask in zip(runs[side],raw_coverage[side],masks[side]):
   merged=[]
   for start,end in sorted(intervals):
    if merged and start<=merged[-1][1]:merged[-1][1]=max(end,merged[-1][1])
    else:merged.append([start,end])
   for start,end in merged:
    raw+=end-start;novel+=end-start-sum(mask[start:end]);evidence_ids.update(s['source'] for s in run.locate(start,end))
  metrics[side]={'effective_characters':total,'matched_characters':raw,'raw_coverage':raw/total if total else None,'non_template_characters':novel,'non_template_coverage':novel/total if total else None}
 for exclusion in exclusions:evidence_ids.update(s['source'] for s in exclusion['template_sources'])
 return ToolResult(status='ok',version='s9-7-adaptive',evidence_ids=sorted(evidence_ids),tool='compare_documents',material_revision=revision,metrics=metrics,findings_candidates=candidates,exclusions=exclusions,
  coverage={'complete':True,'cross_block_complete':True,'exact_catalogs_checked':checked,'normalization_version':VERSION,'source_boundaries':{k:p['boundaries'] for k,p in prepared.items()},'source_marks':{k:p['marks'] for k,p in prepared.items()},'source_exclusions':{k:p['exclusions'] for k,p in prepared.items()},'occurrences_complete':True,'representation':'lossless suffix/LCP content nodes; positions shared in suffix array'},
  warnings=['文本一致仅为线索，需人工复核','全部重复位置以压缩目录保留；候选文案为每组代表片段']+(['阅读顺序、换页或表格边界已列明；未跨这些边界拼接比较'] if any(p['boundaries'] for p in prepared.values()) else []))


def catalog_page(result,scope,identity,offset=0,limit=100):
 """Bounded read of an exact catalog. UI/API pagination is owned by S9-4."""
 from .text_catalog import read_catalog
 if offset<0 or not 1<=limit<=1000:raise ValueError('invalid page')
 record=next(x for x in result.metrics['match_catalogs'] if x['scope']==scope and x['id']==identity)
 cat=read_catalog(record['catalog']);iterator=itertools.islice(cat.matches(),offset,offset+limit+1);items=list(iterator)
 from .text_sources import prepare_text
 scope_sides=('a','b') if scope in ('raw','non_template') else (scope.removeprefix('template_'),'templates')
 runs=[prepare_text(result.metrics['source_blocks'][side])['runs'] for side in scope_sides]
 mapped=[]
 for x,y,u,v in items[:limit]:
  entry={'span':[x,y,u,v]}
  for side,(start,end) in enumerate(((x,y),(u,v))):
   label='left' if side==0 else 'right'
   entry[label+'_occurrences']=[{'run':occ['run'],'sources':runs[side][occ['run']].locate(occ['normalized_span'][0]+start,occ['normalized_span'][0]+end)} for occ in record[label+'_occurrences']]
  mapped.append(entry)
 return {'items':mapped,'next_offset':offset+limit if len(items)>limit else None}
