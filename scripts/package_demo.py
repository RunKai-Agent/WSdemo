"""Allow-list release archive: runtime code, built assets and licenses only."""
import argparse,hashlib,json,re,shutil,tarfile,tempfile
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--dist',type=Path,default=Path('frontend/dist'));p.add_argument('--output',type=Path,required=True);p.add_argument('--revision');p.add_argument('--node-version');a=p.parse_args();root=Path(__file__).resolve().parent.parent
 if a.revision and not re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}',a.revision):raise SystemExit('提交ID格式无效')
 dist=a.dist.resolve()
 if not (dist/'index.html').is_file() or list(dist.rglob('*.map')):raise SystemExit('需要无源码映射的前端生产构建')
 a.output.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='demo-release-') as tmp:
  stage=Path(tmp)
  for name in ('backend','skills','third_party'):
   shutil.copytree(root/name,stage/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.DS_Store','.env','.git'))
  (stage/'frontend').mkdir();shutil.copytree(dist,stage/'frontend/dist');(stage/'static').mkdir();(stage/'scripts').mkdir();(stage/'scripts/__init__.py').touch()
  shutil.copy2(root/'static/design-tokens.css',stage/'static/design-tokens.css')
  for name in ('configure_demo.py','configure_demo_runtime.py','demo_preflight.py','install_demo_dependencies.py','prepare_analysis_models.py'):
   shutil.copy2(root/'scripts'/name,stage/'scripts'/name)
  for name in ('requirements-lock.txt','requirements.txt','LICENSE','NOTICE'):
   if (root/name).is_file():shutil.copy2(root/name,stage/name)
  if a.revision:(stage/'build-version.json').write_text(json.dumps({'git_commit':a.revision,'node_version':a.node_version,'lock_sha256':hashlib.sha256((root/'frontend/package-lock.json').read_bytes()).hexdigest()},indent=2))
  manifest={str(f.relative_to(stage)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(stage.rglob('*')) if f.is_file()}
  (stage/'release-manifest.json').write_text(json.dumps(manifest,indent=2))
  with tarfile.open(a.output,'w:gz') as tar:
   for f in sorted(stage.iterdir()):tar.add(f,arcname=f.name,filter=lambda info:None if info.issym() or info.islnk() else info)
 print('部署包已生成；不含案件、Git、设计文档、测试与运行产物。私有安装预置沿用既有配置，不向浏览器提供。')
if __name__=='__main__':main()
