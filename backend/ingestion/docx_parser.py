"""Bounded DOCX body and table extraction; never executes macros or external links."""
import io,zipfile,re,hashlib
from xml.etree import ElementTree as ET
from typing import Any
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
C='{http://schemas.openxmlformats.org/drawingml/2006/chart}'
MAX_UNPACKED=100*1024*1024

def safe_zip(raw):
 try:
  z=zipfile.ZipFile(io.BytesIO(raw)); entries=z.infolist()
  if len(entries)>5000 or sum(x.file_size for x in entries)>MAX_UNPACKED:raise ValueError('Word 文件解压后超过安全上限')
  if any(x.flag_bits&1 for x in entries):raise ValueError('Word 文件已加密')
  if 'word/document.xml' not in z.namelist():raise ValueError('文件不是有效的 DOCX 文档')
  return z
 except (zipfile.BadZipFile,OSError) as e:raise ValueError('Word 文件损坏或不是 DOCX 格式') from e

def xml_read(z,name):
 raw=z.read(name)
 if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('Word XML 包含不受支持的声明')
 try:return ET.fromstring(raw)
 except ET.ParseError as e:raise ValueError('Word 文档内容损坏') from e

def text_of(node):
 pieces=[]
 def walk(el):
  if el.tag==W+'txbxContent':return
  if el.tag==W+'t':pieces.append(el.text or '')
  elif el.tag==W+'tab':pieces.append('\t')
  elif el.tag in (W+'br',W+'cr'):pieces.append('\n')
  for child in el:walk(child)
 walk(node)
 return ''.join(pieces).strip()

def parse_docx(raw:bytes,progress=None)->dict[str,Any]:
 with safe_zip(raw) as z:
  tree=xml_read(z,'word/document.xml');body=tree.find(W+'body')
  if body is None:raise ValueError('Word 文档缺少正文')
  blocks=[];cells=[];lines=[];line=0;table=0;flow_section=0;embedded_attachments=[]
  seen_txbx=set()
  def _block_role(part):
   return {'role':part,'exclude_from_comparison':True} if part in ('header','footer') else {}
  def consume_container(container,*,part='body'):
   nonlocal line,table,flow_section
   for item in container:
    if item.tag==W+'sdt':
     content=item.find(W+'sdtContent')
     if content is not None:consume_container(content,part='sdt' if part=='body' else part)
     continue
    if item.tag==W+'p':
     if part=='body' and item.find('.//'+W+'pageBreakBefore') is not None:flow_section+=1
     pieces=[]
     def walk_p(el):
      if el.tag==W+'txbxContent':
       if id(el) not in seen_txbx:
        seen_txbx.add(id(el))
        consume_container(el,part=part if part in ('header','footer') else 'textbox')
       return
      if el.tag==W+'t':pieces.append(el.text or '')
      elif el.tag==W+'tab':pieces.append('\t')
      elif el.tag in (W+'br',W+'cr'):pieces.append('\f' if el.get(W+'type')=='page' else '\n')
      elif el.tag==W+'lastRenderedPageBreak':pieces.append('\f')
      for ch in el:walk_p(ch)
     walk_p(item)
     for n,value in enumerate(''.join(pieces).split('\f')):
      if n and part=='body':flow_section+=1
      value=value.strip()
      if value:
       line+=1;blocks.append({'line':line,'text':value,'method':'docx_text','flow_section':flow_section,'part':part,**_block_role(part),'quality_flags':[]});lines.append(value)
     if part=='body' and item.find('.//'+W+'sectPr') is not None:flow_section+=1
    elif item.tag==W+'tbl':
     table+=1;sheet=('Word表' if part=='body' else f'Word{part}表')+str(table)
     for row,element in enumerate(item.findall(W+'tr'),1):
      if row>5000:raise ValueError('Word 表格超过 5000 行')
      for col,cell in enumerate(element.findall(W+'tc'),1):
       if col>100:raise ValueError('Word 表格超过 100 列')
       for tb in cell.findall('.//'+W+'txbxContent'):
        if id(tb) not in seen_txbx:
         seen_txbx.add(id(tb));consume_container(tb,part=part if part in ('header','footer') else 'textbox')
       value=text_of(cell)
       if value:
        cells.append({'sheet':sheet,'row':row,'column':col,'address':f'{row}:{col}','raw':value,'value':value,'quality_flags':[]})
        line+=1;blocks.append({'line':line,'text':value,'method':'docx_table','flow_section':flow_section,'part':part,**_block_role(part),'table_id':sheet,'table_row':row,'table_column':col,'quality_flags':[]});lines.append(value)
    if len(blocks)>50000 or len(cells)>50000:raise ValueError('Word 内容超过安全解析上限')
  consume_container(body,part='body')
  # Extract headers, footers, footnotes, endnotes, and comments so useful content is covered.
  names=set(z.namelist())
  for extra_name in sorted(n for n in names if re.fullmatch(r'word/(?:header|footer)\d*\.xml',n)):
   part='header' if 'header' in extra_name else 'footer'
   try:consume_container(xml_read(z,extra_name),part=part)
   except ValueError:pass
  for extra_name,tag,part in (('word/footnotes.xml','footnote','footnote'),('word/endnotes.xml','endnote','endnote'),('word/comments.xml','comment','comment')):
   if extra_name not in names:continue
   try:
    root=xml_read(z,extra_name)
    for elem in root.findall(W+tag):
     if elem.get(W+'type') in ('separator','continuationSeparator'):continue
     consume_container(elem,part=part)
   except ValueError:pass
  # Extract SmartArt diagrams and embedded charts.
  for diag_name in sorted(n for n in names if re.fullmatch(r'word/diagrams/data\d*\.xml',n)):
   try:
    root=xml_read(z,diag_name)
    diag_texts=[el.text.strip() for el in root.iter(A+'t') if el.text and el.text.strip()]
    for value in dict.fromkeys(diag_texts):
     line+=1;blocks.append({'line':line,'text':value,'method':'docx_diagram','flow_section':flow_section,'part':'diagram','quality_flags':[]});lines.append(value)
   except ValueError:pass
  for chart_name in sorted(n for n in names if re.fullmatch(r'word/charts/chart\d*\.xml',n)):
   try:
    root=xml_read(z,chart_name)
    chart_texts=[el.text.strip() for el in root.iter() if el.tag in (A+'t',C+'v') and el.text and el.text.strip()]
    for value in dict.fromkeys(chart_texts):
     line+=1;blocks.append({'line':line,'text':value,'method':'docx_chart','flow_section':flow_section,'part':'chart','quality_flags':[]});lines.append(value)
   except ValueError:pass
  # Extract embedded OLE attachments: recursively parse embedded Office/PDF docs (including .bin OLE containers), record non-text attachments cleanly.
  ole_magic=bytes.fromhex('D0CF11E0A1B11AE1')
  for emb_name in sorted(n for n in names if n.startswith('word/embeddings/') and not n.endswith('/')):
   emb_raw=z.read(emb_name)
   emb_base=emb_name.rsplit('/',1)[-1]
   emb_ext='.'+emb_base.rsplit('.',1)[-1].lower() if '.' in emb_base else ''
   payload_raw=emb_raw;payload_ext=emb_ext
   if emb_ext=='.bin' and emb_raw.startswith(ole_magic) and len(emb_raw)<=15*1024*1024:
    try:
     import olefile
     with olefile.OleFileIO(io.BytesIO(emb_raw)) as ole:
      if ole.exists('Package'):
       pkg=ole.openstream('Package').read()
       if pkg.startswith(b'%PDF'):payload_raw,payload_ext=pkg,'.pdf'
       elif pkg.startswith(b'PK'):
        with zipfile.ZipFile(io.BytesIO(pkg)) as pz:
         pnames=set(pz.namelist())
         if 'xl/workbook.xml' in pnames:payload_raw,payload_ext=pkg,'.xlsx'
         elif 'word/document.xml' in pnames:payload_raw,payload_ext=pkg,'.docx'
      elif ole.exists('\x01Ole10Native'):
       raw_native=ole.openstream('\x01Ole10Native').read()
       if len(raw_native)>10:
        def _read_cstr(buf,start):
         end=buf.find(b'\x00',start)
         return (buf[start:end],end+1) if end!=-1 else (b'',len(buf))
        def _extract_native_payload(buf):
         pos=6  # 4-byte total size + 2-byte flags
         _,pos=_read_cstr(buf,pos)  # label
         _,pos=_read_cstr(buf,pos)  # org_path
         for gap in (4,8):
          p=pos+gap
          if p>=len(buf):continue
          _,p=_read_cstr(buf,p)  # tmp_path
          if p+4<=len(buf):
           dsize=int.from_bytes(buf[p:p+4],'little')
           if 0<dsize<=len(buf)-(p+4):
            cand=buf[p+4:p+4+dsize]
            if cand.startswith((b'%PDF',b'PK',ole_magic)):return cand
         # Fallback: scan for length-prefixed embedded file magic in case of non-standard padding.
         for magic in (b'PK\x03\x04',b'%PDF',ole_magic):
          idx=buf.find(magic,6)
          while idx>=10:
           dsize=int.from_bytes(buf[idx-4:idx],'little')
           if 0<dsize<=len(buf)-idx:return buf[idx:idx+dsize]
           idx=buf.find(magic,idx+1)
         return b''
        pkg=_extract_native_payload(raw_native)
        if pkg.startswith(b'%PDF'):payload_raw,payload_ext=pkg,'.pdf'
        elif pkg.startswith(b'PK'):
         with zipfile.ZipFile(io.BytesIO(pkg)) as pz:
          pnames=set(pz.namelist())
          if 'xl/workbook.xml' in pnames:payload_raw,payload_ext=pkg,'.xlsx'
          elif 'word/document.xml' in pnames:payload_raw,payload_ext=pkg,'.docx'
        elif pkg.startswith(ole_magic):
         with olefile.OleFileIO(io.BytesIO(pkg)) as inner:
          if inner.exists('WordDocument'):payload_raw,payload_ext=pkg,'.doc'
          elif inner.exists('Workbook') or inner.exists('Book'):payload_raw,payload_ext=pkg,'.xls'
      elif ole.exists('WordDocument'):
       payload_raw,payload_ext=emb_raw,'.doc'
      elif ole.exists('Workbook') or ole.exists('Book'):
       payload_raw,payload_ext=emb_raw,'.xls'
    except Exception:pass
   if payload_ext in ('.xlsx','.xls','.docx','.doc','.pdf') and len(payload_raw)<=15*1024*1024:
    try:
     from .structured import parse_structured
     sub=parse_structured(payload_raw,payload_ext)
     for sc in sub.get('cells',[]):
      cells.append({**sc,'sheet':f'内嵌_{emb_base}_{sc["sheet"]}'})
     for sb in sub.get('blocks',[]):
      if sb.get('text','').strip():
       line+=1;blocks.append({'line':line,'text':sb['text'],'method':'docx_embedded','flow_section':flow_section,'part':'embedded','quality_flags':list(sb.get('quality_flags',[]))});lines.append(sb['text'])
     continue
    except Exception:pass
   embedded_attachments.append(emb_base)
  flags=[];seen=set();all_media=[n for n in z.namelist() if n.startswith('word/media/') and not n.endswith('/')]
  relationship_ns='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
  def collect_refs(root):
   all_refs=set();ole_refs=set()
   for node in root.iter():
    if node.tag==W+'object':
     for child in node.iter():
      for key,value in child.attrib.items():
       if key in (relationship_ns+'embed',relationship_ns+'id'):ole_refs.add(value)
    for key,value in node.attrib.items():
     if key in (relationship_ns+'embed',relationship_ns+'id'):all_refs.add(value)
   return all_refs,ole_refs
  media=[];ole_only_media=set()
  rel_sources=[('word/document.xml','word/_rels/document.xml.rels',tree)]
  for extra_name in sorted(n for n in names if re.fullmatch(r'word/(?:header|footer)\d*\.xml',n)):
   rel_path='word/_rels/'+extra_name.split('/',1)[1]+'.rels'
   if rel_path in names:
    try:rel_sources.append((extra_name,rel_path,xml_read(z,extra_name)))
    except ValueError:pass
  for _,rel_path,part_tree in rel_sources:
   if rel_path not in names:continue
   used,ole_used=collect_refs(part_tree)
   non_ole=used-ole_used
   for rel in xml_read(z,rel_path):
    target=rel.get('Target','')
    if rel.get('Type','').endswith('/image') and rel.get('TargetMode')!='External' and target.startswith('media/') and '..' not in target.split('/') and 'word/'+target in all_media:
     rid=rel.get('Id')
     full='word/'+target
     if rid in non_ole:
      if full not in media:media.append(full)
     elif rid in ole_used:
      ole_only_media.add(full)
  ole_only_media-=set(media)
  if all_media and not media and not ole_only_media:flags.append('docx_images_unchecked')
  for path in media:
   extension=path.rsplit('.',1)[-1].lower() if '.' in path else ''
   raw_image=z.read(path);digest=hashlib.sha256(raw_image).hexdigest()
   if digest in seen:continue
   seen.add(digest)
   try:
    from .structured import parse_image
    if extension not in ('png','jpg','jpeg'):
     converted=None
     try:
      from PIL import Image
      with Image.open(io.BytesIO(raw_image)) as img:
       buf=io.BytesIO();img.convert('RGB').save(buf,format='PNG');converted=buf.getvalue()
     except Exception:
      if extension in ('wmf','emf'):
       import os,shutil,subprocess,tempfile
       from pathlib import Path
       exe=os.getenv('BIAOZHENG_SOFFICE') or shutil.which('libreoffice') or shutil.which('soffice')
       if exe:
        with tempfile.TemporaryDirectory(prefix='bid-wmf-') as tmp:
         src=Path(tmp)/('img.'+extension);src.write_bytes(raw_image)
         out_dir=Path(tmp)/'out';out_dir.mkdir()
         run=subprocess.run([str(exe),'--headless','--nologo','--nodefault','--norestore','--convert-to','png','--outdir',str(out_dir),str(src)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
         png_out=out_dir/'img.png'
         if run.returncode==0 and png_out.is_file():converted=png_out.read_bytes()
     if converted is None:raise ValueError('unsupported_word_image')
     raw_image=converted;extension='png'
    image_result=parse_image(raw_image,'.'+extension)
    for block in image_result['blocks']:
     line+=1;blocks.append({'line':line,'text':block['text'],'method':'ocr','quality_flags':['verify_ocr','docx_image_unlocated']});lines.append(block['text'])
    flags.append('ocr_requires_review')
   except Exception:
    if 'docx_images_unchecked' not in flags:flags.append('docx_images_unchecked')
  if any(x.tag in (W+'ins',W+'del') for x in tree.iter()):flags.append('docx_tracked_changes_unchecked')
  if progress:progress(1,1)
  return {'pages':[{'location':'Word 正文','text':'\n'.join(lines),'status':'partial' if flags else ('ok' if lines else 'no_text')}],'blocks':blocks,'cells':cells,'quality_flags':list(dict.fromkeys(flags)),'embedded_attachments':embedded_attachments}
