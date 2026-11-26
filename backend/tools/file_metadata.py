"""File-declared metadata, separately identifiable from document text."""
import hashlib,json,re
from datetime import datetime, timezone
from itertools import combinations
from backend.db import db
from backend.ingestion.file_metadata import extract_file_metadata, author_key
from .contracts import ToolResult

def _parse_ts(value):
 s=str(value or '').strip()
 if not s:return None
 m=re.match(r'^D:(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})',s)
 if m:
  try:return datetime(*(int(x) for x in m.groups()),tzinfo=timezone.utc)
  except ValueError:return None
 try:
  dt=datetime.fromisoformat(s.replace('Z','+00:00'))
  return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
 except ValueError:return None

def _forensic_id(meta,kind):
 values=(meta.get('forensics') or {}).get('rsids' if kind=='word_rsid' else 'image_hashes',[])
 raw=json.dumps([meta['file_id'],meta['sha256'],meta['parser_version'],kind,values],ensure_ascii=False,separators=(',',':')).encode()
 return f"metadata:{meta['file_id']}:{kind}:{hashlib.sha256(raw).hexdigest()}"

def read_metadata(case_id,file_id):
 from backend.agent.graph import DATA_DIR
 if not re.fullmatch('[a-f0-9]{12}',file_id):return None
 with db() as c:row=c.execute('SELECT f.id,f.name,f.sha,f.kind,m.bidder_id,m.role FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.id=? AND f.case_id=?',(file_id,case_id)).fetchone()
 if not row:return None
 path=DATA_DIR/file_id
 if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(DATA_DIR.resolve()):return None
 from backend.ingestion.limits import file_valid
 if not file_valid(path,row['sha']):return None
 try:parsed=extract_file_metadata(path if row['kind']=='.pdf' else path.read_bytes(),row['kind'])
 except ValueError:return None
 return {'file_id':file_id,'name':row['name'],'sha256':row['sha'],'bidder_id':row['bidder_id'],'role':row['role'],**parsed}

def metadata_id(metadata,key):
 raw=json.dumps([metadata['file_id'],metadata['sha256'],metadata['parser_version'],key,metadata['fields'][key]],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
 return f"metadata:{metadata['file_id']}:{key}:{hashlib.sha256(raw).hexdigest()}"

def read_metadata_source(case_id,eid):
 parts=eid.split(':')
 if len(parts)!=4 or parts[0]!='metadata':return None
 doc=read_metadata(case_id,parts[1])
 if not doc:return None
 key=parts[2]
 if key in ('word_rsid','embedded_image_hash'):
  forensics=doc.get('forensics') or {}
  values=forensics.get('rsids' if key=='word_rsid' else 'image_hashes',[])
  if not values or _forensic_id(doc,key)!=eid:return None
  return {'id':eid,'source_type':'declared_file_metadata','file_id':doc['file_id'],'name':doc['name'],'sha256':doc['sha256'],'bidder_id':doc['bidder_id'],'field':key,'value':f'共 {len(values)} 项取证指纹（示例：{", ".join(values[:4])}）','location':'word/settings.xml + word/document.xml' if key=='word_rsid' else 'word/media/*','parser_version':doc['parser_version']}
 if key not in doc['fields']:return None
 version=doc['parser_version']
 if metadata_id(doc,key)!=eid:
  # Historic Info/core attributes remain independently addressable.
  legacy={**doc,'parser_version':'s7-metadata-1'}
  if doc.get('format')=='.doc' or (key=='author' and doc['fields'][key]['location']=='PDF XMP dc:creator') or metadata_id(legacy,key)!=eid:return None
  version=legacy['parser_version']
 return {'id':eid,'source_type':'declared_file_metadata','file_id':doc['file_id'],'name':doc['name'],'sha256':doc['sha256'],'bidder_id':doc['bidder_id'],'field':key,**doc['fields'][key],'author_sources':doc.get('author_sources',[]),'author_status':doc.get('author_status'),'parser_version':version}

def compare_file_metadata(case_id,docs,revision=0,templates=()):
 data=[];warnings=[];complete=True
 for d in docs:
  if d.get('kind') not in ('.pdf','.xlsx','.docx','.doc'):warnings.append(d['name']+': 格式未提供此项元数据核查');continue
  item=read_metadata(case_id,d['id'])
  if not item:complete=False;warnings.append(d['name']+': 元数据无法读取或原件校验失败');continue
  if item.get('author_status') in ('conflict','unreadable'):complete=False
  item['lot_id']=d.get('lot_id','')
  data.append(item)
 if len(data)<2:return ToolResult(status='needs_input',tool='compare_file_metadata',material_revision=revision,metrics={'files':data},warnings=warnings+['至少需要两份可读取元数据的投标文件'])
 template_authors=set()
 template_rsids=set()
 template_image_hashes=set()
 template_timestamps=[]
 for template in templates:
  meta=read_metadata(case_id,template['id'])
  if not meta:continue
  if meta.get('author_status')=='valid':
   template_authors.add(author_key(meta['fields']['author']['value']))
  f_info=meta.get('forensics') or {}
  template_rsids.update(f_info.get('rsids',[]))
  template_image_hashes.update(f_info.get('image_hashes',[]))
  for tf in ('modified','modification_time','created','creation_time'):
   ts=_parse_ts((meta['fields'].get(tf) or {}).get('value'))
   if ts:template_timestamps.append(ts)
 candidates=[];exclusions=[]
 for a,b in combinations(data,2):
  if not a['bidder_id'] or not b['bidder_id'] or a['bidder_id']==b['bidder_id']:continue
  if a.get('role') not in (None,'bid') or b.get('role') not in (None,'bid'):continue
  if a['lot_id']!=b['lot_id']:continue
  for field in ('author','last_modified_by','creator','producer'):
   x,y=a['fields'].get(field),b['fields'].get(field)
   same=bool(x and y and x['value'].strip() and (author_key(x['value'])==author_key(y['value']) and bool(author_key(x['value'])) if field=='author' else x['value']==y['value']))
   if same or x and y and x['value']==y['value'] and x['value'].strip():
    generic=field in ('creator','producer') or not author_key(x['value'])
    conflict=field=='author' and any(z.get('author_status') in ('conflict','unreadable','missing','default') for z in (a,b))
    item={'field':field,'support_only':True,'value':x['value'],'subjects':[a['bidder_id'],b['bidder_id']],'evidence_ids':[metadata_id(a,field),metadata_id(b,field)],'interpretation':'文件声明字段一致，仅作为辅助依据，不能单独认定共同制作','facts':[{'bidder':z['bidder_id'],'file_id':z['file_id'],'file_name':z.get('name','材料'),'value':z['fields'][field]['value'],'location':z['fields'][field].get('location',''),'evidence_id':metadata_id(z,field)} for z in (a,b)]}
    if field=='author' and not generic and not conflict and a['lot_id']:
     item['manual_author_review']=True
     item['title']='、'.join(item['subjects'])+'的文件声明作者一致'
     item['interpretation']='文件声明作者一致，需核对各原件属性和共同模板等合理解释。'
    if conflict:exclusions.append({**item,'reason':'作者来源冲突或无法核验，不构成一致线索'});continue
    if field=='author' and author_key(x['value']) in template_authors:
     exclusions.append({**item,'reason':'已提供的共同模板声明同一作者，不构成独立作者一致线索'});continue
    if generic:exclusions.append({**item,'reason':'匿名、默认值或通用生成工具一致，不构成风险线索'})
    else:candidates.append(item)
  # P2-1 Digital Forensics: Word rsid editing session fingerprint overlap.
  fa,fb=a.get('forensics') or {},b.get('forensics') or {}
  ra,rb=set(fa.get('rsids',[]))-template_rsids,set(fb.get('rsids',[]))-template_rsids
  if ra and rb:
   shared_r=sorted(ra&rb);union_r=ra|rb;jaccard=len(shared_r)/len(union_r) if union_r else 0.0
   if (len(shared_r)>=5 and jaccard>=0.15) or len(shared_r)>=10:
    candidates.append({'field':'word_rsid','forensic_signal':True,'support_only':True,'subjects':[a['bidder_id'],b['bidder_id']],'value':f'共享 {len(shared_r)} 个非模板 rsid（Jaccard={jaccard:.2f}）','shared_count':len(shared_r),'jaccard':round(jaccard,4),'sample_rsids':shared_r[:8],'title':'、'.join([a['bidder_id'],b['bidder_id']])+'的 Word 编辑会话指纹（rsid）高度重合','interpretation':'两份独立编制的 Word 文档共享大量非模板编辑会话 ID（rsid），提示可能基于同一份编辑底稿修改，需结合正文与模板来源核实。','evidence_ids':[_forensic_id(a,'word_rsid'),_forensic_id(b,'word_rsid')],'facts':[{'bidder':z['bidder_id'],'file_id':z['file_id'],'file_name':z.get('name','材料'),'value':f'{len(shared_r)} 个共享 rsid','location':'word/settings.xml + word/document.xml','evidence_id':_forensic_id(z,'word_rsid')} for z in (a,b)]})
  # P2-1 Digital Forensics: cross-bidder embedded image SHA-256 reuse (excluding template images).
  ia,ib=set(fa.get('image_hashes',[]))-template_image_hashes,set(fb.get('image_hashes',[]))-template_image_hashes
  shared_i=sorted(ia&ib)
  if shared_i:
   candidates.append({'field':'embedded_image_hash','forensic_signal':True,'support_only':True,'subjects':[a['bidder_id'],b['bidder_id']],'value':f'复用 {len(shared_i)} 张完全相同的内嵌图片','shared_count':len(shared_i),'image_hashes':shared_i[:6],'title':'、'.join([a['bidder_id'],b['bidder_id']])+'复用字节完全一致的内嵌图片','interpretation':'两家投标人文档包含哈希完全相同的非模板内嵌图片，需核实是否为公开厂家资料或共同底稿来源。','evidence_ids':[_forensic_id(a,'embedded_image_hash'),_forensic_id(b,'embedded_image_hash')],'facts':[{'bidder':z['bidder_id'],'file_id':z['file_id'],'file_name':z.get('name','材料'),'value':f'共享图片哈希 {shared_i[0][:12]}...','location':'word/media/*','evidence_id':_forensic_id(z,'embedded_image_hash')} for z in (a,b)]})
  # P2-1 Digital Forensics: creation/modification timestamp proximity (<= 10 minutes with matching tool/author).
  for tf_pair in (('modified','modification_time'),('created','creation_time')):
   a_key=next((k for k in tf_pair if k in a['fields']),None)
   b_key=next((k for k in tf_pair if k in b['fields']),None)
   if not a_key or not b_key:continue
   ta,tb=_parse_ts(a['fields'][a_key]['value']),_parse_ts(b['fields'][b_key]['value'])
   if not ta or not tb:continue
   delta=abs((ta-tb).total_seconds())
   near_tpl=any(abs((ta-tt).total_seconds())<=600 or abs((tb-tt).total_seconds())<=600 for tt in template_timestamps)
   same_tool=any(a['fields'].get(k,{}).get('value') and a['fields'].get(k,{}).get('value')==b['fields'].get(k,{}).get('value') for k in ('creator','producer','author','last_modified_by'))
   if delta<=600 and not near_tpl and (same_tool or delta<=300):
    candidates.append({'field':'timestamp_proximity','forensic_signal':True,'support_only':True,'subjects':[a['bidder_id'],b['bidder_id']],'value':f'相差 {int(delta)} 秒（{a["fields"][a_key]["value"]} vs {b["fields"][b_key]["value"]}）','delta_seconds':int(delta),'title':'、'.join([a['bidder_id'],b['bidder_id']])+'的文件生成/修改时间高度邻近','interpretation':'两家投标文件生成或修改时间仅相差数分钟且使用相同生成工具，作为辅助取证线索，需结合内容与报价证据复核。','evidence_ids':[metadata_id(a,a_key),metadata_id(b,b_key)],'facts':[{'bidder':a['bidder_id'],'file_id':a['file_id'],'file_name':a.get('name','材料'),'value':a['fields'][a_key]['value'],'location':a['fields'][a_key].get('location',''),'evidence_id':metadata_id(a,a_key)},{'bidder':b['bidder_id'],'file_id':b['file_id'],'file_name':b.get('name','材料'),'value':b['fields'][b_key]['value'],'location':b['fields'][b_key].get('location',''),'evidence_id':metadata_id(b,b_key)}]})
    break
 grouped={};others=[]
 for candidate in candidates:
  if not candidate.get('manual_author_review'):
   others.append(candidate);continue
  lot=next((d['lot_id'] for d in data if d['file_id']==candidate['facts'][0]['file_id']),'')
  group=grouped.setdefault((lot,author_key(candidate['value'])),candidate)
  group['facts']=list({fact['evidence_id']:fact for fact in group['facts']+candidate['facts']}.values())
  group['subjects']=sorted({fact['bidder'] for fact in group['facts']})
  group['evidence_ids']=[fact['evidence_id'] for fact in group['facts']]
  group['title']='、'.join(group['subjects'])+'的文件声明作者一致'
 candidates=others+list(grouped.values())
 ids=sorted({eid for x in candidates for eid in x['evidence_ids']})
 return ToolResult(status='ok',tool='compare_file_metadata',material_revision=revision,metrics={'files':data},findings_candidates=candidates,exclusions=exclusions,evidence_ids=ids,coverage={'files':len(data),'complete':complete},warnings=warnings+['文件声明属性可修改；具体作者一致也仅是辅助依据，需结合独立业务证据；IP和上传日志未接入'])
