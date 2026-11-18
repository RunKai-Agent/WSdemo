"""A bounded verification batch reuses its SQLite reader, never source verdicts."""
from contextlib import contextmanager
from contextvars import ContextVar
from backend.db import db
_current=ContextVar('source_verification_connection',default=None)

@contextmanager
def session():
 if _current.get() is not None:
  yield
  return
 with db() as c:
  token=_current.set(c)
  try:yield
  finally:_current.reset(token)

@contextmanager
def connection():
 c=_current.get()
 if c is not None:yield c
 else:
  with db() as c:yield c
