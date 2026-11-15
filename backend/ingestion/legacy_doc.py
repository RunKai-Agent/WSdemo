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
