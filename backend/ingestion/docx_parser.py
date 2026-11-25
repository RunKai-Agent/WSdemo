"""Bounded DOCX body and table extraction; never executes macros or external links."""
import io,zipfile,re,hashlib
from xml.etree import ElementTree as ET
from typing import Any
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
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
 return ''.join((x.text or '') if x.tag==W+'t' else '\t' if x.tag==W+'tab' else '\n' if x.tag in (W+'br',W+'cr') else '' for x in node.iter() if x.tag in (W+'t',W+'tab',W+'br',W+'cr')).strip()

def parse_docx(raw:bytes,progress=None)->dict[str,Any]:
 with safe_zip(raw) as z:
  tree=xml_read(z,'word/document.xml');body=tree.find(W+'body')
  if body is None:raise ValueError('Word 文档缺少正文')
  blocks=[];cells=[];lines=[];line=0;table=0;flow_section=0
  def consume_container(container,*,part='body'):
   nonlocal line,table,flow_section
   for item in container:
    if item.tag==W+'p':
     if part=='body' and item.find('.//'+W+'pageBreakBefore') is not None:flow_section+=1
     pieces=[]
     for node in item.iter():
      if node.tag==W+'t':pieces.append(node.text or '')
      elif node.tag==W+'tab':pieces.append('\t')
      elif node.tag in (W+'br',W+'cr'):pieces.append('\f' if node.get(W+'type')=='page' else '\n')
      elif node.tag==W+'lastRenderedPageBreak':pieces.append('\f')
     for n,value in enumerate(''.join(pieces).split('\f')):
      if n and part=='body':flow_section+=1
      value=value.strip()
      if value:
       line+=1;blocks.append({'line':line,'text':value,'method':'docx_text','flow_section':flow_section,'part':part,'quality_flags':[]});lines.append(value)
     if part=='body' and item.find('.//'+W+'sectPr') is not None:flow_section+=1
    elif item.tag==W+'tbl':
     table+=1;sheet=('Word表' if part=='body' else f'Word{part}表')+str(table)
     for row,element in enumerate(item.findall(W+'tr'),1):
      if row>5000:raise ValueError('Word 表格超过 5000 行')
      for col,cell in enumerate(element.findall(W+'tc'),1):
       if col>100:raise ValueError('Word 表格超过 100 列')
       value=text_of(cell)
       if value:
        cells.append({'sheet':sheet,'row':row,'column':col,'address':f'{row}:{col}','raw':value,'value':value,'quality_flags':[]})
        line+=1;blocks.append({'line':line,'text':value,'method':'docx_table','flow_section':flow_section,'part':part,'table_id':sheet,'table_row':row,'table_column':col,'quality_flags':[]});lines.append(value)
    if len(blocks)>10000 or len(cells)>10000:raise ValueError('Word 内容超过安全解析上限')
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
  flags=[];seen=set();all_media=[n for n in z.namelist() if n.startswith('word/media/') and not n.endswith('/')]
  relationship_ns='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
  used={value for node in tree.iter() for key,value in node.attrib.items() if key in (relationship_ns+'embed',relationship_ns+'id')}
  media=[];rels='word/_rels/document.xml.rels'
  if rels in z.namelist():
   for rel in xml_read(z,rels):
    target=rel.get('Target','')
    if rel.get('Id') in used and rel.get('Type','').endswith('/image') and rel.get('TargetMode')!='External' and target.startswith('media/') and '..' not in target.split('/') and 'word/'+target in all_media:media.append('word/'+target)
  if all_media and not media:flags.append('docx_images_unchecked')
  for path in media:
   extension=path.rsplit('.',1)[-1].lower() if '.' in path else ''
   raw_image=z.read(path);digest=hashlib.sha256(raw_image).hexdigest()
   if digest in seen:continue
   seen.add(digest)
   try:
    from .structured import parse_image
    if extension not in ('png','jpg','jpeg'):
     from PIL import Image
     with Image.open(io.BytesIO(raw_image)) as img:
      buf=io.BytesIO();img.convert('RGB').save(buf,format='PNG');raw_image=buf.getvalue();extension='png'
    image_result=parse_image(raw_image,'.'+extension)
    for block in image_result['blocks']:
     line+=1;blocks.append({'line':line,'text':block['text'],'method':'ocr','quality_flags':['verify_ocr','docx_image_unlocated']});lines.append(block['text'])
    flags.append('ocr_requires_review')
   except Exception:
    if 'docx_images_unchecked' not in flags:flags.append('docx_images_unchecked')
  if any(x.tag in (W+'ins',W+'del') for x in tree.iter()):flags.append('docx_tracked_changes_unchecked')
  if progress:progress(1,1)
  return {'pages':[{'location':'Word 正文','text':'\n'.join(lines),'status':'partial' if flags else ('ok' if lines else 'no_text')}],'blocks':blocks,'cells':cells,'quality_flags':list(dict.fromkeys(flags))}
