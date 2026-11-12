"""Bounded extraction of document-declared metadata, never OS/network provenance."""
import io, zipfile
from datetime import datetime, date
from pypdf import PdfReader
from openpyxl import load_workbook

METADATA_VERSION='s7-metadata-1'
PDF_FIELDS={'author':'/Author','creator':'/Creator','producer':'/Producer','title':'/Title','creation_time':'/CreationDate','modification_time':'/ModDate'}
XLSX_FIELDS={'author':'creator','last_modified_by':'lastModifiedBy','title':'title','created':'created','modified':'modified'}

def extract_file_metadata(raw:bytes,extension:str):
 if len(raw)>15*1024*1024:raise ValueError('文件超过15 MB')
 result={'parser_version':METADATA_VERSION,'format':extension,'fields':{},'warnings':['元数据可被修改，不能单独证明制作人','IP与上传记录未接入']}
 try:
  if extension=='.pdf':
   reader=PdfReader(io.BytesIO(raw),strict=False)
   if reader.is_encrypted:raise ValueError('PDF 已加密')
   source=reader.metadata or {}
   for label,key in PDF_FIELDS.items():
    value=source.get(key)
    if value is not None and str(value).strip():result['fields'][label]={'value':str(value)[:2000],'location':'PDF Info '+key}
  elif extension=='.docx':
   from .docx_parser import safe_zip,xml_read
   with safe_zip(raw) as archive:
    if 'docProps/core.xml' in archive.namelist():
     core=xml_read(archive,'docProps/core.xml')
     keys={'author':'{http://purl.org/dc/elements/1.1/}creator','last_modified_by':'{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}lastModifiedBy','title':'{http://purl.org/dc/elements/1.1/}title','created':'{http://purl.org/dc/terms/}created','modified':'{http://purl.org/dc/terms/}modified'}
     for label,key in keys.items():
      node=core.find(key)
      if node is not None and node.text and node.text.strip():result['fields'][label]={'value':node.text[:2000],'location':'docProps/core.xml '+label}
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
 result['status']='ok' if result['fields'] else 'unknown'
 return result
