"""Disposable persistent content/role indexes, separate from job checkpoints.

Keys include content, normalization, fingerprint and exact-engine versions.
Reference aliases bind file/source/parse-layout identity without changing IDs.
"""
import hashlib,json,sqlite3,time,zlib
from pathlib import Path
from backend.s9.control import check
from .text_fingerprints import fingerprints,VERSION as FP_VERSION,MIN_MATCH
from .text_sources import VERSION as NORMALIZATION_VERSION
from .text_catalog import MatchCatalog,VERSION as EXACT_VERSION

WINDOW_CHARS=4096
CACHE_BYTES=128*1024*1024

def windows(text,size=WINDOW_CHARS):
 if size<MIN_MATCH:raise ValueError('window must hold the detection threshold')
 for start in range(0,len(text),size-MIN_MATCH+1):
  check()
  yield start,text[start:start+size]
  if start+size>=len(text):break

def _db():
 # Resolve on each call so isolated application DB fixtures also isolate indexes.
 from backend.db import database
 path=Path(database.DATA_DIR)/'s9-text-index.sqlite';path.parent.mkdir(parents=True,exist_ok=True)
 c=sqlite3.connect(path,timeout=10)
 c.execute('PRAGMA journal_mode=WAL')
 c.execute('PRAGMA synchronous=NORMAL')
 page_size=c.execute('PRAGMA page_size').fetchone()[0]
 c.execute('PRAGMA max_page_count='+str(256*1024*1024//page_size))
 c.execute('CREATE TABLE IF NOT EXISTS content_index(key TEXT PRIMARY KEY,kind TEXT NOT NULL,payload BLOB NOT NULL,used REAL NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS file_index(key TEXT PRIMARY KEY,content_key TEXT NOT NULL,reference_json TEXT NOT NULL,used REAL NOT NULL)')
 return c

def key(kind,*values):
 return hashlib.sha256(json.dumps([NORMALIZATION_VERSION,FP_VERSION,EXACT_VERSION,kind,*values],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def cached(identity,kind,build,reference=None):
 check()
 c=_db()
 try:
  row=c.execute('SELECT payload FROM content_index WHERE key=?',(identity,)).fetchone()
  hit=row is not None;blob=row[0] if hit else build()
  if len(blob)>CACHE_BYTES:raise ValueError('single text index exceeds cache resource budget')
  with c:
   if not hit:c.execute('INSERT OR IGNORE INTO content_index VALUES(?,?,?,?)',(identity,kind,blob,time.time()))
   c.execute('UPDATE content_index SET used=? WHERE key=?',(time.time(),identity))
   if reference is not None:
    raw=json.dumps(reference,ensure_ascii=False,sort_keys=True)
    c.execute('INSERT OR REPLACE INTO file_index VALUES(?,?,?,?)',(key('reference',identity,raw),identity,raw,time.time()))
   total=c.execute('SELECT COALESCE(SUM(length(payload)),0) FROM content_index').fetchone()[0]
   if total>CACHE_BYTES:
    for old,size in c.execute('SELECT key,length(payload) FROM content_index WHERE key<>? ORDER BY used',(identity,)).fetchall():
     if total<=CACHE_BYTES:break
     c.execute('DELETE FROM content_index WHERE key=?',(old,));total-=size
    c.execute('DELETE FROM file_index WHERE content_key NOT IN (SELECT key FROM content_index)')
   if reference is not None and c.execute('SELECT COUNT(*) FROM file_index').fetchone()[0]>2000:
    c.execute('DELETE FROM file_index WHERE key IN (SELECT key FROM file_index ORDER BY used DESC LIMIT -1 OFFSET 2000)')
  return blob,hit
 finally:c.close()

def _fingerprint_index(text,role='bid',reference=None):
 identity=key('fingerprints',role,text)
 def build():
  values={}
  for start,chunk in windows(text):
   for h,p in fingerprints(chunk):values.setdefault(h,set()).add(start+p)
  return zlib.compress(json.dumps({str(h):sorted(v) for h,v in values.items()},separators=(',',':')).encode())
 blob,hit=cached(identity,'fingerprints',build,reference)
 return {int(h):v for h,v in json.loads(zlib.decompress(blob)).items()},identity,hit

def fingerprint_index(text,role='bid',reference=None):
 from .text_session import memo
 identity=key('session-index',role,text,reference)
 return memo('index',identity,len(text),lambda:_fingerprint_index(text,role,reference))

def _exact_catalog(left,right):
 identity=key('exact',left,right)
 blob,hit=cached(identity,'exact',lambda:MatchCatalog(left,right).encode())
 return MatchCatalog.decode(blob),identity,hit


def exact_catalog(left,right):
 from .text_session import memo
 identity=key('session-exact',left,right)
 return memo('exact',identity,(len(left)+len(right))*12,lambda:_exact_catalog(left,right))
