"""Bounded macOS/LibreOffice DOC conversion; original file is never modified."""
import os,selectors,subprocess,tempfile,time,sys,shutil,signal,threading
from pathlib import Path

MAX_CONVERTED=30*1024*1024

def _mac_convert(raw:bytes)->bytes:
 if not raw.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):raise ValueError('DOC 格式损坏，请另存为 DOCX 或 PDF')
 executable=Path('/usr/bin/textutil')
 if not executable.is_file():raise ValueError('本机缺少 DOC 转换组件，请另存为 DOCX 或 PDF')
 with tempfile.TemporaryDirectory(prefix='bid-doc-') as tmp:
  source=Path(tmp)/'source.doc';source.write_bytes(raw)
  try:process=subprocess.Popen([str(executable),'-convert','docx','-format','doc','-noload','-nostore','-stdout',str(source)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
  except OSError as exc:raise ValueError('DOC 转换组件无法启动，请另存为 DOCX 或 PDF') from exc
  selector=selectors.DefaultSelector();data=bytearray();deadline=time.monotonic()+30
  try:
   selector.register(process.stdout,selectors.EVENT_READ)
   while True:
    remaining=deadline-time.monotonic()
    if remaining<=0:raise ValueError('DOC 转换超时，请另存为 DOCX 或 PDF')
    events=selector.select(min(remaining,1))
    if not events:
     if process.poll() is not None:break
     continue
    chunk=os.read(process.stdout.fileno(),65536)
    if not chunk:break
    data.extend(chunk)
    if len(data)>MAX_CONVERTED:raise ValueError('DOC 转换结果超过安全上限')
   if process.wait(timeout=max(0.1,deadline-time.monotonic()))!=0 or not data.startswith(b'PK'):raise ValueError('DOC 无法转换，请另存为 DOCX 或 PDF')
   return bytes(data)
  except subprocess.TimeoutExpired as exc:raise ValueError('DOC 转换超时，请另存为 DOCX 或 PDF') from exc
  finally:
   selector.close()
   if process.poll() is None:process.kill();process.wait()
   if process.stdout:process.stdout.close()


_conversion_lock=threading.Lock()
def convert_legacy_doc(raw:bytes)->bytes:
 if not raw.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):raise ValueError('DOC 格式损坏，请另存为 DOCX 或 PDF')
 with _conversion_lock:
  if sys.platform=='darwin' and Path('/usr/bin/textutil').is_file() and not os.getenv('BIAOZHENG_SOFFICE'):return _mac_convert(raw)
  executable=os.getenv('BIAOZHENG_SOFFICE') or shutil.which('libreoffice') or shutil.which('soffice')
  if not executable:raise ValueError('服务器缺少 DOC 转换组件，请安装 libreoffice-writer，或另存为 DOCX/PDF')
  with tempfile.TemporaryDirectory(prefix='bid-doc-') as tmp:
   root=Path(tmp);source=root/'source.doc';source.write_bytes(raw);out=root/'out';out.mkdir();profile=root/'profile';user=profile/'user';user.mkdir(parents=True)
   (user/'registrymodifications.xcu').write_text('<oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item><item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item></oor:items>')
   cmd=[str(executable),'-env:UserInstallation='+profile.as_uri(),'--headless','--nologo','--nodefault','--norestore','--convert-to','docx:Office Open XML Text','--outdir',str(out),str(source)]
   env={'HOME':tmp,'TMPDIR':tmp,'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','SAL_USE_VCLPLUGIN':'svp'}
   try:process=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,start_new_session=True)
   except OSError as exc:raise ValueError('DOC 转换组件无法启动，请另存为 DOCX 或 PDF') from exc
   target=out/'source.docx';deadline=time.monotonic()+45
   try:
    while process.poll() is None:
     if time.monotonic()>deadline:raise ValueError('DOC 转换超时，请另存为 DOCX 或 PDF')
     if target.exists() and target.stat().st_size>MAX_CONVERTED:raise ValueError('DOC 转换结果超过安全上限')
     time.sleep(.05)
    if process.returncode or not target.is_file() or target.is_symlink():raise ValueError('DOC 无法转换，请另存为 DOCX 或 PDF')
    if target.stat().st_size>MAX_CONVERTED:raise ValueError('DOC 转换结果超过安全上限')
    data=target.read_bytes()
    if not data.startswith(b'PK'):raise ValueError('DOC 无法转换，请另存为 DOCX 或 PDF')
    return data
   finally:
    try:os.killpg(process.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    process.wait()

def parse_html_or_rtf_doc(raw:bytes)->dict:
 """Fallback parser for RTF or HTML/MHTML files saved with a .doc extension."""
 import re
 from html.parser import HTMLParser
 head=raw[:512].lstrip()
 if head.startswith(b'{\\rtf'):
  has_raw_utf8=any(b>=0x80 for b in raw[:4096]) and b'\\ansicpg' not in raw[:512] and b"\\'" not in raw[:1024]
  if not has_raw_utf8 and sys.platform=='darwin' and Path('/usr/bin/textutil').is_file() and not os.getenv('BIAOZHENG_SOFFICE'):
   with tempfile.TemporaryDirectory(prefix='bid-rtf-') as tmp:
    src=Path(tmp)/'source.rtf';src.write_bytes(raw)
    run=subprocess.run(['/usr/bin/textutil','-convert','docx','-format','rtf','-noload','-nostore','-stdout',str(src)],capture_output=True,timeout=30)
    if run.returncode==0 and run.stdout.startswith(b'PK'):
     from .docx_parser import parse_docx
     res=parse_docx(run.stdout);res['quality_flags'].append('legacy_doc_converted');return res
  # Lightweight RTF text extraction fallback when no external converter is available.
  text=''
  for enc in ('utf-8','gb18030','cp1252'):
   try:text=raw.decode(enc);break
   except UnicodeError:continue
  if not text:text=raw.decode('utf-8',errors='ignore')
  text=re.sub(r"\\'([0-9a-fA-F]{2})",lambda m:bytes.fromhex(m.group(1)).decode('gb18030',errors='ignore'),text)
  text=re.sub(r'\\u(-?\d+)\??',lambda m:chr(int(m.group(1)) & 0xffff),text)
  text=re.sub(r'\\par\b|\\line\b','\n',text)
  text=re.sub(r'\\[a-zA-Z]+-?\d* ?|[{}]','',text)
  lines=[ln.strip() for ln in text.splitlines() if ln.strip()]
  blocks=[{'line':i,'text':ln,'method':'rtf_text','quality_flags':[]} for i,ln in enumerate(lines,1)]
  return {'pages':[{'location':'Word 正文','text':'\n'.join(lines),'status':'ok' if lines else 'no_text'}],'blocks':blocks,'cells':[],'quality_flags':['legacy_doc_converted']}
 # HTML / MHTML saved as .doc
 decoded=''
 head_lower=raw[:1024].lower()
 if b'mime-version:' in head_lower or b'content-type: multipart/' in head_lower:
  import email
  msg=email.message_from_bytes(raw)
  html_parts=[]
  for part in (msg.walk() if msg.is_multipart() else [msg]):
   ctype=(part.get_content_type() or '').lower()
   if ctype in ('text/html','text/plain'):
    payload=part.get_payload(decode=True)
    if payload:
     cs=part.get_content_charset() or 'utf-8'
     for enc in (cs,'utf-8-sig','gb18030','utf-16'):
      try:html_parts.append(payload.decode(enc));break
      except (UnicodeError,LookupError):continue
    if ctype=='text/html' and html_parts:break
  if html_parts:decoded='\n'.join(html_parts)
 if not decoded:
  for enc in ('utf-8-sig','gb18030','utf-16'):
   try:decoded=raw.decode(enc);break
   except UnicodeError:continue
 if not decoded:decoded=raw.decode('utf-8',errors='ignore')
 class _DocHTML(HTMLParser):
  def __init__(self):
   super().__init__();self.skip=False;self.buf=[];self.lines=[];self.in_td=False;self.td_buf=[];self.table_idx=0;self.row_idx=0;self.col_idx=0;self.cells=[]
  def handle_starttag(self,tag,attrs):
   t=tag.lower()
   if t in ('script','style'):self.skip=True
   elif t=='table':self.table_idx+=1;self.row_idx=0
   elif t=='tr':self.row_idx+=1;self.col_idx=0
   elif t in ('td','th'):self.in_td=True;self.col_idx+=1;self.td_buf=[]
  def handle_endtag(self,tag):
   t=tag.lower()
   if t in ('script','style'):self.skip=False
   elif t in ('td','th') and self.in_td:
    val=''.join(self.td_buf).strip()
    if val:self.cells.append({'sheet':f'HTML表{self.table_idx}','row':self.row_idx,'column':self.col_idx,'address':f'{self.row_idx}:{self.col_idx}','raw':val,'value':val,'quality_flags':[]})
    self.in_td=False
   elif t in ('p','div','br','li','tr','h1','h2','h3','h4','h5','h6'):
    val=''.join(self.buf).strip()
    if val:self.lines.append(val)
    self.buf=[]
  def handle_data(self,data):
   if self.skip:return
   if self.in_td:self.td_buf.append(data)
   self.buf.append(data)
 parser=_DocHTML();parser.feed(decoded)
 tail=''.join(parser.buf).strip()
 if tail:parser.lines.append(tail)
 blocks=[{'line':i,'text':ln,'method':'html_doc_text','quality_flags':[]} for i,ln in enumerate(parser.lines,1)]
 return {'pages':[{'location':'Word 正文','text':'\n'.join(parser.lines),'status':'ok' if parser.lines else 'no_text'}],'blocks':blocks,'cells':parser.cells,'quality_flags':['legacy_doc_converted']}

def convert_legacy_xls(raw:bytes)->bytes:
 if not raw.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):raise ValueError('XLS 格式损坏，请另存为 XLSX')
 executable=os.getenv('BIAOZHENG_SOFFICE') or shutil.which('libreoffice') or shutil.which('soffice')
 if not executable:raise ValueError('服务器缺少 XLS 转换组件，请安装 libreoffice-calc 或另存为 XLSX')
 with _conversion_lock,tempfile.TemporaryDirectory(prefix='bid-xls-') as tmp:
  root=Path(tmp);source=root/'source.xls';source.write_bytes(raw);out=root/'out';out.mkdir();profile=root/'profile';profile.mkdir()
  cmd=[str(executable),'-env:UserInstallation='+profile.as_uri(),'--headless','--nologo','--nodefault','--norestore','--convert-to','xlsx','--outdir',str(out),str(source)]
  run=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=45)
  target=out/'source.xlsx'
  if run.returncode or not target.is_file():raise ValueError('XLS 无法转换，请另存为 XLSX')
  return target.read_bytes()
