"""Explicit, bounded, hash-verified provisioning; analysis never downloads implicitly."""
import argparse,hashlib,json,os,tempfile,urllib.request,shutil
from pathlib import Path

def prepare(directory,from_directory=None):
 manifest=json.loads((Path(__file__).resolve().parents[1]/'backend/material_analysis/model-manifest.json').read_text())
 root=Path(directory);root.mkdir(parents=True,exist_ok=True)
 if root.is_symlink():raise ValueError('模型目录不能是符号链接')
 needed=sum(item['size'] for name,item in manifest['files'].items() if not (root/name).is_file())
 if shutil.disk_usage(root).free<needed*2+16*1024*1024:raise ValueError('模型准备可用磁盘不足')
 if from_directory:
  for name,item in manifest['files'].items():
   source=Path(from_directory)/name
   if source.is_symlink() or not source.is_file() or source.stat().st_size!=item['size'] or hashlib.sha256(source.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('离线模型文件校验失败')
 for name,item in manifest['files'].items():
  target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
  if any(p.is_symlink() for p in [target,*list(target.parents)[:len(target.relative_to(root).parts)-1]]):raise ValueError('模型文件路径异常')
  if target.is_file() and not target.is_symlink() and hashlib.sha256(target.read_bytes()).hexdigest()==item['sha256']:continue
  if target.is_symlink():raise ValueError('模型文件路径异常')
  url=f"https://huggingface.co/{manifest['source']}/resolve/{manifest['revision']}/{name}"
  temporary=target.with_suffix(target.suffix+'.part')
  if temporary.is_symlink():raise ValueError('模型临时文件路径异常')
  try:
   if from_directory:
    shutil.copyfile(Path(from_directory)/name,temporary)
    if hashlib.sha256(temporary.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('离线模型文件校验失败')
    temporary.replace(target);continue
   with urllib.request.urlopen(url,timeout=45) as response,temporary.open('wb') as output:
    count=0
    while block:=response.read(256*1024):
     count+=len(block)
     if count>item['size']:raise ValueError('模型文件大小不匹配')
     output.write(block)
   if count!=item['size'] or hashlib.sha256(temporary.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('模型文件校验失败')
   temporary.replace(target)
  finally:temporary.unlink(missing_ok=True)
 (root/'model-manifest.json').write_text(json.dumps(manifest,indent=2))
 return manifest
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--directory',type=Path,required=True);p.add_argument('--from-directory',type=Path);a=p.parse_args();prepare(a.directory,a.from_directory);print('语义模型准备完成，文件哈希已核验；已有完整文件不会重新下载。')
