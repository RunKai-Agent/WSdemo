"""Three bounded, serial process-cold S9-2 implementation probes."""
import json,os,subprocess,sys
from pathlib import Path
root=Path('artifacts/s9-2');root.mkdir(parents=True,exist_ok=True)
env={**os.environ,'PYTHONPATH':'.','OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'}
rows=[]
for kind in ('long','repeat'):
 for trial in range(3):
  result=subprocess.run([sys.executable,'scripts/verify_s9_2.py',kind],env=env,capture_output=True,text=True,check=True,timeout=90)
  row=json.loads(result.stdout);row['trial']=trial;rows.append(row)
  print(kind,trial,round(row['cold_seconds'],3),row['rss_bytes'],flush=True)
(root/'implementation-benchmark.json').write_text(json.dumps(rows,indent=2))
