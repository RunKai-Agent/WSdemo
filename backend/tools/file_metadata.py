"""File-declared metadata, separately identifiable from document text."""
import hashlib,json,re
from itertools import combinations
from backend.db import db
from backend.ingestion.file_metadata import extract_file_metadata
from .contracts import ToolResult

def read_metadata(case_id,file_id):
 from backend.agent.graph import DATA_DIR
 if not re.fullmatch('[a-f0-9]{12}',file_id):return None
 with db() as c:row=c.execute('SELECT f.id,f.name,f.sha,f.kind,m.bidder_id,m.role FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.id=? AND f.case_id=?',(file_id,case_id)).fetchone()
 if not row:return None
 path=DATA_DIR/file_id
 if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(DATA_DIR.resolve()):return None
 raw=path.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=row['sha']:return None
 try:parsed=extract_file_metadata(raw,row['kind'])
 except ValueError:return None
 return {'file_id':file_id,'name':row['name'],'sha256':row['sha'],'bidder_id':row['bidder_id'],'role':row['role'],**parsed}

def metadata_id(metadata,key):
 raw=json.dumps([metadata['file_id'],metadata['sha256'],metadata['parser_version'],key,metadata['fields'][key]],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
 return f"metadata:{metadata['file_id']}:{key}:{hashlib.sha256(raw).hexdigest()}"

def read_metadata_source(case_id,eid):
 parts=eid.split(':')
 if len(parts)!=4 or parts[0]!='metadata':return None
 doc=read_metadata(case_id,parts[1])
 if not doc or parts[2] not in doc['fields'] or metadata_id(doc,parts[2])!=eid:return None
 return {'id':eid,'source_type':'declared_file_metadata','file_id':doc['file_id'],'name':doc['name'],'sha256':doc['sha256'],'field':parts[2],**doc['fields'][parts[2]],'parser_version':doc['parser_version']}

def compare_file_metadata(case_id,docs,revision=0):
 data=[];warnings=[]
 for d in docs:
  if d.get('kind') not in ('.pdf','.xlsx','.docx'):warnings.append(d['name']+': 格式未提供此项元数据核查');continue
  item=read_metadata(case_id,d['id'])
  if not item:warnings.append(d['name']+': 元数据无法读取或原件校验失败');continue
  data.append(item)
 if len(data)<2:return ToolResult(status='needs_input',tool='compare_file_metadata',material_revision=revision,metrics={'files':data},warnings=warnings+['至少需要两份可读取元数据的投标文件'])
 candidates=[];exclusions=[]
 for a,b in combinations(data,2):
  if not a['bidder_id'] or a['bidder_id']==b['bidder_id']:continue
  for field in ('author','last_modified_by','creator','producer'):
   x,y=a['fields'].get(field),b['fields'].get(field)
   if x and y and x['value'].strip() and x['value']==y['value']:
    generic=field in ('creator','producer') or x['value'].strip().casefold() in {'anonymous','unknown','none','null','n/a','admin','administrator','user','用户','匿名','未知','作者','default','microsoft office user','windows user','python-openpyxl'}
    item={'field':field,'support_only':True,'value':x['value'],'subjects':[a['bidder_id'],b['bidder_id']],'evidence_ids':[metadata_id(a,field),metadata_id(b,field)],'interpretation':'文件声明字段一致，仅作为辅助依据，不能单独认定共同制作'}
    if generic:exclusions.append({**item,'reason':'匿名、默认值或通用生成工具一致，不构成风险线索'})
    else:candidates.append(item)
 ids=sorted({eid for x in candidates for eid in x['evidence_ids']})
 return ToolResult(status='ok',tool='compare_file_metadata',material_revision=revision,metrics={'files':data},findings_candidates=candidates,exclusions=exclusions,evidence_ids=ids,coverage={'files':len(data)},warnings=warnings+['文件声明属性可修改；具体作者一致也仅是辅助依据，需结合独立业务证据；IP和上传日志未接入'])
