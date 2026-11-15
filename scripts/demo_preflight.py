"""Read-only deployment checks and a real local LibreOffice DOC round-trip."""
import argparse,hashlib,os,shutil,subprocess,tempfile
from pathlib import Path

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--warm-ocr',action='store_true');args=parser.parse_args()
 if os.getenv('BIAOZHENG_TESTING')=='1':raise SystemExit('部署环境不得开启BIAOZHENG_TESTING')
 from backend.config import ROOT,DATA_DIR
 if os.getenv('BIAOZHENG_TESTING')=='1':raise SystemExit('部署配置中禁止测试模式')
 from backend.security import initialize
 initialize()
 from backend.config import ROOT,DATA_DIR
 from backend.ingestion.legacy_doc import convert_legacy_doc
 from backend.ingestion.structured import parse_structured
 from pydivsufsort import divsufsort,kasai
 if len(divsufsort('部署核验'.encode()))!=len('部署核验'.encode()):raise SystemExit('文本比对组件自检失败')
 if not (ROOT/'frontend/dist/index.html').is_file():raise SystemExit('缺少前端生产构建')
 if list((ROOT/'frontend/dist').rglob('*.map')):raise SystemExit('生产构建不得包含源码映射')
 executable=os.getenv('BIAOZHENG_SOFFICE') or shutil.which('libreoffice') or shutil.which('soffice')
 if not executable:raise SystemExit('请安装 libreoffice-writer')
 marker='演示DOC转换核验 DEMO-DOC-2026'
 with tempfile.TemporaryDirectory(prefix='demo-doc-check-') as tmp:
  root=Path(tmp);source=root/'check.txt';source.write_text(marker,encoding='utf-8');profile=root/'profile'
  r=subprocess.run([executable,'-env:UserInstallation='+profile.as_uri(),'--headless','--convert-to','doc:MS Word 97','--outdir',tmp,str(source)],capture_output=True,timeout=45)
  path=root/'check.doc'
  if r.returncode or not path.is_file():raise SystemExit('LibreOffice DOC测试文件生成失败')
  raw=path.read_bytes();before=hashlib.sha256(raw).hexdigest();parsed=parse_structured(raw,'.doc')
  if marker not in '\n'.join(p['text'] for p in parsed['pages']) or hashlib.sha256(path.read_bytes()).hexdigest()!=before:raise SystemExit('DOC转换核验失败')
  if not convert_legacy_doc(raw).startswith(b'PK'):raise SystemExit('DOCX输出无效')
 free=shutil.disk_usage(DATA_DIR).free//(1024**3)
 if free<3:raise SystemExit('可用空间低于3GiB，请先清理或扩容')
 if args.warm_ocr:
  model_dir=os.getenv('BIAOZHENG_OCR_MODEL_DIR')
  if not model_dir or not Path(model_dir).resolve().is_relative_to(DATA_DIR.resolve()):raise SystemExit('OCR缓存必须配置在可写数据目录中')
  from rapidocr import RapidOCR
  ocr=RapidOCR(params={'Global.model_root_dir':model_dir})
  if Path(ocr.cfg.Global.model_root_dir).resolve()!=Path(model_dir).resolve():raise SystemExit('OCR缓存目录未生效')
 print(f'部署预检通过：账号、访问地址、生产构建、真实DOC转换及原件保持；可用空间{free}GiB。')
if __name__=='__main__':main()
