"""Serial benchmark watchdog: hard time/RSS/disk bounds and owned cleanup."""
import argparse,json,os,shutil,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('kind',choices=['random','repeat']);p.add_argument('--count',type=int,default=100);p.add_argument('--trial',type=int,default=0);p.add_argument('--trace',action='store_true');p.add_argument('--extended',action='store_true');a=p.parse_args()
root=Path.cwd();work=root/'work/s9-7';tmp=work/'tmp';tmp.mkdir(exist_ok=True);stem=f'{a.kind}-{a.count}-{a.trial}';meta=work/(stem+'.meta.json');log=work/(stem+'.log');meta.unlink(missing_ok=True)
env={**os.environ,'PYTHONPATH':'.:tests','OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','TMPDIR':str(tmp),'S9_BENCH_META':str(meta)}
args=[str(root/'.venv/bin/python'),'scripts/benchmark_s9_7.py','--count',str(a.count),'--kind',a.kind]+(['--extended'] if a.extended else [])+(['--trace'] if a.trace else [])
start=time.monotonic();failure=None;owned=None;peak=0
def owned_size(directory):
 total=0
 for f in directory.rglob('*'):
  try:
   if f.is_file():total+=f.stat().st_size
  except FileNotFoundError:pass # SQLite can checkpoint/unlink a WAL between calls.
 return total
with log.open('w') as output:
 child=subprocess.Popen(args,env=env,stdout=output,stderr=output)
 try:
  while child.poll() is None:
   if meta.exists():owned=Path(json.loads(meta.read_text())['root'])
   rss=subprocess.run(['ps','-p',str(child.pid),'-o','rss='],capture_output=True,text=True).stdout.strip();peak=max(peak,int(rss or 0)*1024)
   size=owned_size(owned) if owned and owned.exists() else 0
   if shutil.disk_usage(root).free<2*1024**3:failure='less than 2GiB free space'
   if peak>1024**3:failure='RSS exceeded 1GiB'
   if size>500000000:failure='owned files exceeded 500MB'
   if time.monotonic()-start>(240 if a.extended else 145):failure='bounded run time exceeded'
   if failure:child.terminate();break
   time.sleep(.5)
  child.wait(timeout=5)
 finally:
  if child.poll() is None:child.kill();child.wait()
  if owned and owned.exists() and owned.is_relative_to(tmp):shutil.rmtree(owned)
if child.returncode or failure:raise RuntimeError(f'{stem}: {failure or child.returncode}; see {log}')
result=json.loads(log.read_text().strip().splitlines()[-1]);result.update(trial=a.trial,supervised_peak_rss=peak)
(root/'artifacts/s9-7'/f'{stem}.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
