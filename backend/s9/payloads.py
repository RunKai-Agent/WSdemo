"""Immutable deduplicated checkpoint objects; final snapshots include their closure."""
import base64,hashlib,json,zlib
from backend.tools.text_session import memo

def install(c):c.execute('CREATE TABLE IF NOT EXISTS s9_text_objects(id TEXT PRIMARY KEY,payload_json TEXT NOT NULL)')
def put(c,value):
 raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'));key=hashlib.sha256(raw.encode()).hexdigest()
 c.execute('INSERT OR IGNORE INTO s9_text_objects VALUES(?,?)',(key,raw));return {'$ref':key}
def pack_group(c,group):
 metrics=group.get('metrics',{})
 for item in group.get('exclusions',[])+group.get('findings_candidates',[]):
  for field in ('text','normalized_text'):
   text=item.get(field)
   if isinstance(text,str) and len(text)>400:
    ref=memo('payload',('text',text),len(text),lambda text=text:put(c,text))
    if field=='text':item['text_ref']=ref;item['text']=text[:400];item['text_truncated']=True
    else:item[field]=ref
 for side,blocks in metrics.get('source_blocks',{}).items():
  metrics['source_blocks'][side]=[b if '$ref' in b else memo('payload',('source',b['source']),len(b.get('text','')),lambda b=b:put(c,b)) for b in blocks]
 for record in metrics.get('match_catalogs',[]):
  data=record['catalog']
  if '$ref' in data:continue
  def pack():
   if data.get('encoding')=='sparse-v1' and 'data' not in data:
    payload={'format':'sparse-v1','left':data['left'],'right':data['right'],'matches':data['matches']}
   else:payload=json.loads(zlib.decompress(base64.b64decode(data['data'])))
   payload['left']=put(c,payload['left']);payload['right']=put(c,payload['right'])
   return data,put(c,{'catalog_payload':payload})
  _,ref=memo('payload',('catalog',id(data)),len(data.get('data',''))+(len(data.get('left',''))+len(data.get('right','')))*2+len(data.get('matches',[]))*32+100,pack);record['catalog']=ref
 return group

def closure(c,result):
 from backend.s9.control import check
 objects={};visited=set();steps=0
 def walk(value):
  nonlocal steps
  steps+=1
  if steps%256==0:check()
  if isinstance(value,(dict,list,tuple)):
   identity=id(value)
   if identity in visited:return
   visited.add(identity)
  if isinstance(value,dict):
   if set(value)=={'$ref'}:
    key=value['$ref']
    if key not in objects:
     row=c.execute('SELECT payload_json FROM s9_text_objects WHERE id=?',(key,)).fetchone()
     if row is None:raise ValueError('missing immutable text object')
     objects[key]=json.loads(row[0]);walk(objects[key])
   else:
    for v in value.values():walk(v)
  elif isinstance(value,(list,tuple)):
   for v in value:walk(v)
 walk(result['results']);result['text_objects']=objects;result['payload_version']='shared-v1'

def resolve(value,objects):
 if isinstance(value,dict) and set(value)=={'$ref'}:return objects[value['$ref']]
 return value

def catalog(data,objects):
 if '$ref' not in data:return data
 payload=dict(resolve(data,objects)['catalog_payload'])
 payload['left']=resolve(payload['left'],objects);payload['right']=resolve(payload['right'],objects)
 if payload.get('format')=='sparse-v1':return {'encoding':'sparse-v1',**payload}
 raw=zlib.compress(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode())
 return {'encoding':'zlib-json-base64','data':base64.b64encode(raw).decode()}


def full_text(item,objects=None,c=None,normalized=False):
 value=item.get('normalized_text') if normalized else item.get('text_ref') or item.get('text')
 if value is None:value=item.get('text','')
 if isinstance(value,dict) and '$ref' in value:
  key=value['$ref']
  if objects is not None and key in objects:return objects[key]
  if c is not None:return json.loads(c.execute('SELECT payload_json FROM s9_text_objects WHERE id=?',(key,)).fetchone()[0])
  raise ValueError('missing full text reference')
 return value


def dumps_snapshot(result):
 raw=json.dumps(result,ensure_ascii=False,separators=(',',':'))
 if len(raw)<1000000:return raw
 data=raw.encode();compressed=zlib.compress(data)
 groups=result.get('results',[]);complete=all(g.get('contract',{}).get('candidate_count') is not None for g in groups)
 count=len(result.get('text_content_groups',[]))+sum(g['contract']['candidate_count'] for g in groups if g.get('tool')!='compare_documents') if complete else None
 status={'state':('completed_candidates' if count else 'completed_empty') if complete else 'partial','candidate_count':count}
 return json.dumps({'snapshot_encoding':'zlib-base64-v1','result_summary':status,'contract_version':result.get('contract_version'),'snapshot_key':result.get('snapshot_key'),'uncompressed_bytes':len(data),'payload_sha256':hashlib.sha256(data).hexdigest(),'data':base64.b64encode(compressed).decode()},separators=(',',':'))

def loads_snapshot(raw):
 value=json.loads(raw)
 if value.get('snapshot_encoding')!='zlib-base64-v1':return value
 data=zlib.decompress(base64.b64decode(value['data'],validate=True))
 if len(data)!=value['uncompressed_bytes'] or hashlib.sha256(data).hexdigest()!=value['payload_sha256']:raise ValueError('snapshot integrity failure')
 result=json.loads(data)
 if result.get('snapshot_key')!=value.get('snapshot_key'):raise ValueError('snapshot identity failure')
 return result
