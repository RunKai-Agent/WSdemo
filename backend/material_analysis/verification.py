"""Deduplicate source verification only within one fenced phase or read request."""
from contextlib import contextmanager
from contextvars import ContextVar
from backend.db import database
_current=ContextVar('material_source_checks',default=None)

def known(cid,ident):
 value=_current.get()
 return bool(value and (cid,ident) in value['refs'])

def remember(cid,ident,source):
 value=_current.get()
 if not value:return
 value['files'][database.DATA_DIR/source['file_id']]=source['file_sha']
 if source['kind']=='region':
  sha=source['payload']['image_hash'];value['files'][database.DATA_DIR/'material-regions'/sha]=sha
 if len(value['refs'])<50000:
  value['refs'].add((cid,ident));value['sources'][(cid,ident)]=source

def cached(cid,ident):
 value=_current.get()
 return value['sources'].get((cid,ident)) if value else None

@contextmanager
def session():
 if _current.get() is not None:
  yield
  return
 value={'refs':set(),'files':{},'sources':{}};token=_current.set(value)
 try:
  yield
  from .store import file_valid
  if not all(file_valid(path,sha) for path,sha in value['files'].items()):raise ValueError('invalid_evidence_reference')
 finally:_current.reset(token)
