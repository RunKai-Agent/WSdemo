"""Original-coordinate text and visual regions; originals are never modified."""
from backend.ingestion.limits import file_valid
import hashlib,io,json,re,zipfile
from pathlib import Path
from PIL import Image
from backend.db import db,database
from backend.material_analysis import store

def regions_dir():
 p=Path(database.DATA_DIR)/'material-regions';p.mkdir(parents=True,exist_ok=True);return p

def _region(cid,rev,file,image,page,bbox,notes):
 image=image.convert('RGB');image.thumbnail((768,768));buffer=io.BytesIO();image.save(buffer,format='PNG');raw=buffer.getvalue();sha=hashlib.sha256(raw).hexdigest();p=regions_dir()/sha
 if not p.exists():p.write_bytes(raw)
 payload={'image_hash':sha,'page':page,'bbox':bbox,'quality':notes,'width':image.width,'height':image.height,'record':f'图像区域：{file["name"]}，'+(f'第{page}页。' if page else '文档内图件（页码未确定）。')+'视觉比较仅检查像素/几何对应，不验证印章或签名真实性。'}
 return store.source(cid,rev,file,'region',payload)

def build(cid,check=lambda:None):
 from backend.tools.service import load_case
 rev,docs=load_case(cid);coverage={'text_chunks':0,'regions':0,'warnings':[]}
 with db() as c:files={r['id']:dict(r) for r in c.execute('SELECT id,name,sha,kind,content FROM files WHERE case_id=?',(cid,))}
 from backend.s9.jobs import snapshot
 with db() as c:scope=snapshot(c,cid)['scope']
 from backend.ingestion.segments import segments,contextual_blocks,retrieval_text
 from backend.ingestion.structured import IMAGE_EXTENSIONS
 _norm=lambda s:re.sub(r'\s+','',str(s or ''))
 template_fps=set()
 for d in docs:
  if d['role']=='tender_template':
   for blk,_,_ in contextual_blocks(d):
    for _,part in segments(blk['text'],table_row=bool(blk.get('layout',{}).get('table_id')),keep_formulas=True):
     fp=_norm(part)
     if len(fp)>=12:template_fps.add(fp)
 for d in docs:
  check();file=files[d['id']]
  if d['role']=='supplement' and d['bidder_id'] and not d['lot_id'] and scope['mode']=='single':d['lot_id']=scope['lot_id']
  profile=store.segment_profile()
  seen_file_chunks=set()
  if profile=='legacy-220':
   for block in d['blocks']:
    check();text=block['text']
    for offset in range(0,len(text),220):
     part=text[offset:offset+220]
     if part.strip():
      store.source(cid,rev,file,'text',{'text':part,'parent':block['source'],'offset':offset,'location':block['location'],'quality':block.get('quality_flags',block['location'].get('quality_flags',[])),'role':d['role'],'bidder':d['bidder_id'],'lot':d['lot_id']});coverage['text_chunks']+=1
  for block,context,refs in (contextual_blocks(d) if profile!='legacy-220' else []):
   check();text=block['text']
   for offset,part in segments(text,table_row=bool(block.get('layout',{}).get('table_id')),keep_formulas=profile==store.VERSION):
    fp=_norm(part)
    dedup_key=(fp,block.get('layout',{}).get('table_id'))
    if fp and dedup_key in seen_file_chunks:continue
    if fp:seen_file_chunks.add(dedup_key)
    is_tpl=bool(d['role']!='tender_template' and len(fp)>=12 and fp in template_fps)
    store.source(cid,rev,file,'text',{'text':part,'parent':block['source'],'offset':offset,'end':offset+len(part),'location':block['location'],'layout':block.get('layout',{}),'retrieval_text':retrieval_text(part,context),'index_version':profile,'context_sources':refs,'is_template':is_tpl,'quality':block.get('quality_flags',block['location'].get('quality_flags',[])),'role':d['role'],'bidder':d['bidder_id'],'lot':d['lot_id']});coverage['text_chunks']+=1
  if any(b.get('method')=='ocr' or any('ocr' in flag.lower() for flag in b['location'].get('quality_flags',[])) for b in d['blocks']):coverage['warnings'].append('含OCR识别内容；共同短字差异须回看原图，不能直接当作共同错误。')
  path=Path(database.DATA_DIR)/file['id']
  if not file_valid(path,file['sha']):raise ValueError('invalid_evidence_reference')
  if file['kind'] in IMAGE_EXTENSIONS:
   with Image.open(path) as image:_region(cid,rev,file,image,1,[0,0,1,1],['需对照原图核实区域用途']);coverage['regions']+=1
  elif file['kind']=='.pdf':
   import pypdfium2 as pdfium
   from backend.ingestion.structured import _bbox,MAX_IMAGE_PIXELS
   from backend.ingestion.pdf_gate import PDFIUM_LOCK
   by_page={}
   ocr_pages=set()
   for block in d['blocks']:
    pg=block['location'].get('page')
    by_page.setdefault(pg,[]).append(block)
    if block.get('method')=='ocr' or any('ocr' in str(flag).lower() for flag in block.get('quality_flags',block['location'].get('quality_flags',[]))):
     ocr_pages.add(pg)
   parsed_pages=json.loads(file['content']) if file.get('content') else []
   # parse_pdf already scanned every text-layer page for FPDF_PAGEOBJ_IMAGE and
   # marks text-only pages with status='ok'. Skip re-parsing proven image-free pages.
   candidate_pages=None
   if parsed_pages:
    candidate_pages=[idx for idx,meta in enumerate(parsed_pages) if meta.get('has_images') or meta.get('status')!='ok' or (idx+1) in ocr_pages]
   if candidate_pages is not None and not candidate_pages:
    continue
   with PDFIUM_LOCK:
    pdf=pdfium.PdfDocument(path);total_pages=len(pdf)
   try:
    page_indices=candidate_pages if candidate_pages is not None and len(parsed_pages)==total_pages else range(total_pages)
    for n in page_indices:
     check()
     with PDFIUM_LOCK:
      page=pdf[n]
      try:
       w,h=page.get_size();rotation=page.get_rotation()
       for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
        check();bounds=obj.get_pos() if hasattr(obj,'get_pos') else obj.get_bounds();box=_bbox(bounds,w,h);bitmap=None;image=None
        try:
         iw,ih=obj.get_size()
         if iw*ih>MAX_IMAGE_PIXELS:
          coverage['warnings'].append('部分原始图像像素过大，需对照原件核查，视觉检查未完整覆盖。');continue
         bitmap=obj.get_bitmap();image=bitmap.to_pil().copy()
         if min(image.size)<24:continue
         notes=['rotation_unverified','原页方向变换尚未核验，区域仅供对照原页'] if rotation else []
         if (box[2]-box[0])*(box[3]-box[1])>.65:
          # Suppress ordinary text when a page is an entire scan.
          from PIL import ImageDraw
          draw=ImageDraw.Draw(image)
          for block in by_page.get(n+1,[]):
           loc=block['location'];b=loc.get('bbox')
           if loc.get('page')==n+1 and b and not rotation:draw.rectangle([b[0]*image.width,b[1]*image.height,b[2]*image.width,b[3]*image.height],fill='white')
          notes.append('整页扫描已遮蔽可定位文字；未定位区域和低纹理仍需人工核查')
         _region(cid,rev,file,image,n+1,box,notes);coverage['regions']+=1
        except (ValueError,RuntimeError):coverage['warnings'].append('部分图像区域无法提取，请对照原页核查')
        finally:
         if image:image.close()
         if bitmap:bitmap.close()
      finally:page.close()
   finally:
    with PDFIUM_LOCK:pdf.close()
  elif file['kind'] in ('.docx','.doc'):
   raw=path.read_bytes()
   if file['kind']=='.doc':
    from backend.ingestion.legacy_doc import convert_legacy_doc
    raw=convert_legacy_doc(raw)
   with zipfile.ZipFile(io.BytesIO(raw)) as archive:
    images=[entry for entry in archive.infolist() if re.fullmatch(r'word/media/[^/]+',entry.filename)]
    if sum(e.file_size for e in images)>128*1024*1024:raise ValueError('文档图件展开大小超过限制')
    for entry in images:
     check()
     if entry.filename.lower().endswith(('.wmf','.emf')):continue
     try:
      with Image.open(io.BytesIO(archive.read(entry))) as image:
       if image.width*image.height>25_000_000:raise ValueError('图像像素过大')
       _region(cid,rev,file,image,None,[0,0,1,1],['文档内嵌图件，页码未确定；打开原文件核对所在位置']);coverage['regions']+=1
     except (OSError,ValueError):coverage['warnings'].append('部分文档图件格式尚不能解析，未将其视为无关联')
  elif file['kind'] not in ('.txt','.csv','.xlsx','.xls'):
   coverage['warnings'].append('存在尚未执行视觉检查的文件格式')
 coverage['warnings']=list(dict.fromkeys(coverage['warnings']))
 from .batch import current
 from contextlib import nullcontext
 batch=current(cid,rev)
 with (nullcontext(batch['connection']) if batch else db()) as c:
  c.execute('INSERT OR REPLACE INTO material_index_versions VALUES(?,?,?)',(cid,rev,store.segment_profile()))
 return coverage

def items(cid,rev,kind=None):
 with db() as c:
  query='''SELECT s.*,f.name,m.role,m.bidder_id FROM material_sources s JOIN files f ON f.id=s.file_id JOIN document_metadata m ON m.file_id=s.file_id WHERE s.case_id=? AND s.revision=?''';args=[cid,rev]
  if kind:query+=' AND s.kind=?';args.append(kind)
  version=c.execute('SELECT version FROM material_index_versions WHERE case_id=? AND revision=?',(cid,rev)).fetchone()
  if version:
   profile=store.segment_profile()
   exists=c.execute("SELECT 1 FROM material_sources WHERE case_id=? AND revision=? AND kind='text' AND COALESCE(json_extract(payload_json,'$.index_version'),'legacy-220')=? LIMIT 1",(cid,rev,profile)).fetchone()
   if not exists and profile==store.VERSION:
    profile=version[0]
   query+=" AND (s.kind!='text' OR COALESCE(json_extract(s.payload_json,'$.index_version'),'legacy-220')=?)";args.append(profile)
  rows=c.execute(query+' ORDER BY s.file_id,s.rowid',args).fetchall()
 return [{**dict(r),'payload':json.loads(r['payload_json'])} for r in rows]

def fact_index(cid,rev,query='',offset=0):
 # Extract only explicit fields. Aliases are declarations, not inferred same-name identities.
 patterns={'人员':r'(?:姓名|人员|联系人|授权代表|编制人|办理人)[：:]\s*([^；;，,。\n]{2,30})','别名':r'(?:别名|又名)[：:]\s*([^；;，,。\n]{2,30})','机构':r'(?:单位|机构|委托单位|任职单位)[：:]\s*([^；;，,。\n]{2,60})','职责':r'(?:职责|本次职责|负责事项|授权事项)[：:]\s*([^；;，,。\n]{2,80})','账户':r'(?:付款账户|账户)[：:]\s*([0-9*]{6,30})','编号':r'(?:证件编号|身份编号|人员编号)[：:]\s*([0-9A-Za-z*]{4,30})'}
 records=[]
 for item in items(cid,rev,'text'):
  text=item['payload']['text']
  if query and query not in text and query not in item['name']:continue
  values={key:match.group(1).strip() for key,pattern in patterns.items() if (match:=re.search(pattern,text))}
  if values:records.append({'source':item['id'],'file':item['name'],'file_id':item['file_id'],'bidder':item['bidder_id'],'facts':values,'text':text})
 return {'items':records[offset:offset+10],'total':len(records),'next_offset':offset+10 if offset+10<len(records) else None,'evidence_ids':[r['source'] for r in records[offset:offset+10]]}

def relations(cid,rev,query='',offset=0):
 records=fact_index(cid,rev,'',0);all_records=[];offset=0
 while True:
  page=fact_index(cid,rev,'',offset);all_records.extend(page['items'])
  if page['next_offset'] is None:break
  offset=page['next_offset']
 results=[]
 import itertools
 for a,b in itertools.combinations(all_records,2):
  if a['file_id']==b['file_id']:continue
  left,right=a['facts'].get('编号'),b['facts'].get('编号')
  alias=bool(a['facts'].get('别名') and a['facts']['别名']==b['facts'].get('人员') or b['facts'].get('别名') and b['facts']['别名']==a['facts'].get('人员'))
  equal=bool(left and right and left==right and '*' not in left)
  if not equal and not alias:continue
  original=store.read_source(cid,a['source'])
  with db() as c:file=dict(c.execute('SELECT id,name,sha,kind FROM files WHERE id=?',(original['file_id'],)).fetchone())
  record=('工具已逐字段核对两份上传附件，完整编号字符串一致。' if equal else '上传附件中的明示别名与另一附件记载名称一致。')+'该记录仅说明材料字段对应，不验证人员真实性、劳动关系或违法行为。'
  refs=[a['source'],b['source']];ident=store.source(cid,rev,file,'relation',{'record':record,'parents':refs,'identifier_equal':equal,'declared_alias_equal':alias})
  results.append({'source':ident,'file':'跨附件字段核对记录','text':record,'evidence_ids':refs+[ident]})
 tokens=re.findall(r'[\u3400-\u9fffA-Za-z0-9]+',query)
 if tokens:
  text_by_id={r['source']:r['text'] for r in all_records}
  results.sort(key=lambda r:-sum(t in ''.join(text_by_id.get(e,'') for e in r['evidence_ids']) for t in tokens))
 page=results[offset:offset+10]
 return {'items':page,'total':len(results),'next_offset':offset+10 if offset+10<len(results) else None,'evidence_ids':list(dict.fromkeys(e for r in page for e in r['evidence_ids']))}
