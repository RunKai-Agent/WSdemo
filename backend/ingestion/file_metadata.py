"""Bounded extraction of document-declared metadata, never OS/network provenance."""
import io, zipfile, unicodedata
from pathlib import Path
from datetime import datetime, date
from pypdf import PdfReader
from openpyxl import load_workbook

METADATA_VERSION='s7-metadata-2-authors'
PDF_FIELDS={'author':'/Author','creator':'/Creator','producer':'/Producer','title':'/Title','creation_time':'/CreationDate','modification_time':'/ModDate'}
XLSX_FIELDS={'author':'creator','last_modified_by':'lastModifiedBy','title':'title','created':'created','modified':'modified'}

DEFAULT_AUTHORS={'anonymous','unknown','none','null','n/a','admin','administrator','user','用户','匿名','未知','作者','default','microsoft office user','windows user','python-openpyxl','wps','wps office','microsoft word','office','administrator user'}

def author_key(value):
 normalized=' '.join(unicodedata.normalize('NFKC',str(value or '')).split()).casefold()
 return normalized if normalized and normalized not in DEFAULT_AUTHORS else ''

def _author_status(result):
 fields=result['fields']; sources=result.get('author_sources',[])
 values={author_key(x['value']) for x in sources if author_key(x['value'])}
 if len(values)>1 or (len(sources)>1 and len({str(x['value']).strip().casefold() for x in sources})>1 and any(not author_key(x['value']) for x in sources)):
  result['author_status']='conflict';result['warnings'].append('PDF Info 与 XMP 作者不一致，保留原值待人工核验')
 elif values:
  result['author_status']='valid'
  if 'author' not in fields or not author_key(fields['author']['value']):
   fields['author']=next(x for x in sources if author_key(x['value']))
 else:
  result['author_status']='default' if sources else 'missing'

def extract_file_metadata(raw:bytes|Path,extension:str):
 from .limits import PDF_BYTES,OTHER_BYTES
 if (raw.stat().st_size if isinstance(raw,Path) else len(raw))>(PDF_BYTES if extension=='.pdf' else OTHER_BYTES):raise ValueError('文件超过允许大小')
 result={'parser_version':METADATA_VERSION,'format':extension,'fields':{},'warnings':['元数据可被修改，不能单独证明制作人','IP与上传记录未接入']}
 try:
  if extension=='.pdf':
   with (raw.open('rb') if isinstance(raw,Path) else io.BytesIO(raw)) as stream:
    reader=PdfReader(stream,strict=False)
    if reader.is_encrypted:raise ValueError('PDF 已加密')
    source=reader.metadata or {}
    for label,key in PDF_FIELDS.items():
     value=source.get(key)
     if value is not None and str(value).strip():result['fields'][label]={'value':str(value)[:2000],'location':'PDF Info '+key}
    authors=[]
    if 'author' in result['fields']:authors.append(result['fields']['author'])
    try:
     xmp=reader.xmp_metadata
     for value in (xmp.dc_creator or []) if xmp else []:
      if str(value).strip():authors.append({'value':str(value)[:2000],'location':'PDF XMP dc:creator'})
    except Exception:result['warnings'].append('PDF XMP 作者无法读取');result['author_read_error']=True
    result['author_sources']=authors
  elif (extension=='.doc' and not raw.startswith(b'PK')) or (extension=='.docx' and raw.startswith(bytes.fromhex('D0CF11E0A1B11AE1'))):
   import olefile
   with olefile.OleFileIO(io.BytesIO(raw)) as doc:
    if not doc.exists('WordDocument'):raise ValueError('不是有效的旧版 Word 原件')
    with doc.openstream('WordDocument') as stream:
     header=stream.read(12)
    if len(header)<12 or int.from_bytes(header[10:12],'little')&0x0100:
     raise ValueError('旧版 Word 已加密或文件损坏')
    if not doc.exists('\x05SummaryInformation'):
     result['warnings'].append('原始 DOC 无 SummaryInformation 属性')
    else:
     meta=doc.get_metadata()
     codepage=(meta.codepage & 0xffff) if meta.codepage is not None else 1252
     encoding={1200:'utf-16-le',1201:'utf-16-be',65001:'utf-8'}.get(codepage,f'cp{codepage}')
     for label,attr,pid in [('author','author',4),('last_modified_by','last_saved_by',8),('creator','creating_application',18)]:
      value=getattr(meta,attr,None)
      if isinstance(value,bytes):
       # MS-OLEPS VT_LPSTR / VT_LPWSTR values are NUL-terminated; strip trailing
       # padding or adjacent stream bytes exposed by WPS / legacy writers.
       if encoding in ('utf-16-le','utf-16-be'):
        idx=next((i for i in range(0,len(value)-1,2) if value[i:i+2]==b'\x00\x00'),None)
        if idx is not None:value=value[:idx]
       else:
        value=value.split(b'\x00',1)[0]
       try:value=value.decode(encoding,errors='strict')
       except (UnicodeError,LookupError):
        result['warnings'].append('DOC 属性编码无法确认：'+label)
        if label=='author':result['author_read_error']=True
        continue
      if isinstance(value,str):
       value=value.split('\x00',1)[0]
      if value and str(value).strip():result['fields'][label]={'value':str(value).strip()[:2000],'location':f'DOC SummaryInformation PIDSI_{"AUTHOR" if pid==4 else "LASTAUTHOR" if pid==8 else "APPNAME"}'}
  elif extension in ('.docx','.doc'):
   from .docx_parser import safe_zip,xml_read
   import hashlib
   with safe_zip(raw) as archive:
    namelist=set(archive.namelist())
    if 'docProps/core.xml' in namelist:
     core=xml_read(archive,'docProps/core.xml')
     keys={'author':'{http://purl.org/dc/elements/1.1/}creator','last_modified_by':'{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}lastModifiedBy','title':'{http://purl.org/dc/elements/1.1/}title','created':'{http://purl.org/dc/terms/}created','modified':'{http://purl.org/dc/terms/}modified'}
     for label,key in keys.items():
      node=core.find(key)
      if node is not None and node.text and node.text.strip():result['fields'][label]={'value':node.text[:2000],'location':'docProps/core.xml '+label}
    # Digital forensics: collect Word rsid editing session IDs and embedded raster image hashes.
    w_ns='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    rsids=set()
    if 'word/settings.xml' in namelist:
     try:
      settings_root=xml_read(archive,'word/settings.xml')
      for node in settings_root.iter(w_ns+'rsid'):
       val=node.get(w_ns+'val','')
       if len(val)==8:rsids.add(val.upper())
     except ValueError:pass
    if 'word/document.xml' in namelist:
     try:
      doc_root=xml_read(archive,'word/document.xml')
      for node in doc_root.iter():
       for attr in (w_ns+'rsidR',w_ns+'rsidRPr',w_ns+'rsidP'):
        val=node.get(attr,'')
        if len(val)==8:rsids.add(val.upper())
        if len(rsids)>=500:break
       if len(rsids)>=500:break
     except ValueError:pass
    img_hashes=set()
    for name in sorted(namelist):
     if name.startswith('word/media/') and not name.endswith('/') and not name.lower().endswith(('.wmf','.emf')):
      blob=archive.read(name)
      if len(blob)>=2048:
       img_hashes.add(hashlib.sha256(blob).hexdigest())
    if rsids or img_hashes:
     result['forensics']={'rsids':sorted(rsids),'image_hashes':sorted(img_hashes)}
  elif extension=='.xlsx':
   with zipfile.ZipFile(io.BytesIO(raw)) as archive:
    if sum(z.file_size for z in archive.infolist())>100*1024*1024:raise ValueError('表格解压后超过100 MB')
   wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
   try:
    for label,key in XLSX_FIELDS.items():
     value=getattr(wb.properties,key,None)
     if value is not None and str(value).strip():result['fields'][label]={'value':value.isoformat() if isinstance(value,(datetime,date)) else str(value)[:2000],'location':'docProps/core.xml '+key}
   finally:wb.close()
  else:
   result['status']='not_supported';result['warnings'].append('该格式未实现元数据读取');return result
 except ValueError:raise
 except Exception as e:raise ValueError('文件元数据无法读取') from e
 result.setdefault('author_sources',[result['fields']['author']] if 'author' in result['fields'] else [])
 _author_status(result)
 if result.get('author_read_error'):result['author_status']='unreadable'
 result['status']='ok' if result['fields'] else 'unknown'
 return result
