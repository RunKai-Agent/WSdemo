"""Bounded job-local reuse; persisted checkpoints remain independently usable."""
from contextlib import contextmanager
from contextvars import ContextVar
from collections import OrderedDict
_current=ContextVar('text_session',default=None)
LIMITS={'documents':16000000,'payload':16000000,'prepared':2500000,'index':5000000,'exact':32*1024*1024,'template':5000000,'locations':5000000,'segments':5000000,'run_index':5000000}
@contextmanager
def session():
 token=_current.set({})
 try:yield
 finally:_current.reset(token)
def memo(namespace,key,weight,build):
 state=_current.get()
 if state is None:return build()
 entries,total=state.setdefault(namespace,(OrderedDict(),0))
 if key in entries:
  value,w=entries.pop(key);entries[key]=(value,w);return value
 value=build();weight=weight(value) if callable(weight) else weight;limit=LIMITS[namespace]
 if weight<=limit:
  while entries and total+weight>limit:
   _,(_,w)=entries.popitem(last=False);total-=w
  entries[key]=(value,weight);total+=weight
 state[namespace]=(entries,total)
 return value

def active():return _current.get() is not None
