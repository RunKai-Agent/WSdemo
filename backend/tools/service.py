"""Case-scoped adapters from structured document records to deterministic tools."""
import csv, hashlib, io, json, re, uuid
from itertools import combinations
from pathlib import Path
from backend.config import ROOT
from backend.db import db
from .contracts import ToolResult
from .text_compare import compare_documents
from .pricing import compare_quotes
from .quote_diagnostics import party
from .entities import extract_links
from .cardinal import screen_history
from .company_references import inspect_company_mentions
from .file_metadata import compare_file_metadata

ROLES={'unconfirmed','tender_template','bid','quote','history','supplement'}

def set_metadata(case_id,file_id,role,bidder_id,quote_basis=None):
 from backend.demo.service import guard as guard_demo
 guard_demo(case_id)
 if role not in ROLES:raise ValueError('材料角色无效')
 if role in {'bid','quote'} and not bidder_id.strip():raise ValueError('投标文件或报价材料必须绑定投标人')
 if quote_basis not in (None,'','unit_price','line_total'):raise ValueError('报价口径无效')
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
  if quote_basis is not None:
   previous=c.execute('SELECT basis FROM quote_basis_history WHERE file_id=? ORDER BY id DESC LIMIT 1',(file_id,)).fetchone()
   if (previous['basis'] if previous else '') != quote_basis:
    c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,))
    rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
    c.execute('INSERT INTO quote_basis_history(file_id,case_id,basis,revision) VALUES(?,?,?,?)',(file_id,case_id,quote_basis,rev))
 return {'role':role,'bidder_id':bidder_id or None,'quote_basis':quote_basis}

def _evidence(c,case_id,file_id,location,excerpt):
 payload=json.dumps([file_id,location,excerpt],ensure_ascii=False,sort_keys=True,separators=(',',':')); digest=hashlib.sha256(payload.encode()).hexdigest();eid=digest[:24]
 c.execute('INSERT OR IGNORE INTO evidence_records(id,case_id,file_id,source_location,excerpt,content_hash) VALUES(?,?,?,?,?,?)',(eid,case_id,file_id,json.dumps(location,ensure_ascii=False),excerpt,digest))
 return eid

def _load_case(case_id, file_ids=None):
 with db() as c:
  case=c.execute('SELECT id FROM cases WHERE id=?',(case_id,)).fetchone()
  if not case:raise LookupError('项目不存在')
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone();revision=rev['revision'] if rev else 0
  rows=c.execute('''SELECT f.id,f.name,f.sha,f.kind,m.role,m.bidder_id,p.blocks_json,p.cells_json,p.quality_json FROM files f JOIN document_metadata m ON m.file_id=f.id LEFT JOIN document_parses p ON p.file_id=f.id WHERE f.case_id=? ORDER BY f.id''',(case_id,)).fetchall()
  from backend.ingestion.lot_scope import project_scope
  scope=project_scope(c,case_id)
  docs=[]
  for r in rows:
   if file_ids is not None and r['id'] not in file_ids:continue
   from backend.s9.control import check
   check()
   d=dict(r);d['case_id']=case_id;lot=c.execute('SELECT lot_id FROM s8_document_lots WHERE case_id=? AND file_id=? ORDER BY id DESC LIMIT 1',(case_id,r['id'])).fetchone();d['lot_id']=lot['lot_id'] if lot else (scope['lot_id'] if scope['mode']=='single' and r['role'] in ('bid','quote') else '');d['blocks']=[];d['cells']=[];d['quality_flags']=json.loads(r['quality_json']) if r['quality_json'] else []
   qb=c.execute('SELECT basis,revision FROM quote_basis_history WHERE file_id=? ORDER BY id DESC LIMIT 1',(r['id'],)).fetchone()
   d['quote_basis']=qb['basis'] if qb else '';d['quote_basis_revision']=qb['revision'] if qb else None
   d['quote_reviews']=[dict(q) for q in c.execute('SELECT row_id,revision,status,payload_json FROM ocr_quote_reviews WHERE case_id=? AND file_id=? AND revision<=? AND revision=(SELECT MAX(q2.revision) FROM ocr_quote_reviews q2 WHERE q2.case_id=? AND q2.file_id=? AND q2.row_id=ocr_quote_reviews.row_id AND q2.revision<=?)',(case_id,r['id'],revision,case_id,r['id'],revision))]
   if r['blocks_json'] is not None and r['role'] in ('tender_template','bid','quote','history','supplement'):
    block_values=json.loads(r['blocks_json']);cell_values=json.loads(r['cells_json'])
    # Import limits bound file size/pages/cells. Never discard accepted parses
    # based on PDF rectangle count: all tools and Agent share these sources.
    d['parse_limit_exceeded']=False
    for b in block_values:
     loc={'page':b.get('page'),'bbox':b.get('bbox'),'line':b.get('line'),'method':b.get('method'),'quality_flags':b.get('quality_flags',[])}
     if b.get('role') in ('header','footer'):
      loc['role']=b['role']
      if b.get('exclude_from_comparison'):loc['exclude_from_comparison']=True
     eid=_evidence(c,case_id,r['id'],loc,b.get('text',''))
     d['blocks'].append({'text':b.get('text',''),'source':eid,'location':loc,'file_id':r['id'],'layout':{key:b[key] for key in ('flow_section','sheet','row','column','table_id','table_row','table_column','role','exclude_from_comparison') if key in b}})
    for cell in cell_values:
     loc={'sheet':cell['sheet'],'row':cell['row'],'column':cell['column'],'address':cell['address'],'quality_flags':cell.get('quality_flags',[])}
     cell['source']=_evidence(c,case_id,r['id'],loc,str(cell.get('raw','')));d['cells'].append(cell)
   d.pop('blocks_json',None);d.pop('cells_json',None);docs.append(d)
   c.commit();check()
 return revision,docs

def load_case(case_id,file_ids=None):
 from .text_session import memo,active
 if not active():return _load_case(case_id,file_ids)
 revision,docs=memo('documents',case_id,lambda value:sum(len(b.get('text','')) for d in value[1] for b in d['blocks']),lambda:_load_case(case_id))
 return revision,[d for d in docs if file_ids is None or d['id'] in file_ids]

def quote_rows(doc):
 from .quote_diagnostics import party
 file=party(doc)
 if doc.get('kind') in ('.pdf','.png','.jpg','.jpeg'):
  from backend.agent.graph import verify_id
  result=[];warnings=[];hashes={}
  for review in doc.get('quote_reviews',[]):
   if review['status']!='confirmed':warnings.append('存在未确认的图片报价行');continue
   payload=json.loads(review['payload_json']);fields=payload.get('fields',{})
   required={'code','spec','unit','quantity','amount','currency','tax_basis','price_basis'}
   if set(fields)!=required or any(not v.get('value','').strip() or not verify_id(doc['case_id'],v.get('evidence_id',''),hashes) for v in fields.values()):warnings.append('报价确认来源无效或字段不完整');continue
   value={k:v['value'] for k,v in fields.items()};value['source']=fields['amount']['evidence_id'];value['field_sources']={k:v['evidence_id'] for k,v in fields.items()};value['review_revision']=review['revision'];value['ocr_unverified']=False
   value.update(file=file,row_id=review['row_id'],basis_origin='manual_visual_review',basis_annotation_revision=review['revision'])
   result.append(value)
  if not result:warnings.append('图片或扫描件报价未确认，不能计算')
  return result,warnings
 sheets={}
 for cell in doc['cells']:sheets.setdefault(cell['sheet'],{}).setdefault(cell['row'],{})[cell['column']]=cell
 result=[];warnings=[]
 names={
  '清单编码':'code','项目编码':'code','编码':'code','序号':'code','编号':'code',
  '名称':'name','项目名称':'name','清单名称':'name','设备名称':'name','材料名称':'name','品名':'name','报价内容':'name','材料、设施所属房间名称':'name','货物名称':'name','服务名称':'name',
  '规格':'spec','规格型号':'spec','型号':'spec','技术参数':'spec',
  '单位':'unit','计量单位':'unit',
  '报价':'legacy_amount',
  '单价':'unit_price','综合单价':'unit_price','含税单价':'unit_price','不含税单价':'unit_price',
  '合价':'line_total','含税总价':'line_total','总价':'line_total','金额':'line_total','小计':'line_total',
  '报价口径':'price_basis','数量':'quantity','币种':'currency','税口径':'tax_basis','税率':'tax_basis','类别':'category'
 }
 def _norm_header(raw_label):
  s=re.sub(r'\s+','',str(raw_label or ''))
  s=re.sub(r'[（(](?:元|万元|%|人民币)[）)]$','',s)
  return s
 for sheet,rows in sheets.items():
  header_row_num=None;headers={};bad=False
  for candidate_row in sorted(rows)[:10]:
   cand={};cand_bad=False
   for col,cell in rows.get(candidate_row,{}).items():
    key=names.get(_norm_header(cell['raw']))
    if key in cand:cand_bad=True
    if key:cand[key]=col
   cand_prices=[key for key in ('unit_price','line_total','legacy_amount') if key in cand]
   if cand_prices and not cand_bad and len(cand)>=2:
    header_row_num=candidate_row;headers=cand;bad=False;break
   if candidate_row==1:
    headers=cand;bad=cand_bad
  required={'code','spec','unit','currency','tax_basis'}
  prices=[key for key in ('unit_price','line_total','legacy_amount') if key in headers]
  if bad or not prices or header_row_num is None or ('legacy_amount' in prices and len(prices)>1):
   warnings.append(f'{sheet}: 标题缺失、重复或报价列不明确，未比较');continue
  price='unit_price' if ('unit_price' in prices and 'line_total' in prices) else prices[0]
  # Infer currency / tax_basis ONLY from this price column's own header (including any contiguous N-level
  # sub-header cells in this column) or explicit table-wide title/footer notes — never bleeding from sibling columns.
  raw_price_hdr=str(rows.get(header_row_num,{}).get(headers[price],{}).get('raw',''))
  code_col=headers.get('code')
  code_hdr=str(rows.get(header_row_num,{}).get(code_col,{}).get('raw','') or '').strip() if code_col is not None else ''
  sub_header_rows=set()
  for rnum in sorted(r for r in rows if header_row_num<r<=header_row_num+4):
   rdict=rows[rnum]
   has_num_or_formula=any(re.fullmatch(r'-?\d+(?:\.\d+)?',str(rdict.get(headers[p],{}).get('value') or '').strip()) or str(rdict.get(headers[p],{}).get('raw') or '').strip().startswith('=') for p in prices)
   code_val=str(rdict.get(code_col,{}).get('raw') or '').strip() if code_col is not None else ''
   if not has_num_or_formula and (not code_val or code_val==code_hdr) and any(str(c.get('raw') or '').strip() for c in rdict.values()):
    sub_header_rows.add(rnum)
    own_sub=str(rdict.get(headers[price],{}).get('raw') or '').strip()
    if own_sub:raw_price_hdr=raw_price_hdr+' '+own_sub
   else:
    break
  sibling_price_cols={headers[p] for p in prices if p!=price}
  note_texts=[]
  for rnum,rdict in rows.items():
   if rnum==header_row_num or rnum in sub_header_rows:continue
   if rnum<header_row_num:
    note_texts.extend(str(c.get('raw','')) for c in rdict.values())
   elif not str(rdict.get(headers[price],{}).get('value') or '').strip():
    row_line=' '.join(str(c.get('raw','')) for col,c in rdict.items() if col not in sibling_price_cols)
    if re.search(r'注[:：]|说明[:：]|备注[:：]|此价格|本表|报价.*(?:含税|不含税|增值税)|含增值税|均(?:为)?(?:含税|不含税)',row_line):
     note_texts.append(row_line)
  sheet_notes=' '.join(note_texts)
  inferred_currency=('CNY(万元)' if re.search(r'[（(]万元[）)]',raw_price_hdr) else 'CNY' if re.search(r'[（(]元[）)]|人民币|RMB|CNY',raw_price_hdr,re.I) else '')
  inferred_tax=('不含税' if '不含税' in raw_price_hdr else '含税' if '含税' in raw_price_hdr else '不含税' if '不含税' in sheet_notes else '含税' if re.search(r'含税|含增值税',sheet_notes) else '')
  for num,row in sorted(rows.items()):
   if num<=header_row_num or num in sub_header_rows:continue
   value={key:row.get(col,{}).get('value') if row.get(col,{}).get('value') is not None else '' for key,col in headers.items()}
   # Fallback spec to name when industry table uses 序号 + 名称 + 单位 + 数量 + 单价 + 合价 without a separate 规格 column.
   if 'spec' not in headers and value.get('name'):
    value['spec']=value['name']
   if not str(value.get('currency') or '').strip() and inferred_currency:
    value['currency']=inferred_currency
   if not str(value.get('tax_basis') or '').strip() and inferred_tax:
    value['tax_basis']=inferred_tax
   value['raw']=str(row.get(headers[price],{}).get('raw') or '')
   value['amount']=value.pop(price)
   basis={'unit_price':'unit_price','line_total':'line_total'}.get(price)
   declared=str(value.get('price_basis') or '').strip()
   explicit={'单价':'unit_price','合价':'line_total'}.get(declared,declared)
   header_basis=basis
   if declared:basis=explicit
   elif price=='legacy_amount':basis=doc.get('quote_basis','')
   value.update(price_basis=basis or '',basis_origin='row_declaration' if declared else 'column_header' if header_basis else 'file_annotation' if basis else 'unknown',basis_annotation_revision=doc.get('quote_basis_revision') if not declared and not header_basis else None,basis_header_conflict=bool(header_basis and declared and explicit!=header_basis))
   value['source']=row.get(headers[price],{}).get('source','')
   value.update(file=file,row_id=f'{sheet}:{num}',location={'sheet':sheet,'row':num},field_sources={key:row.get(col,{}).get('source','') for key,col in headers.items()},missing_fields=[key for key in required if key not in headers])
   value['field_sources']['amount']=value['field_sources'].pop(price,'')
   flags=row.get(headers[price],{}).get('quality_flags',[])
   amt_str=str(value.get('amount') if value.get('amount') is not None else '').strip()
   has_cached_number=bool(amt_str and not amt_str.startswith('=') and re.fullmatch(r'-?\d+(?:\.\d+)?',amt_str))
   value['formula_unverified']=('formula_requires_verification' in flags) and not has_cached_number
   value['ocr_unverified']=bool(set(flags)&{'verify_ocr','ocr_requires_review'})
   result.append(value)
 return result,warnings

def quote_counterevidence(case_id):
 with db() as c:
  rows=c.execute("SELECT q.code,q.spec,q.unit,q.evidence_id,q.note FROM quote_counterevidence q JOIN evidence_records e ON e.id=q.evidence_id JOIN files f ON f.id=e.file_id JOIN document_metadata m ON m.file_id=f.id WHERE q.case_id=? AND e.case_id=? AND m.role IN ('tender_template','supplement') ORDER BY q.revision",(case_id,case_id)).fetchall()
  candidates=[dict(r) for r in rows]
 from backend.agent.graph import verify_id
 hashes={}
 return [item for item in candidates if verify_id(case_id,item['evidence_id'],hashes)]

def apply_quote_counterevidence(rows, counter):
 result=[]
 for row in rows:
  item=dict(row);matches=[v for v in counter if (v['code'],v['spec'],v['unit'])==(item.get('code'),item.get('spec'),item.get('unit'))]
  if matches:item['counterevidence']=matches
  result.append(item)
 return result

def cached_result(tool,arguments,revision,context=None):
 # Dependency inputs include all sources, their roles and the algorithm version.
 functions={'compare_documents':compare_documents,'analyze_quote_pattern':compare_quotes,'extract_and_link_entities':extract_links,'screen_history':screen_history}
 from backend.tools.pricing import rule_config
 config=rule_config() if tool=='analyze_quote_pattern' else None
 key=hashlib.sha256(json.dumps([('p7-cache-v11-history-patterns' if tool=='screen_history' else 'p7-cache-v12-full-parses'),tool,config,arguments,context],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 with db() as c:row=c.execute('SELECT result_json FROM deterministic_cache WHERE cache_key=?',(key,)).fetchone()
 if row:
  result=ToolResult.model_validate(json.loads(row['result_json']));result.material_revision=revision;return result
 result=functions[tool](*arguments,revision,**({'parties':context} if tool=='analyze_quote_pattern' else {}))
 result.material_revision=revision
 data=json.dumps(result.model_dump(),ensure_ascii=False)
 if len(data.encode())<=1000000:
  with db() as c:
   c.execute('INSERT OR IGNORE INTO deterministic_cache(cache_key,result_json) VALUES(?,?)',(key,data))
   c.execute('DELETE FROM deterministic_cache WHERE cache_key IN (SELECT cache_key FROM deterministic_cache ORDER BY rowid DESC LIMIT -1 OFFSET 200)')
 return result

def confirmed_company_names(case_id,documents=None):
 from backend.agent.graph import verify_id
 with db() as c:rows=c.execute("SELECT n.bidder_id,n.name,n.evidence_id FROM confirmed_bidder_names n JOIN evidence_records e ON e.id=n.evidence_id JOIN document_metadata m ON m.file_id=e.file_id WHERE n.case_id=? AND m.role='bid' AND m.bidder_id=n.bidder_id ORDER BY n.revision",(case_id,)).fetchall()
 result={};hashes={}
 for row in rows:
  if verify_id(case_id,row['evidence_id'],hashes):result.setdefault(row['bidder_id'],[]).append({'name':row['name'],'evidence_id':row['evidence_id'],'origin':'manual'})
 with db() as c:auto=c.execute("SELECT n.bidder_id,n.name,n.evidence_id,n.label_evidence_id FROM auto_bidder_names n JOIN evidence_records e ON e.id=n.evidence_id JOIN document_metadata m ON m.file_id=e.file_id WHERE n.case_id=? AND m.role='bid' AND m.bidder_id=n.bidder_id ORDER BY n.revision",(case_id,)).fetchall()
 for row in auto:
  if verify_id(case_id,row['evidence_id'],hashes) and (not row['label_evidence_id'] or verify_id(case_id,row['label_evidence_id'],hashes)) and not any(x['name']==row['name'] and x['evidence_id']==row['evidence_id'] for x in result.get(row['bidder_id'],[])):
   result.setdefault(row['bidder_id'],[]).append({'name':row['name'],'evidence_id':row['evidence_id'],'label_evidence_id':row['label_evidence_id'],'origin':'automatic'})
 # Older uploads/manual role bindings may have no auto-name record. Recover
 # only an exact, source-bound owner field, never infer identity from filename alone.
 from backend.ingestion.auto_label import propose
 for doc in documents if documents is not None else load_case(case_id)[1]:
  owner=doc.get('bidder_id')
  if doc.get('role')!='bid' or not owner or result.get(owner):continue
  proposal=propose(doc['name'],{'blocks':doc['blocks'],'cells':doc['cells']})
  if proposal['role']!='bid' or proposal['bidder_id']!=owner:continue
  for block in doc['blocks']:
   if block.get('location',{}).get('method')=='ocr':continue
   text=block['text']
   if any(x in text for x in ('业绩','联合体','采购人','招标人','分包','其他投标人')):continue
   if re.fullmatch(r'(?:投标人名称|投标单位名称|投标单位|编制单位)\s*[:：]?\s*'+re.escape(owner),text.strip()) and verify_id(case_id,block['source'],hashes):
    result[owner]=[{'name':owner,'evidence_id':block['source'],'origin':'automatic'}];break
 return result

def confirmed_company_identifiers(case_id):
 from backend.agent.graph import verify_id
 with db() as c:rows=c.execute("SELECT n.bidder_id,n.identifier,n.evidence_id FROM confirmed_bidder_identifiers n JOIN evidence_records e ON e.id=n.evidence_id JOIN document_metadata m ON m.file_id=e.file_id WHERE n.case_id=? AND m.role='bid' AND m.bidder_id=n.bidder_id ORDER BY n.revision",(case_id,)).fetchall()
 result={};hashes={}
 for row in rows:
  if verify_id(case_id,row['evidence_id'],hashes):result.setdefault(row['bidder_id'],[]).append({'identifier':row['identifier'],'evidence_id':row['evidence_id']})
 with db() as c:auto=c.execute("SELECT n.bidder_id,n.identifier,n.evidence_id,n.name_evidence_id,n.label_evidence_id FROM auto_bidder_identifiers n JOIN evidence_records e ON e.id=n.evidence_id JOIN document_metadata m ON m.file_id=e.file_id WHERE n.case_id=? AND m.role='bid' AND m.bidder_id=n.bidder_id ORDER BY n.revision",(case_id,)).fetchall()
 for row in auto:
  manual=result.get(row['bidder_id'],[])
  if manual and any(x['identifier']!=row['identifier'] for x in manual):continue
  if verify_id(case_id,row['evidence_id'],hashes) and verify_id(case_id,row['name_evidence_id'],hashes) and (not row['label_evidence_id'] or verify_id(case_id,row['label_evidence_id'],hashes)) and not any(x['identifier']==row['identifier'] and x['evidence_id']==row['evidence_id'] for x in manual):
   result.setdefault(row['bidder_id'],[]).append({'identifier':row['identifier'],'evidence_id':row['evidence_id'],'origin':'automatic'})
 return result

def assemble_screen(case_id, text_results=None):
 from .source_verification import session
 with session():return _assemble_screen(case_id,text_results)

def _assemble_screen(case_id, text_results=None):
 revision,docs=load_case(case_id);results=[];warnings=[]
 for doc in docs:
  if 'mixed_pdf_image_unchecked' in doc['quality_flags']:warnings.append(doc['name']+': 混合PDF中部分图片无法识别，覆盖不完整')
  if 'image_quality_unverified' in doc['quality_flags']:warnings.append(doc['name']+': 图片清晰度或识别质量待人工核验')
  if 'docx_images_unchecked' in doc['quality_flags']:warnings.append(doc['name']+': Word 中部分图片无法识别，请人工核验')
  if 'docx_tracked_changes_unchecked' in doc['quality_flags']:warnings.append(doc['name']+': Word 存在未接受的修订内容，请人工核验')
 too_large=[d['name'] for d in docs if d.get('parse_limit_exceeded')]
 if too_large:warnings.append('解析块或单元格超出分析上限，未分析：'+', '.join(too_large))
 unassigned=[d['name'] for d in docs if d['role']=='unconfirmed']
 if unassigned:warnings.append('以下材料角色未确认：'+', '.join(unassigned))
 templates=[b for d in docs if d['role']=='tender_template' for b in d['blocks']]
 bids=[d for d in docs if d['role']=='bid' and d['bidder_id']]
 if text_results is not None:
  results.extend(text_results)
 else:
  if len(bids)<2:results.append(ToolResult(status='needs_input',tool='compare_documents',material_revision=revision,warnings=['至少需要两份绑定投标人的投标文件']).model_dump())
  for a,b in combinations(bids,2):
   if a['bidder_id']==b['bidder_id']:continue
   if not a['lot_id'] or not b['lot_id'] or a['lot_id']!=b['lot_id']:
    results.append(ToolResult(status='needs_input',tool='compare_documents',inputs={'a':a['id'],'b':b['id']},material_revision=revision,warnings=['材料标段未确认或不一致，未进行跨材料比较']).model_dump());continue
   r=cached_result('compare_documents',[a['blocks'],b['blocks'],templates],revision);r.inputs={'a':a['id'],'b':b['id']};results.append(r.model_dump())
 quotes=[d for d in docs if d['role']=='quote' and d['bidder_id']]
 if len(quotes)<2:results.append(ToolResult(status='needs_input',tool='analyze_quote_pattern',material_revision=revision,warnings=['至少需要两份绑定投标人的报价材料']).model_dump())
 for a,b in combinations(quotes,2):
  if a['bidder_id']==b['bidder_id']:continue
  if not a['lot_id'] or not b['lot_id'] or a['lot_id']!=b['lot_id']:
   results.append(ToolResult(status='needs_input',tool='analyze_quote_pattern',inputs={'a':a['id'],'b':b['id']},warnings=['报价材料标段未确认或不一致，未进行报价比较']).model_dump());continue
  ra,wa=quote_rows(a);rb,wb=quote_rows(b);counter=quote_counterevidence(case_id);ra=apply_quote_counterevidence(ra,counter);rb=apply_quote_counterevidence(rb,counter);r=cached_result('analyze_quote_pattern',[ra,rb],revision,context={'a':party(a),'b':party(b)});r.inputs={'a':a['id'],'b':b['id']};r.warnings.extend(wa+wb);results.append(r.model_dump())
 if len(quotes)>=3:
  from .pricing import analyze_multi_party_quotes
  from decimal import Decimal
  # Only auto-extract control price when single-lot AND tender template specifies one unique limit amount.
  quote_lots={q.get('lot_id') for q in quotes if q.get('lot_id')}
  control_price=None;control_price_source=''
  if len(quote_lots)==1:
   cp_found={}
   cp_re=re.compile(r'(?:最高(?:投标)?限价|招标控制价|控制价)[：:\s]*(?:人民币)?\s*([\d,]+(?:\.\d+)?)\s*(万元|元)?')
   for blk in templates:
    for cp_match in cp_re.finditer(str(blk.get('text',''))):
     try:
      cp_val=Decimal(cp_match.group(1).replace(',',''))
      if cp_match.group(2)=='万元':cp_val*=Decimal('10000')
      if cp_val>0:cp_found.setdefault(cp_val,str(blk.get('source','') or ''))
     except Exception:pass
   if len(cp_found)==1:
    control_price,control_price_source=next(iter(cp_found.items()))
  mp_groups=[{'bidder_id':q['bidder_id'],'lot_id':q['lot_id'],'rows':quote_rows(q)[0]} for q in quotes]
  mp_res=analyze_multi_party_quotes(mp_groups,revision,control_price=control_price,control_price_source=control_price_source)
  if mp_res.findings_candidates:results.append(mp_res.model_dump())
 if len(bids)>=2:
  from .text_advanced import detect_paraphrase_and_rare_terms
  adv_text=detect_paraphrase_and_rare_terms(bids,templates,revision)
  if adv_text.findings_candidates:results.append(adv_text.model_dump())
 if any(d.get('kind') in ('.pdf','.xlsx','.docx','.doc') for d in bids):results.append(compare_file_metadata(case_id,bids,revision,[d for d in docs if d['role']=='tender_template']).model_dump())
 if bids:
  names=confirmed_company_names(case_id,docs)
  company=inspect_company_mentions(bids,names,revision);company.evidence_ids=sorted({eid for f in company.findings_candidates+company.exclusions for eid in f.get('evidence_ids',[])})
  results.append(company.model_dump())
 if bids:
  r=cached_result('extract_and_link_entities',[bids],revision);r.evidence_ids=sorted({e for v in r.findings_candidates for e in v['sources']});results.append(r.model_dump())
 else:results.append(ToolResult(status='needs_input',tool='extract_and_link_entities',material_revision=revision,warnings=['没有绑定投标人的材料']).model_dump())
 if len(bids)>=2 or len(quotes)>=2:
  from .entity_graph import build_entity_graph
  eg=build_entity_graph(docs,results,revision)
  if eg.findings_candidates:results.append(eg.model_dump())
 histories=[d for d in docs if d['role']=='history']
 if not histories:results.append(cached_result('screen_history',[''],revision).model_dump())
 for d in histories:
  if not d['cells']:
   results.append(ToolResult(status='needs_input',tool='screen_history',material_revision=revision,inputs={'file_id':d['id']},warnings=['历史材料缺少可用的结构化单元格，请先解析']).model_dump());continue
  fid=d['id'];path=ROOT/'data'/fid
  from backend.ingestion.limits import file_valid
  if not re.fullmatch('[a-f0-9]{12}',fid) or not file_valid(path,d['sha']):
   results.append(ToolResult(status='error',tool='screen_history',warnings=['历史文件缺失或哈希不符']).model_dump());continue
  if d['kind']!='.csv':results.append(ToolResult(status='needs_input',tool='screen_history',warnings=['历史数据需要UTF-8 CSV']).model_dump());continue
  try:r=cached_result('screen_history',[path.read_text(encoding='utf-8-sig')],revision)
  except UnicodeError:r=ToolResult(status='error',tool='screen_history',warnings=['历史文件不是UTF-8'])
  r.inputs={'file_id':fid}
  flagged={pid for f in r.findings_candidates for pid in f.get('project_ids',[f['project_id']])}
  project_column=next((c['column'] for c in d['cells'] if c['row']==1 and c['raw'].strip()=='project_id'),None)
  flagged_rows={c['row'] for c in d['cells'] if c['column']==project_column and c['raw'].strip() in flagged}
  r.evidence_ids=[c['source'] for c in d['cells'] if c['row'] in flagged_rows]
  for finding in r.findings_candidates:
   rows={c['row'] for c in d['cells'] if c['column']==project_column and c['raw'].strip() in finding.get('project_ids',[finding['project_id']])}
   finding['evidence_ids']=[c['source'] for c in d['cells'] if c['row'] in rows]
   bidder_column=next((c['column'] for c in d['cells'] if c['row']==1 and c['raw'].strip()=='bidder_id'),None)
   finding.setdefault('subjects',sorted({c['raw'].strip() for c in d['cells'] if c['row'] in rows and c['column']==bidder_column}))
  results.append(r.model_dump())
 from backend.tools.s8_identity import records_for_case,screen_people,extract_people
 from backend.tools.s8_mixed import inspect_mixed_documents
 from backend.agent.graph import verify_id
 verified_hashes={}
 verified_bids=[{**d,'blocks':[b for b in d['blocks'] if verify_id(case_id,b['source'],verified_hashes)],'cells':[cell for cell in d['cells'] if verify_id(case_id,cell['source'],verified_hashes)]} for d in bids]
 records=records_for_case(case_id)
 seen={(r['bidder_id'],r['source_id'],r['role']) for r in records}
 records.extend(r for r in extract_people(verified_bids) if (r['bidder_id'],r['source_id'],r['role']) not in seen)
 for kind in ('handler','management'):
  results.append(screen_people(records,kind,revision).model_dump())
 source_lots={item['source']:doc['lot_id'] for doc in verified_bids for item in doc['blocks']+doc['cells']}
 scoped_names={bidder:[{**item,'lot_id':source_lots.get(item['evidence_id'],'')} for item in items] for bidder,items in confirmed_company_names(case_id,docs).items()}
 scoped_identifiers={bidder:[{**item,'lot_id':source_lots.get(item['evidence_id'],'')} for item in items] for bidder,items in confirmed_company_identifiers(case_id).items()}
 mixed=inspect_mixed_documents(verified_bids,scoped_names,revision,require_lot=True,identifiers=scoped_identifiers).model_dump()
 if any(item.get('origin')=='automatic' for items in scoped_names.values() for item in items):mixed['warnings'].append('部分主体名称来自自动提取，需核对原文')
 results.append(mixed)
 from backend.tools.deposits import screen as screen_deposits
 deposit=screen_deposits(verified_bids,revision)
 if deposit['status']!='needs_input' or deposit['exclusions']:results.append(deposit)
 from backend.tools.business_screen import business_screen
 business=business_screen(case_id,revision)
 if business['inputs'] or business['status']!='needs_input':results.append(business)
 labels={}
 for d in docs:
  for block in d['blocks']:
   loc=block['location'];suffix=(f"第{loc['page']}页" if loc.get('page') else f"第{loc['line']}行" if loc.get('line') else '原文')
   labels[block['source']]=d['name']+' · '+suffix
  for cell in d['cells']:labels[cell['source']]=d['name']+' · '+cell['sheet']+'!'+cell['address']
 for result in results:
  result['material_revision']=revision
  result['evidence_summaries']=[{'id':eid,'label':labels.get(eid,'业务记录' if eid.startswith('business:') else '来源')} for eid in result.get('evidence_ids',[])[:20]]
 from backend.tools.procurement_scope import detect
 context=detect(docs)
 if any(not verify_id(case_id,eid,verified_hashes) for eid in context['evidence_ids']):context={'regime':'unknown','method':'unknown','evidence_ids':[],'origin':'invalid_source','legal_finding':False}
 return {'procurement_context':context,'case_id':case_id,'material_revision':revision,'results':results,'warnings':warnings,'notice':'结果是待人工核查线索，不构成串通认定'}


def screen_case(case_id):
 """Compatibility entry point shared by Agent and synchronous clients."""
 from backend.s9.jobs import run_sync
 return run_sync(case_id)
