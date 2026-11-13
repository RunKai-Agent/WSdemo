"""Streaming exhaustive maximal matches; dense consumers use the catalog itself."""
from .text_index import exact_catalog

def maximal_matches(left,right):
    catalog,_,_=exact_catalog(left,right)
    yield from catalog.matches()
