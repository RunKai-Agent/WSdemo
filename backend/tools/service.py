"""Case-scoped adapters from structured document records to deterministic tools."""
import csv, hashlib, io, json, re, uuid
from itertools import combinations
from pathlib import Path
from backend.config import ROOT
from backend.db import db
from .contracts import ToolResult
from .text_compare import compare_documents
from .pricing import compare_quotes
from .entities import extract_links
from .cardinal import screen_history

ROLES={'unconfirmed','tender_template','bid','quote','history','supplement'}

def set_metadata(case_id,file_id,role,bidder_id):
 if role not in ROLES:raise ValueError('材料角色无效')
 if role in {'bid','quote'} and not bidder_id.strip():raise ValueError('投标文件或报价材料必须绑定投标人')
 bidder_id=bidder_id.strip()[:100]
 with db() as c:
  row=c.execute('SELECT id FROM files WHERE id=? AND case_id=?',(file_id,case_id)).fetchone()
  if not row:raise LookupError('材料不存在')
  current=c.execute('SELECT role,bidder_id FROM document_metadata WHERE file_id=?',(file_id,)).fetchone()
  if not current or (current['role'],current['bidder_id'] or '')!=(role,bidder_id):
   c.execute('UPDATE document_metadata SET role=?,bidder_id=? WHERE file_id=?',(role,bidder_id or None,file_id))
   c.execute('UPDATE document_versions SET role=?,bidder_id=? WHERE file_id=?',(role,bidder_id or None,file_id))
   c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
   revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
   c.execute('INSERT INTO material_role_history(file_id,case_id,old_role,old_bidder,new_role,new_bidder,revision) VALUES(?,?,?,?,?,?,?)',(file_id,case_id,current['role'] if current else None,current['bidder_id'] if current else None,role,bidder_id or None,revision))
 return {'role':role,'bidder_id':bidder_id or None}

def _evidence(c,case_id,file_id,location,excerpt):
 payload=json.dumps([file_id,location,excerpt],ensure_ascii=False,sort_keys=True,separators=(',',':')); digest=hashlib.sha256(payload.encode()).hexdigest();eid=digest[:24]
 c.execute('INSERT OR IGNORE INTO evidence_records(id,case_id,file_id,source_location,excerpt,content_hash) VALUES(?,?,?,?,?,?)',(eid,case_id,file_id,json.dumps(location,ensure_ascii=False),excerpt,digest))
 return eid

def load_case(case_id):
 with db() as c:
  case=c.execute('SELECT id FROM cases WHERE id=?',(case_id,)).fetchone()
  if not case:raise LookupError('项目不存在')
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone();revision=rev['revision'] if rev else 0
  rows=c.execute('''SELECT f.id,f.name,f.sha,f.kind,m.role,m.bidder_id,p.blocks_json,p.cells_json FROM files f JOIN document_metadata m ON m.file_id=f.id LEFT JOIN document_parses p ON p.file_id=f.id WHERE f.case_id=? ORDER BY f.id''',(case_id,)).fetchall()
  docs=[]
  for r in rows:
   d=dict(r);d['blocks']=[];d['cells']=[]
   if r['blocks_json'] is not None and r['role'] in ('tender_template','bid','quote','history'):
    block_values=json.loads(r['blocks_json']);cell_values=json.loads(r['cells_json'])
    d['parse_limit_exceeded']=len(block_values)>1000 or len(cell_values)>10000
    if d['parse_limit_exceeded']:
     d.pop('blocks_json',None);d.pop('cells_json',None);docs.append(d);continue
    for b in block_values:
     loc={'page':b.get('page'),'bbox':b.get('bbox'),'line':b.get('line'),'method':b.get('method'),'quality_flags':b.get('quality_flags',[])}
     eid=_evidence(c,case_id,r['id'],loc,b.get('text',''))
     d['blocks'].append({'text':b.get('text',''),'source':eid,'location':loc})
    for cell in cell_values:
     loc={'sheet':cell['sheet'],'row':cell['row'],'column':cell['column'],'address':cell['address'],'quality_flags':cell.get('quality_flags',[])}
     cell['source']=_evidence(c,case_id,r['id'],loc,str(cell.get('raw','')));d['cells'].append(cell)
   d.pop('blocks_json',None);d.pop('cells_json',None);docs.append(d)
 return revision,docs

def quote_rows(doc):
 sheets={}
 for cell in doc['cells']:sheets.setdefault(cell['sheet'],{}).setdefault(cell['row'],{})[cell['column']]=cell
 result=[];warnings=[]
 names={'清单编码':'code','规格':'spec','单位':'unit','报价':'amount','数量':'quantity','币种':'currency','税口径':'tax_basis','类别':'category'}
 for sheet,rows in sheets.items():
  headers={};bad=False
  for col,cell in rows.get(1,{}).items():
   key=names.get(cell['raw'].strip())
   if key in headers:bad=True
   if key:headers[key]=col
  required={'code','spec','unit','amount','currency','tax_basis'}
  if bad or not required.issubset(headers):warnings.append(f'{sheet}: 标题缺失或重复，未比较');continue
  for num,row in sorted(rows.items()):
   if num==1:continue
   value={key:row.get(col,{}).get('value') or '' for key,col in headers.items()}
   value['source']=row.get(headers['amount'],{}).get('source','')
   value['formula_unverified']='formula_requires_verification' in row.get(headers['amount'],{}).get('quality_flags',[])
   result.append(value)
 return result,warnings

def cached_result(tool,arguments,revision):
 # Dependency inputs include all sources, their roles and the algorithm version.
 functions={'compare_documents':compare_documents,'analyze_quote_pattern':compare_quotes,'extract_and_link_entities':extract_links,'screen_history':screen_history}
 key=hashlib.sha256(json.dumps(['p7-cache-v2',tool,arguments],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 with db() as c:row=c.execute('SELECT result_json FROM deterministic_cache WHERE cache_key=?',(key,)).fetchone()
 if row:
  result=ToolResult.model_validate(json.loads(row['result_json']));result.material_revision=revision;return result
 result=functions[tool](*arguments,revision)
 data=json.dumps(result.model_dump(),ensure_ascii=False)
 if len(data.encode())<=1000000:
  with db() as c:
   c.execute('INSERT OR IGNORE INTO deterministic_cache(cache_key,result_json) VALUES(?,?)',(key,data))
   c.execute('DELETE FROM deterministic_cache WHERE cache_key IN (SELECT cache_key FROM deterministic_cache ORDER BY rowid DESC LIMIT -1 OFFSET 200)')
 return result

def screen_case(case_id):
 revision,docs=load_case(case_id);results=[];warnings=[]
 too_large=[d['name'] for d in docs if d.get('parse_limit_exceeded')]
 if too_large:warnings.append('解析块或单元格超出分析上限，未分析：'+', '.join(too_large))
 unassigned=[d['name'] for d in docs if d['role']=='unconfirmed']
 if unassigned:warnings.append('以下材料角色未确认：'+', '.join(unassigned))
 templates=[b for d in docs if d['role']=='tender_template' for b in d['blocks']]
 bids=[d for d in docs if d['role']=='bid' and d['bidder_id']]
 if len(bids)>6:
  results.append(ToolResult(status='partial',tool='compare_documents',material_revision=revision,warnings=['投标材料超过6份的演示上限，未执行全文比较']).model_dump())
  bids=[]
 if len(bids)<2:results.append(ToolResult(status='needs_input',tool='compare_documents',material_revision=revision,warnings=['至少需要两份绑定投标人的投标文件']).model_dump())
 for a,b in combinations(bids,2):
  if a['bidder_id']==b['bidder_id']:continue
  r=cached_result('compare_documents',[a['blocks'],b['blocks'],templates],revision);r.inputs={'a':a['id'],'b':b['id']};r.evidence_ids=sorted({m[k] for m in r.findings_candidates for k in ('left','right')} | {e[k] for e in r.exclusions for k in ('document','template')});results.append(r.model_dump())
 quotes=[d for d in docs if d['role']=='quote' and d['bidder_id']]
 if len(quotes)>6:
  results.append(ToolResult(status='partial',tool='analyze_quote_pattern',material_revision=revision,warnings=['报价材料超过6份的演示上限，未执行报价比较']).model_dump())
  quotes=[]
 if len(quotes)<2:results.append(ToolResult(status='needs_input',tool='analyze_quote_pattern',material_revision=revision,warnings=['至少需要两份绑定投标人的报价材料']).model_dump())
 for a,b in combinations(quotes,2):
  if a['bidder_id']==b['bidder_id']:continue
  ra,wa=quote_rows(a);rb,wb=quote_rows(b);r=cached_result('analyze_quote_pattern',[ra,rb],revision);r.inputs={'a':a['id'],'b':b['id']};r.warnings.extend(wa+wb);r.evidence_ids=sorted({v[k] for v in r.metrics.get('items',[]) for k in ('a_source','b_source')});results.append(r.model_dump())
 if bids:
  r=cached_result('extract_and_link_entities',[bids],revision);r.evidence_ids=sorted({e for v in r.findings_candidates for e in v['sources']});results.append(r.model_dump())
 else:results.append(ToolResult(status='needs_input',tool='extract_and_link_entities',material_revision=revision,warnings=['没有绑定投标人的材料']).model_dump())
 histories=[d for d in docs if d['role']=='history']
 if not histories:results.append(cached_result('screen_history',[''],revision).model_dump())
 for d in histories:
  if not d['cells']:
   results.append(ToolResult(status='needs_input',tool='screen_history',material_revision=revision,inputs={'file_id':d['id']},warnings=['历史材料缺少可用的结构化单元格，请先解析']).model_dump());continue
  fid=d['id'];path=ROOT/'data'/fid
  if not re.fullmatch('[a-f0-9]{12}',fid) or path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=d['sha']:
   results.append(ToolResult(status='error',tool='screen_history',warnings=['历史文件缺失或哈希不符']).model_dump());continue
  if d['kind']!='.csv':results.append(ToolResult(status='needs_input',tool='screen_history',warnings=['历史数据需要UTF-8 CSV']).model_dump());continue
  try:r=cached_result('screen_history',[path.read_text(encoding='utf-8-sig')],revision)
  except UnicodeError:r=ToolResult(status='error',tool='screen_history',warnings=['历史文件不是UTF-8'])
  r.inputs={'file_id':fid}
  flagged={f['project_id'] for f in r.findings_candidates}
  project_column=next((c['column'] for c in d['cells'] if c['row']==1 and c['raw'].strip()=='project_id'),None)
  flagged_rows={c['row'] for c in d['cells'] if c['column']==project_column and c['raw'].strip() in flagged}
  r.evidence_ids=[c['source'] for c in d['cells'] if c['row'] in flagged_rows]
  for finding in r.findings_candidates:
   rows={c['row'] for c in d['cells'] if c['column']==project_column and c['raw'].strip()==finding['project_id']}
   finding['evidence_ids']=[c['source'] for c in d['cells'] if c['row'] in rows]
  results.append(r.model_dump())
 labels={}
 for d in docs:
  for block in d['blocks']:
   loc=block['location'];suffix=(f"第{loc['page']}页" if loc.get('page') else f"第{loc['line']}行" if loc.get('line') else '原文')
   labels[block['source']]=d['name']+' · '+suffix
  for cell in d['cells']:labels[cell['source']]=d['name']+' · '+cell['sheet']+'!'+cell['address']
 for result in results:
  result['evidence_summaries']=[{'id':eid,'label':labels.get(eid,'来源')} for eid in result.get('evidence_ids',[])[:20]]
 return {'case_id':case_id,'material_revision':revision,'results':results,'warnings':warnings,'notice':'结果是待人工核查线索，不构成串通认定'}
