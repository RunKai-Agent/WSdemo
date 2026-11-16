"""Content-checked dependency caches, isolated from mutable releases and case data."""
import argparse,fcntl,hashlib,json,os,platform,re,shutil,subprocess,sys,uuid
from pathlib import Path

MARKER='.biaozheng-dependencies.json'
def digest(data):return hashlib.sha256(data).hexdigest()
def tree(root):
 values=[]
 for p in sorted(root.rglob('*')):
  relative=p.relative_to(root)
  if p.name==MARKER or '__pycache__' in relative.parts or p.suffix in ('.pyc','.pyo'):continue
  if p.is_symlink():values.append([str(relative),'link',os.readlink(p)])
  elif p.is_file():values.append([str(relative),'file',digest(p.read_bytes())])
 return digest(json.dumps(values,ensure_ascii=False).encode())
def ready(path,key):
 try:
  if path.is_symlink() or not path.is_dir():return False
  saved=json.loads((path/MARKER).read_text())
  return saved.get('version')==1 and saved.get('key')==key and saved['tree']==tree(path)
 except (OSError,ValueError,KeyError):return False
def seal(path,key):
 (path/MARKER).write_text(json.dumps({'version':1,'key':key,'tree':tree(path)}))
def secure(root,group=None):
 for p in [root,*root.rglob('*')]:
  if p.is_symlink():continue
  if group:shutil.chown(p,user='root',group=group)
  mode=0o750 if p.is_dir() or p.stat().st_mode&0o111 else 0o640
  p.chmod(mode)
def safe_cache(path):
 path=Path(path).absolute()
 if path.is_symlink():raise RuntimeError('依赖缓存根目录不能是符号链接')
 path.mkdir(parents=True,exist_ok=True)
 return path

def frontend(source,cache):
 source=Path(source);cache=safe_cache(cache)
 version=subprocess.check_output(['node','--version']).decode().strip()
 key=digest(b'frontend-v1\n'+version.encode()+platform.system().encode()+platform.machine().encode()+(source/'package.json').read_bytes()+(source/'package-lock.json').read_bytes())
 target=cache/key
 if not ready(target,key):
  # Callers hold the build lock through compilation; no other build uses this tree.
  if target.is_symlink():raise RuntimeError('前端依赖缓存路径异常')
  if target.exists():shutil.rmtree(target)
  target.mkdir()
  for name in ('package.json','package-lock.json'):shutil.copy2(source/name,target/name)
  try:
   subprocess.run(['npm','ci','--ignore-scripts','--no-audit','--no-fund','--prefer-offline','--cache',str(cache.parent/'npm')],cwd=target,check=True,stdout=sys.stderr)
   subprocess.run(['npm','ls','--all','--offline','--json'],cwd=target,check=True,stdout=subprocess.DEVNULL)
   seal(target,key)
  except BaseException:
   shutil.rmtree(target);raise
  print('前端依赖已缓存，后续同锁文件更新直接复用。',file=sys.stderr)
 else:print('前端依赖校验通过，跳过npm ci和依赖下载。',file=sys.stderr)
 # Keep this and one previous complete dependency tree; never remove unknown paths.
 old=sorted((p for p in cache.iterdir() if re.fullmatch('[a-f0-9]{64}',p.name) and p!=target and not p.is_symlink() and (p/MARKER).is_file()),key=lambda p:p.stat().st_mtime,reverse=True)
 for p in old[1:]:shutil.rmtree(p)
 return target/'node_modules'

def environment(release,cache,python,group=None):
 release=Path(release);cache=safe_cache(cache)
 runtime=subprocess.check_output([python,'-c','import sys,sysconfig,platform,json;print(json.dumps([sys.version,sys.executable,sysconfig.get_config_var("SOABI"),platform.machine(),platform.libc_ver(),platform.system()]))'])
 key=digest(b'python-environment-v1\n'+runtime+(release/'requirements-lock.txt').read_bytes()+(release/'scripts/install_demo_dependencies.py').read_bytes())
 with (cache/'.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  for candidate in sorted(cache.glob(key+'-*'),reverse=True):
   if ready(candidate,key):
    subprocess.run([str(candidate/'bin/python'),'-m','pip','check'],check=True,stdout=sys.stderr)
    print('Python依赖环境校验通过，跳过pip安装和依赖下载。',file=sys.stderr)
    return candidate
  # Build at its permanent path: moving a venv breaks console-script shebangs.
  target=cache/(key+'-'+uuid.uuid4().hex[:12]);target.mkdir(mode=0o750)
  try:
   subprocess.run([python,'-m','venv',str(target)],check=True,stdout=sys.stderr)
   subprocess.run([str(target/'bin/python'),str(release/'scripts/install_demo_dependencies.py'),'--lock',str(release/'requirements-lock.txt')],check=True,stdout=sys.stderr)
   subprocess.run([str(target/'bin/python'),'-m','pip','check'],check=True,stdout=sys.stderr)
   secure(target,group);seal(target,key)
   if group:shutil.chown(target/MARKER,user='root',group=group)
   (target/MARKER).chmod(0o640)
  except BaseException:
   shutil.rmtree(target);raise
  print('已建立独立Python依赖缓存；后续同锁文件版本直接复用。',file=sys.stderr)
  return target

def prune_environments(cache,releases,current):
 cache=Path(cache).resolve();releases=Path(releases);used=set()
 if not cache.is_dir():return
 roots=[p for p in releases.iterdir() if p.is_dir() and not p.is_symlink()] if releases.exists() else []
 if Path(current).exists():roots.append(Path(current).resolve())
 for release in roots:
  env=release/'.venv'
  if env.is_symlink():used.add(env.resolve())
 with (cache/'.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  for p in cache.iterdir():
   if re.fullmatch('[a-f0-9]{64}-[a-f0-9]{12}',p.name) and not p.is_symlink() and p.is_dir() and (p/MARKER).is_file() and p.resolve() not in used:shutil.rmtree(p)

def main():
 p=argparse.ArgumentParser();sub=p.add_subparsers(dest='mode',required=True)
 f=sub.add_parser('frontend');f.add_argument('source',type=Path);f.add_argument('cache',type=Path)
 e=sub.add_parser('python');e.add_argument('release',type=Path);e.add_argument('cache',type=Path);e.add_argument('--python',default='/usr/bin/python3.12');e.add_argument('--group')
 k=sub.add_parser('lock');k.add_argument('path',type=Path);k.add_argument('command',nargs=argparse.REMAINDER)
 q=sub.add_parser('prune');q.add_argument('cache',type=Path);q.add_argument('releases',type=Path);q.add_argument('current',type=Path)
 a=p.parse_args()
 if a.mode=='frontend':print(frontend(a.source,a.cache))
 elif a.mode=='python':print(environment(a.release,a.cache,a.python,a.group))
 elif a.mode=='prune':prune_environments(a.cache,a.releases,a.current)
 else:
  with a.path.open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX)
   env=dict(os.environ,BIAOZHENG_BUILD_CACHE_LOCKED='1')
   raise SystemExit(subprocess.run(a.command,env=env).returncode)
if __name__=='__main__':main()
