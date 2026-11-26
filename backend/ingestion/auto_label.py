"""Conservative, explainable material labels based on parsed content, not model guesses."""
import re
from pathlib import Path

COMPANY=r'[\u4e00-\u9fffA-Za-z0-9（）()·&]{4,100}?(?:有限责任公司|股份有限公司|有限公司|合伙企业|事务所)'
BIDDER_OWNER_LABELS=('投标人名称','投标单位名称','投标单位','投标人')
BIDDER_LABELS=(*BIDDER_OWNER_LABELS,'报价单位','供应商名称')
BIDDER=re.compile(r'(?:'+ '|'.join(BIDDER_LABELS)+r')\s*[:：]\s*('+COMPANY+r')')
BIDDER_OWNER=re.compile(r'(?:'+ '|'.join(BIDDER_OWNER_LABELS)+r')\s*[:：]\s*('+COMPANY+r')')
LOT_LABELS=('标段编号','标段ID','标段号','标包编号','标段')
LOT=re.compile(r'(?:标段编号|标段ID|标段号|标包编号|(?<![单多])标段)(?:\s*[:：]\s*|\s+)([A-Za-z0-9\u4e00-\u9fff_-]{1,50})',re.I)

BID_ATTACHMENT=re.compile(r'[^：:。；;]{0,50}(?:投标技术与资格附件|技术资格附件|施工技术附件|技术方案附件|测算附表|计算附表|报价口径及投标函|投标函(?:与报价口径)?)')
BID_SUPPORT_ATTACHMENT=re.compile(r'(?:投标)?(?:采购询价(?:与|及)引用范围(?:说明)?|人员(?:及|与)签审(?:登记|记录)(?:表)?)')
PUBLIC_ATTACHMENT=re.compile(r'[^：:。；;]{0,45}(?:公共表式(?:和计算示例)?|公共示例|填表示例|招标附表)')
PUBLIC_ISSUER=re.compile(r'^(?:本表(?:式)?由)?(?:招标方|招标人|采购人|招标代理机构)(?:已|统一)?(?:提供|发布|下发|编制)')
SPLIT_LOT_LABEL=re.compile(r'(?:标段编号|标段ID|标段号|标包编号|标段)\s*[:：]\s*$')
# Earlier records stored positive recognition notes alongside review reasons.
LEGACY_RECOGNITION_NOTES=frozenset((
 '报价表明确表头',
 '附件标题与投标人字段一致',
 '原文记载为招标方提供的公共表式或示例',
))

SPLIT_LOT_VALUE=re.compile(r'^([A-Za-z0-9_-]*\d[A-Za-z0-9_-]*)(?=[。；;，,、\s]|$)')

def propose(name,parsed):
 blocks=parsed.get('blocks',[]);cells=parsed.get('cells',[])
 lines=[str(x.get('text','')).strip() for x in blocks if x.get('text','').strip()]
 lines += [str(x.get('raw','')).strip() for x in cells if str(x.get('raw','')).strip()]
 lines=lines[:10000]; headings=[ln for ln in lines[:80] if not re.search(r'(?:\.{4,}|…{2,}|·{4,})\s*\d{1,4}\s*$',ln)]; roles=set(); notes=[];review=[]
 bid_attachment=bid_support_attachment=public_attachment=False
 in_toc=False
 for line in headings:
  clean=re.sub(r'\s+','',line)
  if clean=='目录':in_toc=True;continue
  if in_toc and re.match(r'^(?:第[一二三四五六七八九十0-9]+章|[一二三四五六七八九十]+、|[（(][一二三四五六七八九十0-9]+[）)])',clean):continue
  if in_toc and len(clean)>=15:in_toc=False
  section_prefixed=bool(re.match(r'^(?:第[一二三四五六七八九十0-9]+章|[一二三四五六七八九十]+、|[（(][一二三四五六七八九十0-9]+[）)])',clean))
  bid_attachment|=bool(BID_ATTACHMENT.fullmatch(clean))
  bid_support_attachment|=bool(BID_SUPPORT_ATTACHMENT.fullmatch(clean))
  public_attachment|=bool(PUBLIC_ATTACHMENT.fullmatch(clean))
  if not section_prefixed and re.search(r'^(?:[\u4e00-\u9fffA-Za-z0-9（）()·—\-]{0,60})(?:招标|谈判采购|竞争性谈判|竞争性磋商|磋商|询价采购|询价|比选|竞价|单一来源|框架协议|采购)(?:文件|公告|邀请书)(?:模板|发售稿|正式稿|定稿)?$',clean):roles.add('tender_template')
  if not section_prefixed and re.search(r'^(?:[\u4e00-\u9fffA-Za-z0-9（）()·—\-]{0,60})(?:投标文件|(?:谈判|磋商|询价|比选)?响应文件|资格审查(?:申请)?文件|施工关键方案附件|施工组织关键方案说明)(?:[（(].*[）)])?$',clean):roles.add('bid')
  if not section_prefixed and re.search(r'^(?:[\u4e00-\u9fffA-Za-z0-9（）()·—\-]{0,60})(?:投标报价书|投标报价表|报价一览表|最终报价一览表|分项报价表|报价明细|报价文件|报价表|已标价工程量清单)(?:[（(].*[）)])?$',clean):roles.add('quote')
  # Cover subtitles and volumes are part of a title, not conflicting document roles.
  if not section_prefixed and len(clean)<=100 and re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9（）()·—\-]{0,60}(?:投标|响应)文件(?:[（(]?(?:商务技术卷|商务技术部分|商务卷|技术卷|资信卷|商务部分|技术部分|正本|副本)[）)]?)+',clean):roles.add('bid')
  if re.fullmatch(r'(?:[\u4e00-\u9fffA-Za-z0-9（）()·—\-]{0,60})(?:现场踏勘及)?(?:统一答疑|答疑澄清|澄清答疑|答疑|澄清|补遗|更正|变更)(?:文件|公告|通知|汇编|说明|纪要)?',clean):roles.add('tender_template')
  if re.fullmatch(r'(?:供应)?询价(?:与材料组织)?记录|投标归档(?:与履约前)?核验往来|投标归档与履约前核验往来|资料核验往来|材料组织记录',clean):roles.add('supplement')
 headers={str(c.get('raw','')).strip() for c in cells if int(c.get('row',0))<=5}
 if {'清单编码','规格','单位'}<=headers and headers.intersection({'报价','单价','合价'}):roles.add('quote');notes.append('报价表明确表头')
 excluded_context=('业绩','招标人','采购人','联合体','分包','其他投标人')
 subject_lines=[line for line in lines if not any(x in line for x in excluded_context)]
 names={m.group(1) for line in subject_lines for m in BIDDER.finditer(line)}
 owners={m.group(1) for line in subject_lines for m in BIDDER_OWNER.finditer(line)} if bid_support_attachment else set()
 lots={m.group(1) for line in lines for m in LOT.finditer(line)}
 # Adjacent table cells are a separate explicit field representation.
 lookup={(c.get('sheet'),c.get('row'),c.get('column')):c for c in cells}
 row_text={}
 for c in cells:row_text.setdefault((c.get('sheet'),c.get('row')),[]).append(str(c.get('raw','')))
 for c in cells:
  label=str(c.get('raw','')).strip().rstrip('：:');col=c.get('column');n=lookup.get((c.get('sheet'),c.get('row'),col+1)) if isinstance(col,int) else None
  value=str(n.get('raw','')).strip() if n else ''
  preceding=(row_text.get((c.get('sheet'),c['row']-1),[])+row_text.get((c.get('sheet'),c['row']-2),[])) if isinstance(c.get('row'),int) else []
  if label in BIDDER_LABELS and not any(word in text for text in preceding for word in excluded_context) and re.fullmatch(COMPANY,value):
   names.add(value)
   if bid_support_attachment and label in BIDDER_OWNER_LABELS:owners.add(value)
  if label in LOT_LABELS and re.fullmatch(r'[A-Za-z0-9\u4e00-\u9fff_-]{1,50}',value):lots.add(value)
 # A title alone does not bind an annex to a bidder or a common source.
 if len(names)==1 and (bid_attachment or bid_support_attachment and names==owners):
  roles.add('bid')
  notes.append('附件标题与投标人字段一致')
 if public_attachment and not names and any(PUBLIC_ISSUER.search(line) for line in lines[:100]):
  roles.add('tender_template')
  notes.append('原文记载为招标方提供的公共表式或示例')
 # PDF extraction can separate a field label and its value onto adjacent lines.
 for left,right in zip(blocks,blocks[1:]):
  if left.get('page')!=right.get('page') or not SPLIT_LOT_LABEL.search(str(left.get('text',''))):continue
  match=SPLIT_LOT_VALUE.match(str(right.get('text','')).strip())
  if match:lots.add(match.group(1))
 # A tender BOQ may have price headings but no offered prices. Do not make up a bidder.
 if roles in (set(),{'quote'}) and any(re.search(r'招标(?:工程量)?清单',line) for line in headings):
  price_columns={}
  for c in cells:
   label=re.sub(r'\s+','',str(c.get('raw','')))
   if re.fullmatch(r'(?:综合)?单价(?:[（(]?元[）)]?)?|合价(?:[（(]?元[）)]?)?',label):price_columns[(c.get('sheet'),c.get('column'))]=c.get('row',0)
  offered=any((c.get('sheet'),c.get('column')) in price_columns and c.get('row',0)>price_columns[(c.get('sheet'),c.get('column'))] and str(c.get('raw','')).strip() for c in cells)
  if price_columns and not offered:roles.discard('quote');roles.add('supplement')
 # Compilation company alone is not a bidder declaration. Only use it on a clear
 # bid cover, corroborated by the exact filename company, with no competing field.
 filename_names=set(re.findall(r'(?:^|[_\-])('+COMPANY+r')(?=$|[_\-.])',Path(name).stem))
 cover=[b for b in blocks if b.get('page',1)==1][:30]
 compilers={m.group(1) for b in cover for m in re.finditer(r'^编制单位(?:\s*[:：]\s*|\s+)('+COMPANY+r')\s*$',str(b.get('text','')).strip())}
 if not names and roles=={'bid'} and len(compilers)==1 and compilers==filename_names:
  names.update(compilers)
 if not names and 'quote' in roles:
  if len(filename_names)==1:names.update(filename_names);review.append('投标人来自文件名，请核对')
 role=next(iter(roles)) if len(roles)==1 else 'unconfirmed'
 bidder=next(iter(names)) if len(names)==1 else ''
 lot=next(iter(lots)) if len(lots)==1 else ''
 quote_basis='unit_price' if '单价' in headers and '合价' not in headers else 'line_total' if '合价' in headers and '单价' not in headers else ''
 role_names={'tender_template':'招标模板','bid':'投标文件','quote':'报价表','supplement':'补充材料','history':'历史材料'}
 if role=='unconfirmed':
  if not roles:review.append('未能自动识别材料类型，请手动选择')
  else:review.append('同时匹配到多种材料类型（'+'、'.join(role_names.get(r,r) for r in sorted(roles))+'），请手动确认')
 if role in ('bid','quote') and not bidder:
  if not names:review.append('未能自动识别投标人，请手动填写')
  else:review.append('识别到多个投标人候选，存在冲突，请手动确认')
 if role in ('bid','quote') and not lot:review.append('标段未识别或存在冲突')
 if role=='quote' and not quote_basis:review.append('报价口径未明确')
 visible_flags=[x for x in parsed.get('quality_flags',[]) if x not in ('legacy_doc_converted','docx_external_links_unchecked','ocr_requires_review')]
 if visible_flags:
  labels={'docx_images_unchecked':'部分 Word 图片无法识别','docx_images_limit':'Word 图片未全部识别','docx_headers_footers_unchecked':'Word 页眉页脚尚未覆盖','docx_other_parts_unchecked':'Word 脚注、尾注或批注尚未覆盖','docx_tracked_changes_unchecked':'Word 修订内容需核对','image_quality_unverified':'图片清晰度待核验','mixed_pdf_image_unchecked':'部分 PDF 图片无法识别'}
  review.append('解析存在未覆盖内容：'+'、'.join(labels.get(x,x) for x in visible_flags))
 return {'role':role,'bidder_id':bidder,'lot_id':lot,'quote_basis':quote_basis,'needs_review':bool(review),'reasons':review,'recognition_notes':notes,'basis':'文件名及解析字段' if any('文件名' in x for x in review) or not BIDDER.search('\n'.join(lines)) and bool(compilers) and bidder else '解析字段'}

def apply_labels(case_id,file_id,name,parsed):
 import json
 from backend.db import db
 from backend.tools.service import set_metadata
 proposal=propose(name,parsed)
 with db() as c:
  current=c.execute('SELECT m.role,m.bidder_id FROM document_metadata m JOIN files f ON f.id=m.file_id WHERE f.id=? AND f.case_id=?',(file_id,case_id)).fetchone()
  prior=c.execute('SELECT result_json FROM auto_annotations WHERE file_id=?',(file_id,)).fetchone()
  lot=c.execute('SELECT lot_id FROM s8_document_lots WHERE case_id=? AND file_id=? ORDER BY id DESC LIMIT 1',(case_id,file_id)).fetchone()
  basis=c.execute('SELECT basis FROM quote_basis_history WHERE file_id=? ORDER BY id DESC LIMIT 1',(file_id,)).fetchone()
  history=c.execute('SELECT new_role FROM material_role_history WHERE case_id=? AND file_id=? ORDER BY event_id DESC LIMIT 1',(case_id,file_id)).fetchone()
 if not current:raise LookupError('材料不存在')
 prior_result=json.loads(prior['result_json']) if prior else None
 existing_manual=current['role']!='unconfirmed' and (not prior_result or prior_result.get('applied_role')!=current['role'] or (current['bidder_id'] or '')!=prior_result.get('applied_bidder',''))
 if current['role']=='unconfirmed' and not (history and history['new_role']=='unconfirmed') and proposal['role']!='unconfirmed' and (proposal['role'] in ('tender_template','supplement','history') or proposal['bidder_id']):
  set_metadata(case_id,file_id,proposal['role'],proposal['bidder_id'],proposal['quote_basis'] or None)
  applied_role,applied_bidder=proposal['role'],proposal['bidder_id']
 else:
  applied_role,applied_bidder=current['role'],current['bidder_id'] or ''
 if existing_manual:
  proposal['manual_confirmed']=True
  if proposal['role'] not in ('unconfirmed',applied_role) or (proposal['bidder_id'] and proposal['bidder_id']!=applied_bidder):proposal['reasons'].append('识别结果与已有人工标注冲突，未覆盖');proposal['needs_review']=True
 if prior_result and prior_result.get('manual_confirmed'):proposal['manual_confirmed']=True
 if current['role']=='unconfirmed' and history and history['new_role']=='unconfirmed':proposal['reasons'].append('已人工设为未标注，请人工处理');proposal['needs_review']=True
 if applied_role in ('bid','quote') and applied_role==proposal['role'] and applied_bidder==proposal['bidder_id']:
  if proposal['lot_id'] and not lot:
   from backend.api.s8_records import bind_document_lot,DocumentLot
   bind_document_lot(case_id,DocumentLot(file_id=file_id,lot_id=proposal['lot_id']))
  elif lot and proposal['lot_id'] and lot['lot_id']!=proposal['lot_id']:
   proposal['reasons'].append('识别标段与现有标段冲突，请人工核对');proposal['needs_review']=True
  if applied_role=='quote' and proposal['quote_basis'] and not basis:set_metadata(case_id,file_id,applied_role,applied_bidder,proposal['quote_basis'])
 # A clear non-OCR bidder field can support name comparison, but remains
 # explicitly labelled as machine-extracted rather than human confirmation.
 if applied_role=='bid' and applied_role==proposal['role'] and applied_bidder==proposal['bidder_id'] and applied_bidder and not any(b.get('method')=='ocr' for b in parsed.get('blocks',[])):
  from backend.tools.service import _evidence
  from backend.agent.graph import verify_id
  import uuid
  source_id=None;label_id=None
  for block in parsed.get('blocks',[]):
   text=block.get('text','')
   if re.search(r'(?:投标人名称|投标单位名称|投标单位)\s*[:：]\s*'+re.escape(applied_bidder),text) and not any(x in text for x in ('业绩','联合体','采购人','招标人','分包')):
    loc={'page':block.get('page'),'bbox':block.get('bbox'),'line':block.get('line'),'method':block.get('method'),'quality_flags':block.get('quality_flags',[])}
    with db() as c:source_id=_evidence(c,case_id,file_id,loc,text)
    break
  if not source_id:
   cells=parsed.get('cells',[]);lookup={(c['sheet'],c['row'],c['column']):c for c in cells};row_context={}
   for c in cells:row_context.setdefault((c['sheet'],c['row']),[]).append(str(c.get('raw','')))
   for cell in cells:
    label=str(cell.get('raw','')).strip().rstrip('：:');other=lookup.get((cell['sheet'],cell['row'],cell['column']+1))
    preceding=row_context.get((cell['sheet'],cell['row']-1),[])+row_context.get((cell['sheet'],cell['row']-2),[])
    if label in ('投标人名称','投标单位名称','投标单位') and not any(word in text for text in preceding for word in ('业绩','联合体','采购人','招标人','分包','其他投标人')) and other and str(other.get('raw','')).strip()==applied_bidder:
     def evidence_for(item):
      loc={'sheet':item['sheet'],'row':item['row'],'column':item['column'],'address':item['address'],'quality_flags':item.get('quality_flags',[])}
      with db() as c:return _evidence(c,case_id,file_id,loc,str(item.get('raw','')))
     source_id=evidence_for(other);label_id=evidence_for(cell);break
  if source_id and verify_id(case_id,source_id,{}) and (not label_id or verify_id(case_id,label_id,{})):
   with db() as c:
    found=c.execute('SELECT 1 FROM auto_bidder_names WHERE case_id=? AND bidder_id=? AND name=? AND evidence_id=?',(case_id,applied_bidder,applied_bidder,source_id)).fetchone()
    if not found:
     c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
     c.execute('INSERT INTO auto_bidder_names(id,case_id,bidder_id,name,evidence_id,label_evidence_id,revision) VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,case_id,applied_bidder,applied_bidder,source_id,label_id,revision))
   proposal['auto_name_source']=source_id
 # Only bind a code when its own labelled field is near an explicit bidder field.
 # References to third parties and OCR remain candidates for human review.
 if applied_role=='bid' and applied_bidder:
  from backend.tools.s8_identity import valid_identifier
  from backend.tools.service import _evidence
  from backend.agent.graph import verify_id
  import uuid
  blocks=parsed.get('blocks',[]);matches=[]
  code_pattern=re.compile(r'(?:统一社会信用代码|社会信用代码)\s*[:：]?\s*([0-9A-Za-z]{18})(?![0-9A-Za-z])')
  excluded=('业绩','联合体','采购人','招标人','分包','其他投标人','营业执照持有人')
  for i,block in enumerate(blocks):
   text=block.get('text','');found=code_pattern.search(text)
   if not found:continue
   code=found.group(1).upper()
   preceding=blocks[max(0,i-2):i+1]
   name_block=next((b for b in reversed(preceding) if BIDDER.search(b.get('text','')) and BIDDER.search(b.get('text','')).group(1)==applied_bidder),None)
   same_page=name_block and (not block.get('page') or not name_block.get('page') or block.get('page')==name_block.get('page'))
   clean=not any(x in b.get('text','') for b in preceding for x in excluded)
   safe=name_block and same_page and clean and all(b.get('method')!='ocr' for b in preceding) and valid_identifier(code,'统一社会信用代码')
   matches.append((code,block,name_block,bool(safe)))
  # A Word/Excel table often separates the field label from its value.
  cells=parsed.get('cells',[]);lookup={(c.get('sheet'),c.get('row'),c.get('column')):c for c in cells};name_cells=[]
  for cell in cells:
   label=str(cell.get('raw','')).strip().rstrip('：:');col=cell.get('column')
   other=lookup.get((cell.get('sheet'),cell.get('row'),col+1)) if isinstance(col,int) else None
   if label in ('投标人名称','投标单位名称','投标单位') and other and str(other.get('raw','')).strip()==applied_bidder:name_cells.append((cell,other))
  for cell in cells:
   label=str(cell.get('raw','')).strip().rstrip('：:');col=cell.get('column')
   if label not in ('统一社会信用代码','社会信用代码') or not isinstance(col,int):continue
   other=lookup.get((cell.get('sheet'),cell.get('row'),col+1));value=str(other.get('raw','')).strip().upper() if other else ''
   if not re.fullmatch(r'[0-9A-Z]{18}',value):continue
   names=[pair for pair in name_cells if pair[0].get('sheet')==cell.get('sheet') and isinstance(pair[0].get('row'),int) and 0<=cell['row']-pair[0]['row']<=2]
   same_context=[str(c.get('raw','')) for c in cells if c.get('sheet')==cell.get('sheet') and isinstance(c.get('row'),int) and cell['row']-2<=c['row']<=cell['row']]
   safe=bool(len(names)==1 and not any(x in text for text in same_context for x in excluded) and valid_identifier(value,'统一社会信用代码') and not any('ocr' in str(c.get('quality_flags',[])).lower() for c in (cell,other,names[0][0],names[0][1])))
   matches.append((value,other,names[0][1] if len(names)==1 else None,safe,cell))
  if not matches:proposal['credit_status']='missing' 
  elif len({m[0] for m in matches})!=1 or not all(m[3] for m in matches):
   proposal['credit_status']='review';proposal['reasons'].append('统一社会信用代码需对照原件核验');proposal['needs_review']=True
  else:
   code,block,name_block,_=matches[0][:4];label_block=matches[0][4] if len(matches[0])>4 else None
   def block_evidence(b):
    if 'sheet' in b:
     loc={'sheet':b['sheet'],'row':b['row'],'column':b['column'],'address':b['address'],'quality_flags':b.get('quality_flags',[])};text=str(b.get('raw',''))
    else:
     loc={'page':b.get('page'),'bbox':b.get('bbox'),'line':b.get('line'),'method':b.get('method'),'quality_flags':b.get('quality_flags',[])};text=b.get('text','')
    with db() as c:return _evidence(c,case_id,file_id,loc,text)
   source_id=block_evidence(block);name_id=block_evidence(name_block);label_id=block_evidence(label_block) if label_block else None
   with db() as c:
    manual={r['identifier'] for r in c.execute('SELECT identifier FROM confirmed_bidder_identifiers WHERE case_id=? AND bidder_id=?',(case_id,applied_bidder))}
   if manual and code not in manual:
    proposal['credit_status']='review';proposal['reasons'].append('识别代码与人工确认记录冲突');proposal['needs_review']=True
   elif verify_id(case_id,source_id,{}) and verify_id(case_id,name_id,{}) and (not label_id or verify_id(case_id,label_id,{})):
    with db() as c:
     found=c.execute('SELECT 1 FROM auto_bidder_identifiers WHERE case_id=? AND bidder_id=? AND identifier=? AND evidence_id=?',(case_id,applied_bidder,code,source_id)).fetchone()
     if not found:
      c.execute('UPDATE case_revisions SET revision=revision+1 WHERE case_id=?',(case_id,));revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()['revision']
      c.execute('INSERT INTO auto_bidder_identifiers(id,case_id,bidder_id,identifier,evidence_id,name_evidence_id,label_evidence_id,revision) VALUES(?,?,?,?,?,?,?,?)',(uuid.uuid4().hex,case_id,applied_bidder,code,source_id,name_id,label_id,revision))
    proposal.update(credit_status='automatic',credit_code=code,credit_source=source_id)
   else:proposal['credit_status']='review';proposal['needs_review']=True;proposal['reasons'].append('代码来源无法核验')
 proposal.update(applied_role=applied_role,applied_bidder=applied_bidder)
 with db() as c:c.execute('INSERT INTO auto_annotations(file_id,case_id,result_json) VALUES(?,?,?) ON CONFLICT(file_id) DO UPDATE SET result_json=excluded.result_json,created_at=CURRENT_TIMESTAMP',(file_id,case_id,json.dumps(proposal,ensure_ascii=False)))
 return proposal

def record_failure(case_id,file_id):
 import json
 from backend.db import db
 result={'needs_review':True,'reasons':['自动标注未完成，请人工核对'],'applied_role':'unconfirmed','applied_bidder':''}
 with db() as c:
  row=c.execute('SELECT role,bidder_id FROM document_metadata WHERE file_id=?',(file_id,)).fetchone()
  if row:result.update(applied_role=row['role'],applied_bidder=row['bidder_id'] or '')
  c.execute('INSERT INTO auto_annotations(file_id,case_id,result_json) VALUES(?,?,?) ON CONFLICT(file_id) DO UPDATE SET result_json=excluded.result_json,created_at=CURRENT_TIMESTAMP',(file_id,case_id,json.dumps(result,ensure_ascii=False)))
 return result
