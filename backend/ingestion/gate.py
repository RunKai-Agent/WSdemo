"""One parsing slot shared safely by ASGI and the demo preparation event loops."""
import asyncio,threading
class ParseGate:
 def __init__(self):self.lock=threading.Lock()
 async def __aenter__(self):
  while not self.lock.acquire(blocking=False):await asyncio.sleep(.05)
  return self
 async def __aexit__(self,*args):self.lock.release()
