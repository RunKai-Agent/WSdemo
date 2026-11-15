"""Create a private runtime environment interactively, without shell-history secrets."""
import argparse,getpass,json,os,tempfile,sys
from pathlib import Path
from urllib.parse import urlsplit

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--https-domain');a=p.parse_args()
 old={}
 if a.output.exists():
  from dotenv import dotenv_values
  old=dict(dotenv_values(a.output))
 if a.https_domain:
  domain=a.https_domain
  if not domain or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-' for c in domain):raise SystemExit('域名格式无效')
  old['BIAOZHENG_PUBLIC_ORIGIN']='https://'+domain;old['BIAOZHENG_ALLOW_HTTP_LOCAL']='0'
 else:
  if not sys.stdin.isatty():raise SystemExit('请在交互终端输入模型密钥，不接受管道输入')
  base=input('模型兼容接口地址（不含密钥）：').strip();model=input('模型名称 [qwen3.7-max-2026-06-08]：').strip() or 'qwen3.7-max-2026-06-08';key=getpass.getpass('模型API密钥（不会显示）：').strip()
  if urlsplit(base).scheme!='https' or not urlsplit(base).hostname or not key:raise SystemExit('需要HTTPS模型地址和有效密钥')
  old.update(OPENAI_BASE_URL=base,OPENAI_MODEL=model,OPENAI_API_KEY=key,BIAOZHENG_PUBLIC_ORIGIN='http://127.0.0.1:18765',BIAOZHENG_ALLOW_HTTP_LOCAL='1')
 old['BIAOZHENG_OCR_MODEL_DIR']='/var/lib/biaozheng/data/ocr-models'
 old.pop('BIAOZHENG_TESTING',None);old.pop('BIAOZHENG_FORCE_AUTH',None)
 a.output.parent.mkdir(parents=True,exist_ok=True);fd,tmp=tempfile.mkstemp(dir=a.output.parent)
 try:
  with os.fdopen(fd,'w') as f:
   for k,v in old.items():
    if not k.replace('_','').isalnum() or '\n' in str(v):raise SystemExit('配置内容无效')
    f.write(k+'='+json.dumps(str(v),ensure_ascii=False)+'\n')
  os.chmod(tmp,0o600);os.replace(tmp,a.output)
 finally:
  if Path(tmp).exists():Path(tmp).unlink()
 print('运行配置已保存；没有输出密钥。')
if __name__=='__main__':main()
