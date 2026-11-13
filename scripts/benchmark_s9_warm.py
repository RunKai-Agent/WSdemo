import os
os.environ['OMP_NUM_THREADS']='1';os.environ['OPENBLAS_NUM_THREADS']='1'
import sys,time,json,resource
from scripts.benchmark_s9 import corpus,build,retrieve
kind,route=sys.argv[1:];docs,expected=corpus(kind);index,k=build(docs,route)
rows=[]
for i in range(2):
 start=time.perf_counter();pairs,loc,groups=retrieve(docs,index,k);elapsed=time.perf_counter()-start
 assert pairs==expected
 rows.append({'pass':i,'query_seconds':elapsed,'pairs':len(pairs)})
print(json.dumps({'kind':kind,'route':route,'mode':'same resident index; no OS cache purge','runs':rows,'peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))
