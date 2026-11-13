"""Cooperative cancellation and lease checks inside deterministic computation."""
from contextlib import contextmanager
from contextvars import ContextVar
_callback=ContextVar('screen_control',default=None)
def check():
 callback=_callback.get()
 if callback:callback()
@contextmanager
def controlled(callback):
 token=_callback.set(callback)
 try:yield
 finally:_callback.reset(token)
