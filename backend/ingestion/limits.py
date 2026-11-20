"""Shared import limits and incremental file hashing."""
import hashlib

PDF_BYTES=100*1024*1024
OTHER_BYTES=15*1024*1024
PDF_PAGES=300
PROJECT_PDF_PAGES=900
CHUNK_BYTES=1024*1024

def file_hash(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(CHUNK_BYTES),b''):
            digest.update(chunk)
    return digest.hexdigest()
