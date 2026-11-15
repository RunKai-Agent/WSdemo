"""Interactive single-user setup; never prints a password or password hash."""
import argparse,getpass,json,os,secrets,tempfile,sys
from pathlib import Path
from backend.security import password_hash

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--data-dir',type=Path,default=Path('data'));parser.add_argument('--username',default='demo');args=parser.parse_args()
 username=args.username.strip()
 if not username or len(username)>100:raise SystemExit('账号长度应为1至100个字符')
 if not sys.stdin.isatty():raise SystemExit('请在交互终端配置密码，不接受管道输入')
 password=getpass.getpass('设置展示账号密码（至少12位）：')
 if len(password)<12 or len(password)>1024:raise SystemExit('密码长度应为12至1024个字符')
 if password!=getpass.getpass('再次输入密码：'):raise SystemExit('两次密码不一致')
 args.data_dir.mkdir(parents=True,exist_ok=True);target=args.data_dir/'demo-auth.json'
 if target.is_symlink():raise SystemExit('拒绝写入符号链接')
 fd,tmp=tempfile.mkstemp(prefix='.demo-auth-',dir=args.data_dir)
 try:
  with os.fdopen(fd,'w') as f:json.dump({'username':username,'password_hash':password_hash(password),'generation':secrets.token_hex(16)},f)
  os.chmod(tmp,0o600);os.replace(tmp,target)
 finally:
  if Path(tmp).exists():Path(tmp).unlink()
 print('账号已保存。修改密码会使原有登录会话失效；不会修改案件和模型配置。')
if __name__=='__main__':main()
