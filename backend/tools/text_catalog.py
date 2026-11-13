"""Exact maximal-match catalog with O(n) suffix/LCP storage, never pair expansion.

A node (length,lo,hi) denotes one repeated content in a suffix-array interval.
Its positions remain in the shared suffix array. A valid maximal pair has
opposite document sides and different preceding AND following characters.
This predicate preserves all maximal intervals without materializing products.
"""
import base64,json,zlib
import numpy as np
from pydivsufsort import divsufsort,kasai
from backend.s9.control import check

VERSION='suffix-lcp-maximal-v1'

class MatchCatalog:
 def __init__(self,left,right):
  self.left=left;self.right=right;self.split=len(left);self.total=len(left)+len(right)+2
  # Distinct sentinels below shifted Unicode prevent cross-document matches.
  values=np.empty(self.total,dtype=np.int32)
  values[:len(left)]=[ord(c)+2 for c in left];values[len(left)]=0
  values[len(left)+1:-1]=[ord(c)+2 for c in right];values[-1]=1
  check();self.sa=divsufsort(values);check();self.lcp=kasai(values,self.sa);check()
  self.nodes=[];stack=[]
  for i,h in enumerate(self.lcp):
   if i%2048==0:check()
   h=int(h);start=i
   while stack and stack[-1][0]>h:
    height,lo=stack.pop()
    if height>=30:self.nodes.append((height,lo,i+1))
    start=lo
   if h and (not stack or stack[-1][0]<h):stack.append((h,start))
 def position(self,value):
  p=int(value)
  if p<self.split:return 0,p
  if self.split<p<self.total-1:return 1,p-self.split-1
  return -1,-1
 def contexts(self,side,p,n):
  text=self.left if side==0 else self.right
  return (text[p-1] if p else ('start',side),text[p+n] if p+n<len(text) else ('end',side))
 def matches(self):
  """Streaming exhaustive expansion, for small or explicitly paginated consumers."""
  for n,lo,hi in self.nodes:
   sides=[{},{}]
   for value in self.sa[lo:hi]:
    side,p=self.position(value)
    if side>=0:sides[side].setdefault(self.contexts(side,p,n),[]).append(p)
   for (ap,an),left_positions in sides[0].items():
    for (bp,bn),right_positions in sides[1].items():
     if ap==bp or an==bn:continue
     for a in left_positions:
      for b in right_positions:yield (a,a+n,b,b+n)
 def _longest(self):
  best=None
  for i,h in enumerate(self.lcp[:-1]):
   if best and int(h)<=best[1]-best[0]:continue
   sa,a=self.position(self.sa[i]);sb,b=self.position(self.sa[i+1])
   if sa>=0 and sb>=0 and sa!=sb and h>=30:
    if sa==1:a,b=b,a
    best=(a,a+int(h),b,b+int(h))
  return best
 def _coverage(self,side):
  """Union of all >=30 matching character intervals, via nearest opposite suffix.

  For each suffix, its maximum LCP with any opposite suffix is attained by the
  nearest opposite suffix on either side in suffix order; two linear scans.
  """
  text=self.left if side==0 else self.right;best=np.zeros(len(text),dtype=np.int32)
  for reverse in (False,True):
   seen=False;minimum=self.total
   for i in (range(len(self.sa)-1,-1,-1) if reverse else range(len(self.sa))):
    if i%2048==0:check()
    if seen:
     edge=i if reverse else i-1
     if 0<=edge<len(self.lcp):minimum=min(minimum,int(self.lcp[edge]))
    s,p=self.position(self.sa[i])
    if s==1-side:seen=True;minimum=self.total
    elif s==side and seen:best[p]=max(int(best[p]),minimum)
  intervals=[]
  for p,n in enumerate(best):
   n=int(n)
   if n<30:continue
   end=p+n
   if intervals and p<=intervals[-1][1]:intervals[-1][1]=max(end,intervals[-1][1])
   else:intervals.append([p,end])
  return intervals
 def longest(self):
  if not hasattr(self,'_longest_cache'):self._longest_cache=self._longest()
  return self._longest_cache
 def coverage(self,side):
  if not hasattr(self,'_coverage_cache'):self._coverage_cache={}
  if side not in self._coverage_cache:self._coverage_cache[side]=self._coverage(side)
  return self._coverage_cache[side]
 def encode(self):
  payload={'version':VERSION,'left':self.left,'right':self.right,'sa':[int(v) for v in self.sa],'lcp':[int(v) for v in self.lcp],'nodes':self.nodes}
  return zlib.compress(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode())
 @classmethod
 def decode(cls,blob):
  d=json.loads(zlib.decompress(blob));assert d['version']==VERSION
  obj=cls.__new__(cls);obj.left=d['left'];obj.right=d['right'];obj.split=len(obj.left);obj.total=len(obj.left)+len(obj.right)+2
  obj.sa=np.array(d['sa'],dtype=np.int32);obj.lcp=np.array(d['lcp'],dtype=np.int32);obj.nodes=d['nodes'];return obj
 def compact(self):
  if hasattr(self,'_compact'):return self._compact
  self._compact={'encoding':'zlib-json-base64','version':VERSION,'data':base64.b64encode(self.encode()).decode(),'complete':True,'predicate':'opposite sides; preceding and following characters differ; document boundaries use distinct sentinels'}
  return self._compact

 def content_nodes(self):
  """Valid maximal content nodes in linear tree work, without position products.

  Distinct children differ in the following character. Two preceding-character
  samples per side suffice to decide whether a cross-child unequal pair exists.
  """
  if hasattr(self,'_content_nodes'):return self._content_nodes
  nodes=sorted((tuple(n) for n in self.nodes),key=lambda n:(n[1],-n[2]));children=[[] for _ in nodes];stack=[]
  for i,(_,lo,hi) in enumerate(nodes):
   while stack and lo>=nodes[stack[-1]][2]:stack.pop()
   if stack:children[stack[-1]].append(i)
   stack.append(i)
  summaries={};valid={}
  def leaf(rank):
   side,p=self.position(self.sa[rank]);prev=[set(),set()];first=[None,None]
   if side>=0:prev[side].add(self.contexts(side,p,0)[0]);first[side]=p
   return prev,first
  for i in range(len(nodes)-1,-1,-1):
   n,lo,hi=nodes[i];cursor=lo;parts=[]
   for child in children[i]:
    _,begin,end=nodes[child]
    while cursor<begin:parts.append(leaf(cursor));cursor+=1
    parts.append(summaries[child]);cursor=end
   while cursor<hi:parts.append(leaf(cursor));cursor+=1
   prev=[set(),set()];first=[None,None];exists=False
   for p,f in parts:
    if any(a!=b for a in p[0] for b in prev[1]) or any(a!=b for a in p[1] for b in prev[0]):exists=True
    for side in (0,1):
     if first[side] is None:first[side]=f[side]
     prev[side]=set(list(prev[side]|p[side])[:2])
   summaries[i]=(prev,first)
   if exists and first[0] is not None:valid[(n,lo,hi)]=first[0]
  self._content_nodes=[(*node,valid[tuple(node)]) for node in self.nodes if tuple(node) in valid]
  return self._content_nodes


def read_catalog(data):
 if data.get('encoding')=='sparse-v1':
  from .text_sparse import SparseCatalog
  return SparseCatalog.decode(base64.b64decode(data['data'])) if 'data' in data else SparseCatalog(data['left'],data['right'],data['matches'])
 return MatchCatalog.decode(base64.b64decode(data['data']))
