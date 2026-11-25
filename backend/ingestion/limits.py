"""Shared import limits, fast streaming file hashing, and stat-keyed verification."""
from collections import OrderedDict
import hashlib
import threading

PDF_BYTES=300*1024*1024
OTHER_BYTES=15*1024*1024
PDF_PAGES=None
PROJECT_PDF_PAGES=None
MAX_EMBEDDED_IMAGE_OCR=None
CHUNK_BYTES=1024*1024

_HASH_CACHE=OrderedDict()
_HASH_LOCK=threading.Lock()

def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

def cached_file_hash(path):
    """Streaming SHA-256 cached by immutable stat identity; rejects symlinks."""
    if path.is_symlink() or not path.is_file():
        raise OSError('invalid_file')
    st=path.stat()
    key=(str(path.resolve()),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    with _HASH_LOCK:
        cached=_HASH_CACHE.get(key)
        if cached is not None:
            _HASH_CACHE.move_to_end(key)
            return cached
    digest=file_hash(path)
    with _HASH_LOCK:
        _HASH_CACHE[key]=digest
        _HASH_CACHE.move_to_end(key)
        while len(_HASH_CACHE)>512:
            _HASH_CACHE.popitem(last=False)
    return digest

def file_valid(path,sha):
    try:
        return cached_file_hash(path)==sha
    except OSError:
        return False
