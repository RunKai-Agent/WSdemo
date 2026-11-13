"""Full production job path on isolated parsed inputs; bounded by supervisor."""
import os
os.environ['OMP_NUM_THREADS']='1';os.environ['OPENBLAS_NUM_THREADS']='1'
import argparse,hashlib,json,random,resource,time,threading,gc
from pathlib import Path
from tests.test_s9_result_contract import ContractApi
from backend.s9 import jobs
p=argparse.ArgumentParser();p.add_argument('--count',type=int,default=8);p.add_argument('--kind',choices=['random','repeat'],default='random');p.add_argument('--trace',action='store_true');p.add_argument('--extended',action='store_true');a=p.parse_args()
rng=random.Random(9701)
def chars(n):return ''.join(chr(rng.randrange(0x4e00,0x9fff)) for _ in range(n))
common=chars(16000);texts=[chars(20000) for _ in range(a.count)]
if a.kind=='repeat':texts=[common+t[16000:] for t in texts]
texts[5]=texts[5][:17000]+texts[0][17000:17060]+texts[5][17060:]
f=ContractApi('test_manifest_groups_positions_and_case_boundary');f.setUp()
try:
 if os.environ.get('S9_BENCH_META'):Path(os.environ['S9_BENCH_META']).write_text(json.dumps({'root':str(f.root)}))
 start=time.perf_counter();f.add('template.txt',common if a.kind=='repeat' else chars(200),'tender_template')
 for i,text in enumerate(texts):f.add(f'bid{i}.txt',text,'bid',f'企业{i//5:02d}')
 parse_seconds=time.perf_counter()-start
 if a.trace:
  def trace(label):print(json.dumps({'event':label,'rss_peak':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}),flush=True)
  def wrap(module,name):
   original=getattr(module,name)
   def wrapped(*args,**kwargs):
    trace(name+'-before');value=original(*args,**kwargs);trace(name+'-after');return value
   setattr(module,name,wrapped)
  from backend.tools import service
  from backend.s9 import results,payloads
  from backend.db import reviews
  for module,name in [(service,'assemble_screen'),(payloads,'closure'),(results,'finish'),(reviews,'prepare_snapshot'),(jobs,'publish')]:wrap(module,name)
  old=jobs.execute_text;counter=[0]
  def execute(*args,**kwargs):
   value=old(*args,**kwargs);counter[0]+=1
   if counter[0]%500==0:trace('text-'+str(counter[0]))
   return value
  jobs.execute_text=execute;trace('ready')
 start=time.perf_counter();job=jobs.create(f.cid);creation=time.perf_counter()-start
 pings=[];stop=threading.Event()
 def ping():
  while not stop.wait(.2):
   t=time.perf_counter();response=f.client.get(f'/api/cases/{f.cid}/screen/jobs/{job}');pings.append((time.perf_counter()-t,response.status_code))
 thread=threading.Thread(target=ping);thread.start()
 jobs.work(job);stop.set();thread.join();elapsed=time.perf_counter()-start;state=jobs.get(f.cid,job,True);assert state['status']=='completed',state
 text=[g for g in state['result']['results'] if g['tool']=='compare_documents'];assert all(g['status']=='ok' and g['coverage']['complete'] for g in text)
 disk=sum(x.stat().st_size for x in f.root.rglob('*') if x.is_file())
 implementation_hash=hashlib.sha256(b''.join(p.read_bytes() for p in sorted(Path('backend').rglob('*.py')))).hexdigest()
 result={'implementation_sha256':implementation_hash,'kind':a.kind,'files':a.count,'characters':sum(map(len,texts)),'parse_upload_seconds':parse_seconds,'creation_seconds':creation,'screen_seconds':elapsed,'text_pairs':len(text),'rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'disk_bytes':disk,'result_bytes':len(json.dumps(state['result'],ensure_ascii=False).encode()),'batches':state['completed_batches'],'response_max_seconds':max([t for t,status in pings],default=0),'response_count':len(pings),'response_statuses':sorted({status for _,status in pings})}
 if a.extended:
  baseline_key=state['result']['snapshot_key'];del state,text;gc.collect()
  start=time.perf_counter();warm=jobs.run_sync(f.cid);result['warm_seconds']=time.perf_counter()-start;assert warm['snapshot_key']==baseline_key;del warm;gc.collect()
  f.add('new-bid.txt',chars(20000),'bid','新增企业')
  from unittest.mock import patch
  from backend.tools import service
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:
   start=time.perf_counter();incremental=jobs.run_sync(f.cid);result['incremental_seconds']=time.perf_counter()-start;result['incremental_comparisons']=compare.call_count
  assert result['incremental_comparisons']==a.count
  del incremental;gc.collect()
  extra=jobs.create(f.cid);worker=threading.Thread(target=jobs.work,args=(extra,));worker.start()
  for _ in range(1000):
   if jobs.get(f.cid,extra)['completed_batches']>1:break
   time.sleep(.005)
  start=time.perf_counter();jobs.cancel(f.cid,extra);worker.join(3);result['cancel_seconds']=time.perf_counter()-start;assert not worker.is_alive()
  result['disk_bytes']=sum(x.stat().st_size for x in f.root.rglob('*') if x.is_file());result['rss_bytes']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
 print(json.dumps(result),flush=True)
finally:f.tearDown()
