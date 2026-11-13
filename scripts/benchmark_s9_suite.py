import subprocess,sys,json,statistics,platform,os,time
from pathlib import Path
results=[]
for kind in ['small','random','repeat']:
 for route in ['winnowing','full30','suffix']:
  # Three process-cold runs plus an explicit same-process warm run below.
  for trial in range(3):
   p=subprocess.run([sys.executable,'scripts/benchmark_s9.py','--kind',kind,'--route',route],capture_output=True,text=True,timeout=150,env={**os.environ,'PYTHONPATH':'.','OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'})
   if p.returncode:raise RuntimeError(p.stderr[-1000:])
   row=json.loads(p.stdout);row['trial']=trial;results.append(row)
   Path('artifacts/s9-0/benchmarks.json').write_text(json.dumps(results,indent=2))
   print(kind,route,trial,round(row['seconds'],3),row['peak_rss_bytes'],row['correct'],flush=True)
   assert row['correct']
print('finished',flush=True)

rows=[]
for kind in ['random','repeat']:
 for route in ['winnowing','full30','suffix']:
  p=subprocess.run([sys.executable,'scripts/benchmark_s9_warm.py',kind,route],capture_output=True,text=True,check=True,timeout=120)
  rows.append(json.loads(p.stdout))
Path('artifacts/s9-0/warm.json').write_text(json.dumps(rows,indent=2))
actual=[]
for route in ['winnowing','full30','suffix']:
 for trial in range(3):
  p=subprocess.run([sys.executable,'scripts/benchmark_s9.py','--kind','actual','--route',route],capture_output=True,text=True,check=True,timeout=120)
  row=json.loads(p.stdout);assert row['correct'];row['trial']=trial;actual.append(row)
Path('artifacts/s9-0/actual-algorithms.json').write_text(json.dumps(actual,indent=2))
