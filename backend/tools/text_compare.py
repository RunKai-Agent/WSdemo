"""Bounded literal comparison with auditable offsets and template exclusions."""
from difflib import SequenceMatcher
from .contracts import ToolResult

MIN_MATCH=30
MAX_BLOCK_CHARS=2000
MAX_COMPARISONS=300

def normalize(text):
 chars=[]; offsets=[]
 for i,ch in enumerate(text):
  if not ch.isspace():
   for unit in ch.lower(): chars.append(unit);offsets.append(i)
 return ''.join(chars),offsets

def intervals(text,other):
 return [(m.a,m.a+m.size,m.b,m.b+m.size) for m in SequenceMatcher(None,text,other,autojunk=False).get_matching_blocks() if m.size>=MIN_MATCH]

def compare_documents(a,b,templates=(),revision=0):
 if not a or not b:return ToolResult(status='needs_input',tool='compare_documents',warnings=['需要两份已解析材料'])
 if not templates:return ToolResult(status='needs_input',tool='compare_documents',warnings=['请指定已确认的招标模板后再比较'])
 if any(not any(normalize(x.get('text',''))[0] for x in group) for group in (a,b,templates)):return ToolResult(status='needs_input',tool='compare_documents',warnings=['投标材料或模板缺少可用文本'])
 if any(len(str(x.get('text','')))>MAX_BLOCK_CHARS for x in [*a,*b,*templates]):return ToolResult(status='partial',tool='compare_documents',warnings=['存在超过限制的文字块，未执行全量比较'],coverage={'complete':False})
 pairs=len(a)*len(b)+(len(a)+len(b))*len(templates)
 if pairs>MAX_COMPARISONS:return ToolResult(status='partial',tool='compare_documents',warnings=['比较组合超过上限，未执行全量比较'],coverage={'complete':False,'pairs':pairs})
 norm={id(x):normalize(x.get('text','')) for x in [*a,*b,*templates]}
 workload=sum(len(norm[id(x)][0])*len(norm[id(y)][0]) for x in a for y in b)+sum(len(norm[id(x)][0])*len(norm[id(y)][0]) for x in [*a,*b] for y in templates)
 if workload>2000000:return ToolResult(status='partial',tool='compare_documents',warnings=['文字比较量超过本地安全上限，未执行全量比较'],coverage={'complete':False,'character_pairs':workload})
 template_masks={}
 template_evidence=[]
 for x in [*a,*b]:
  txt,_=norm[id(x)];mask=set()
  for t in templates:
   tt,_=norm[id(t)]
   for i,j,k,l in intervals(txt,tt):
    mask.update(range(i,j));template_evidence.append({'document':x['source'],'template':t['source'],'text':txt[i:j]})
  template_masks[id(x)]=mask
 covered={id(x):set() for x in [*a,*b]}; matches=[]
 for left in a:
  lt,lmap=norm[id(left)]
  for right in b:
   rt,rmap=norm[id(right)]
   for i,j,k,l in intervals(lt,rt):
    covered[id(left)].update(range(i,j));covered[id(right)].update(range(k,l))
    novel=sum(1 for p in range(j-i) if i+p not in template_masks[id(left)] and k+p not in template_masks[id(right)])
    matches.append({'left':left['source'],'right':right['source'],'left_span':[lmap[i],lmap[j-1]+1],'right_span':[rmap[k],rmap[l-1]+1],'text':left['text'][lmap[i]:lmap[j-1]+1],'length':j-i,'novel_characters':novel})
 metrics={}
 for label,items in [('a',a),('b',b)]:
  total=sum(len(norm[id(x)][0]) for x in items)
  raw=sum(len(covered[id(x)]) for x in items)
  novelty=sum(len(covered[id(x)]-template_masks[id(x)]) for x in items)
  metrics[label]={'effective_characters':total,'matched_characters':raw,'raw_coverage':raw/total if total else None,'non_template_characters':novelty,'non_template_coverage':novelty/total if total else None}
 candidates=[m for m in matches if m['novel_characters']>=MIN_MATCH]
 return ToolResult(status='ok',tool='compare_documents',material_revision=revision,metrics=metrics,findings_candidates=candidates,exclusions=template_evidence,coverage={'complete':True,'pairs_checked':pairs},warnings=['文本一致仅为线索，需人工复核'])
