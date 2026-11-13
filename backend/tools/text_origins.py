"""Lossless piecewise identity provenance for one-to-one normalized runs."""
from bisect import bisect_right
class CompactOrigins:
 def __init__(self,origins):
  segments=[]
  for i,o in enumerate(origins):
   if segments and (segments[-1][2],segments[-1][5],segments[-1][4])==(o.source,o.file_id,o.location) and segments[-1][3]+i-segments[-1][0]==o.offset:
    old=segments[-1];segments[-1]=(old[0],i+1,*old[2:])
   else:segments.append((i,i+1,o.source,o.offset,o.location,o.file_id))
  self.segments=tuple(segments);self.starts=tuple(s[0] for s in segments);self.start=0;self.stop=len(origins)
 def __len__(self):return self.stop-self.start
 def __getitem__(self,key):
  from .text_sources import Origin
  if isinstance(key,slice):
   lo,hi,step=key.indices(len(self))
   if step!=1:return tuple(self[i] for i in range(lo,hi,step))
   obj=type(self).__new__(type(self));obj.segments=self.segments;obj.starts=self.starts;obj.start=self.start+lo;obj.stop=self.start+max(lo,hi);return obj
  i=int(key)
  if i<0:i+=len(self)
  if not 0<=i<len(self):raise IndexError(i)
  pos=self.start+i;a,b,source,offset,location,file_id=self.segments[bisect_right(self.starts,pos)-1];raw=offset+pos-a
  return Origin(source,raw,raw+1,location,file_id)
 def __iter__(self):
  for i in range(len(self)):yield self[i]
 def __eq__(self,other):return tuple(self)==tuple(other)
 def locate(self,start,end):
  if not 0<=start<end<=len(self):raise ValueError('invalid normalized span')
  lo,hi=self.start+start,self.start+end;result=[];index=max(0,bisect_right(self.starts,lo)-1)
  for a,b,source,offset,location,file_id in self.segments[index:]:
   if a>=hi:break
   left,right=max(a,lo),min(b,hi)
   if left>=right:continue
   begin,finish=offset+left-a,offset+right-a
   if result and result[-1]['source']==source and result[-1]['file_id']==file_id and begin<=result[-1]['end']:result[-1]['end']=max(result[-1]['end'],finish)
   else:result.append({'source':source,'block_id':source,'file_id':file_id,'start':begin,'end':finish,'location':dict(location)})
  return result
