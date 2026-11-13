"""Isolated UI acceptance host with bounded fault/cancellation controls."""
import os,runpy,time
from pathlib import Path
import backend.tools.service as service
from backend.s9.control import check
original=service.compare_documents
root=Path(os.environ['S9_TEST_ROOT'])
def controlled_compare(*args,**kwargs):
 end=time.monotonic()+30
 while (root/'hold-text').exists():
  check()
  if time.monotonic()>end:raise TimeoutError('isolated UI test hold expired')
  time.sleep(.05)
 if (root/'fail-text').exists():raise RuntimeError('isolated UI test injected computation failure')
 return original(*args,**kwargs)
service.compare_documents=controlled_compare
runpy.run_module('scripts.s9_test_server',run_name='__main__')
