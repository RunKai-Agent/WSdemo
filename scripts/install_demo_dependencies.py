"""Install a fresh demo venv from an explicit index, ignoring machine pip overrides."""
import argparse,os,platform,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_INDEX='https://mirrors.aliyun.com/pypi/simple'

def install_environment(source=None):
 index=(source or os.getenv('BIAOZHENG_PIP_INDEX_URL') or DEFAULT_INDEX).rstrip('/')
 url=urlsplit(index)
 if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment:
  raise ValueError('依赖源必须是无认证信息的HTTPS地址')
 # A global/user pip.conf or environment may point at an incomplete mirror.
 # Preserve system proxy/certificate settings, but select one package index.
 env={k:v for k,v in os.environ.items() if not k.upper().startswith('PIP_')}
 env.update(PIP_CONFIG_FILE=os.devnull,PIP_DISABLE_PIP_VERSION_CHECK='1',PIP_NO_INPUT='1',PIP_REQUIRE_VIRTUALENV='1')
 return index,env

def commands(python,lock,index):
 return [[python,'-m','pip','install','--cache-dir','/var/cache/biaozheng/pip','--index-url',index,'--upgrade','pip'],
         [python,'-m','pip','install','--cache-dir','/var/cache/biaozheng/pip','--index-url',index,'-r',str(lock)]]

def main():
 p=argparse.ArgumentParser();p.add_argument('--lock',type=Path,required=True);a=p.parse_args()
 if sys.prefix==sys.base_prefix:raise SystemExit('仅允许在项目虚拟环境中安装，不修改系统Python')
 if sys.version_info<(3,12):raise SystemExit('当前锁定依赖要求Python 3.12以上')
 if not a.lock.is_file():raise SystemExit('依赖锁文件不存在')
 try:index,env=install_environment()
 except ValueError as e:raise SystemExit(str(e))
 print(f'依赖安装环境：Python {platform.python_version()}，{platform.system()} {platform.machine()}，源 {index}',flush=True)
 for command in commands(sys.executable,a.lock,index):subprocess.run(command,env=env,check=True)
if __name__=='__main__':main()
