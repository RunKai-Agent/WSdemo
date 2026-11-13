"""Immutable snapshot pagination, canonical content groups and original sources."""
import base64,json
from backend.db import db
from backend.s9.results import VERSION,digest
from backend.s9.payloads import loads_snapshot
from backend.tools.text_catalog import read_catalog
from backend.tools.text_sources import prepare_text


def snapshot(case_id,key):
 with db() as c:
  row=c.execute('SELECT result_json FROM screen_runs WHERE case_id=? AND (snapshot_key=? OR id=?) ORDER BY rowid DESC LIMIT 1',(case_id,key,key)).fetchone()
  current=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
 if not row:raise LookupError('初筛快照不存在')
 value=loads_snapshot(row[0])
 if value.get('contract_version')!=VERSION:raise ValueError('历史快照没有完整分组契约，请重新初筛；历史记录保留')
 from backend.s9.jobs import rules_key
 return value,not current or current[0]!=value['material_revision'] or value.get('input_rules_key')!=rules_key()

def cursor_encode(context,state):return base64.urlsafe_b64encode(json.dumps([context,state],separators=(',',':')).encode()).decode()
def cursor_decode(context,cursor,default):
 if not cursor:return default
 try:
  owner,state=json.loads(base64.urlsafe_b64decode(cursor));assert owner==context
  assert isinstance(state,list) and all(isinstance(n,int) and n>=0 for n in state)
  return state
 except Exception:raise ValueError('分页游标无效或不属于该快照')

class Directory:
 def __init__(self,result,with_nodes=True):
  self.result=result;self.entries=[];self.domains={};self.files={};prepared={};decoded={}
  from backend.s9.payloads import resolve,catalog as shared_catalog
  objects=result.get('text_objects',{})
  for group in result['results']:
   if group.get('tool')!='compare_documents' or group.get('status')!='ok':continue
   source={k:[resolve(b,objects) for b in blocks] for k,blocks in group.get('metrics',{}).get('source_blocks',{}).items()};runs={};identities={}
   for side in ('a','b'):
    identity=tuple(b['source'] for b in source.get(side,[]));identities[side]=identity
    if identity not in prepared:prepared[identity]=prepare_text(source.get(side,[]))['runs']
    runs[side]=prepared[identity]
   for p in group.get('contract',{}).get('parties',[]):self.files[p['file_id']]=p
   for record in group.get('metrics',{}).get('match_catalogs',[]):
    if record['scope']!='non_template':continue
    if with_nodes:
     identity=record['id']
     duplicate=identity in decoded
     if not duplicate:
      catalog=read_catalog(shared_catalog(record['catalog'],objects));nodes=catalog.content_nodes();by_length={}
      for node in nodes:by_length.setdefault(node[0],[]).append(node)
      decoded[identity]=(catalog,nodes,by_length)
     else:catalog,nodes,by_length=decoded[identity]
     self.entries.append({'group':group,'record':record,'catalog':catalog,'nodes':nodes,'lengths':by_length,'duplicate':duplicate})
    for side,label in [('a','left'),('b','right')]:
     for occurrence in record[label+'_occurrences']:
      run=runs[side][occurrence['run']];identity=(identities[side],occurrence['run']);domain=self.domains.setdefault(identity,{'run':run,'ranges':[]})
      domain['ranges'].append(occurrence['normalized_span'])
  for domain in self.domains.values():
   merged=[]
   for start,end in sorted(domain['ranges']):
    if merged and start<=merged[-1][1]:merged[-1][1]=max(end,merged[-1][1])
    else:merged.append([start,end])
   domain['ranges']=merged
 def canonical(self,index,text):
  for entry in self.entries[:index]:
   if entry.get('duplicate'):continue
   for n,_,_,pos in entry['lengths'].get(len(text),[]):
    if entry['catalog'].left[pos:pos+n]==text:return False
  return True
 def text(self,entry,node):
  n,_,_,pos=node;return entry['catalog'].left[pos:pos+n]
 def find(self,group_id,reference=''):
  if reference:
   state=cursor_decode(self.result['snapshot_key']+':reference',reference,[])
   try:
    text=self.text(self.entries[state[0]],self.entries[state[0]]['nodes'][state[1]])
    if digest(['literal-content-v4',text])!=group_id:raise ValueError()
    return text
   except Exception:raise ValueError('内容引用无效')
  for index,entry in enumerate(self.entries):
   for node in entry['nodes']:
    text=self.text(entry,node)
    if digest(['literal-content-v4',text])==group_id and self.canonical(index,text):return text
  raise LookupError('内容组不存在')
 def documents(self,text):
  ids=set()
  for domain in self.domains.values():
   run=domain['run']
   for start,end in domain['ranges']:
    pos=run.text.find(text,start,end)
    if pos>=0:
     fid=run.origins[pos].file_id
     if fid:ids.add(fid)
     break
  return [self.files.get(fid,{'file_id':fid}) for fid in sorted(ids)]
 def groups(self,cursor='',limit=20):
  if not 1<=limit<=100:raise ValueError('每页应为1至100组')
  context=self.result['snapshot_key']+':groups';state=cursor_decode(context,cursor,[0,0])
  if len(state)!=2:raise ValueError('分页游标无效')
  i,j=state;items=[];continuation=None
  while i<len(self.entries):
   entry=self.entries[i]
   if entry.get('duplicate'):i+=1;j=0;continue
   while j<len(entry['nodes']):
    node=entry['nodes'][j];text=self.text(entry,node);j+=1
    if not self.canonical(i,text):continue
    if len(items)==limit:continuation=cursor_encode(context,[i,j-1]);break
    items.append({'id':digest(['literal-content-v4',text]),'reference':cursor_encode(self.result['snapshot_key']+':reference',[i,j-1]),'length':len(text),'preview':text[:200],'preview_truncated':len(text)>200,'documents':self.documents(text)})
   if continuation:break
   i+=1;j=0
  return {'items':items,'next_cursor':continuation,'complete':continuation is None,'count':len(items)}
 def occurrences(self,group_id,cursor='',limit=20,reference=''):
  if not 1<=limit<=100:raise ValueError('每页应为1至100处')
  text=self.find(group_id,reference);context=self.result['snapshot_key']+':positions:'+group_id;state=cursor_decode(context,cursor,[0,0,0]);items=[];continuation=None
  if len(state)!=3:raise ValueError('分页游标无效')
  d,r,p=state;domains=list(self.domains.values())
  while d<len(domains):
   domain=domains[d];run=domain['run']
   while r<len(domain['ranges']):
    start,end=domain['ranges'][r];pos=run.text.find(text,max(start,p),end)
    if pos<0:r+=1;p=0;continue
    if len(items)==limit:continuation=cursor_encode(context,[d,r,pos]);break
    spans=run.locate(pos,pos+len(text));items.append({'normalized_span':[pos,pos+len(text)],'sources':spans,'documents':[self.files.get(fid,{'file_id':fid}) for fid in dict.fromkeys(s.get('file_id') for s in spans) if fid]});p=pos+1
   if continuation:break
   d+=1;r=0;p=0
  return {'group_id':group_id,'preview':text[:200],'length':len(text),'items':items,'next_cursor':continuation,'complete':continuation is None,'count':len(items)}

 def content_sources(self,text):
  """Exact union of source spans for a displayed content, with linear KMP scans."""
  prefix=[0]*len(text)
  for i in range(1,len(text)):
   j=prefix[i-1]
   while j and text[i]!=text[j]:j=prefix[j-1]
   if text[i]==text[j]:j+=1
   prefix[i]=j
  spans=[]
  from backend.s9.control import check
  for domain in self.domains.values():
   run=domain['run'];covered=[]
   for start,end in domain['ranges']:
    j=0
    for i in range(start,end):
     if i%2048==0:check()
     c=run.text[i]
     while j and c!=text[j]:j=prefix[j-1]
     if c==text[j]:j+=1
     if j==len(text):
      lo=i-j+1;hi=i+1
      if covered and lo<=covered[-1][1]:covered[-1][1]=max(hi,covered[-1][1])
      else:covered.append([lo,hi])
      j=prefix[j-1]
   for start,end in covered:spans.extend(run.locate(start,end))
  return spans
