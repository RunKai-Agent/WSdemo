"""Exact bounded sparse-seed extension; dense occurrence families use suffix/LCP."""
import base64,json,zlib
from .text_fingerprints import K
from backend.s9.control import check
class SparseCatalog:
 def __init__(self,left,right,matches):self.left=left;self.right=right;self.values=sorted(set(tuple(v) for v in matches))
 def longest(self):return max(self.values,key=lambda v:(v[1]-v[0],-v[0],-v[2]),default=None)
 def matches(self):return iter(self.values)
 def coverage(self,side):
  result=[]
  for m in sorted(self.values,key=lambda m:m[side*2]):
   a,b=m[side*2:side*2+2]
   if result and a<=result[-1][1]:result[-1][1]=max(b,result[-1][1])
   else:result.append([a,b])
  return result
 def content_nodes(self):
  values={}
  for a,b,c,d in self.values:values.setdefault(self.left[a:b],(b-a,0,0,a))
  return sorted(values.values(),key=lambda n:(-n[0],n[3]))
 def encode(self):return zlib.compress(json.dumps({'format':'sparse-v1','left':self.left,'right':self.right,'matches':self.values},ensure_ascii=False,separators=(',',':')).encode())
 @classmethod
 def decode(cls,blob):
  d=json.loads(zlib.decompress(blob));return cls(d['left'],d['right'],d['matches'])
 def compact(self):
  if not hasattr(self,'_compact'):self._compact={'encoding':'sparse-v1','version':'sparse-v1','left':self.left,'right':self.right,'matches':self.values,'complete':True}
  return self._compact

def build_sparse(left,right,a,b,max_seeds=4096):
 shared=a.keys()&b.keys()
 if sum(len(a[h])*len(b[h]) for h in shared)>max_seeds:return None
 found=[];diagonals={}
 for h in sorted(shared):
  check()
  for x in a[h]:
   for y in b[h]:
    if left[x:x+K]!=right[y:y+K]:continue
    delta=y-x
    if any(lo<=x and x+K<=hi for lo,hi in diagonals.get(delta,())):continue
    lo=x;ro=y;end=x+K;rend=y+K
    lower,upper=0,min(x,y)
    while lower<upper:
     check();n=(lower+upper+1)//2
     if left[x-n:x]==right[y-n:y]:lower=n
     else:upper=n-1
    lo=x-lower;ro=y-lower
    lower,upper=0,min(len(left)-end,len(right)-rend)
    while lower<upper:
     check();n=(lower+upper+1)//2
     if left[end:end+n]==right[rend:rend+n]:lower=n
     else:upper=n-1
    end+=lower;rend+=lower
    if end-lo>=30:
     found.append((lo,end,ro,rend));diagonals.setdefault(delta,[]).append((lo,end))
 return SparseCatalog(left,right,found)
