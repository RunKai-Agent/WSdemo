"""Phase-local template preparation and bounded append transactions.

Source documents remain immutable and hash-bound. The worker fences each phase
against the material manifest; original template files are rechecked before use.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from backend.db import db,database
_current=ContextVar('material_publication_batch',default=None)

def current(cid,revision=None):
 value=_current.get()
 return value if value and value['cid']==cid and (revision is None or value['revision']==revision) else None

def templates(cid):
 value=current(cid)
 if not value:return None
 from .store import file_valid
 for fid,sha in value['files'].items():
  if not file_valid(database.DATA_DIR/fid,sha):raise ValueError('invalid_evidence_reference')
 return value

@contextmanager
def session(cid,revision,prepare_templates=True,allow_missing=False):
 from . import index,adjudication
 from .verification import session as verification_session
 with verification_session():
  items=index.items(cid,revision,'text') if prepare_templates else []
  refs=[x['id'] for x in items if x['role']=='tender_template']
  try:docs=adjudication.documents(cid,[x['id'] for x in items])
  except (LookupError,ValueError,OSError):
   if not allow_missing:raise
   docs=[]
   for item in items:
    try:docs.extend(adjudication.documents(cid,[item['id']]))
    except (LookupError,ValueError,OSError):pass
  with db() as c:
   file_ids={x['file_id'] for x in items}
   files={r['id']:r['sha'] for r in c.execute("SELECT id,sha FROM files WHERE case_id=?",(cid,)) if r['id'] in file_ids}
   scope=c.execute('SELECT mode,lot_id FROM project_lot_scope WHERE case_id=?',(cid,)).fetchone()
   value={'cid':cid,'revision':revision,'refs':refs,'docs':{d['ref']:d for d in docs},'files':files,'scope':dict(scope) if scope else None,'connection':c,'writes':0}
   token=_current.set(value)
   try:yield
   finally:_current.reset(token)
