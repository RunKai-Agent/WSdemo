"""Retain current and two other code releases; never follow shared-data symlinks."""
import argparse,re,shutil
from pathlib import Path

def prune(root,current,keep=3):
 root=Path(root).resolve();current=Path(current).resolve();keep=max(1,keep)
 candidates=sorted((p for p in root.iterdir() if re.fullmatch(r'\d{8}T\d{6}Z',p.name) and p.is_dir() and not p.is_symlink() and (p/'release-manifest.json').is_file()),reverse=True)
 saved={current} if current in candidates else set()
 for p in candidates:
  if len(saved)>=keep:break
  saved.add(p)
 removed=[]
 for p in candidates:
  if p not in saved:shutil.rmtree(p);removed.append(p.name)
 return removed
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('root');p.add_argument('current');a=p.parse_args()
 print('清理旧程序版本：'+','.join(prune(a.root,a.current)))
