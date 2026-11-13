"""Versioned Unicode normalization and conservative, auditable reading order.

Original blocks/locations are never changed. Legacy evidence IDs remain valid.
"""
from dataclasses import dataclass
import math
import unicodedata
from backend.s9.control import check

VERSION = 'nfkc-lower-space-v2-source-boundaries'


def normalized_characters(text):
    """Yield normalized codepoints with half-open original Unicode offsets.

    Canonical combining sequences (including compatibility marks and Hangul)
    compose before lowercasing. A composed glyph maps to its full raw sequence.
    """
    cluster=[]
    def emit():
        if not cluster:return []
        value=unicodedata.normalize('NFC',''.join(x[0] for x in cluster)).lower()
        start=min(x[1] for x in cluster);end=max(x[2] for x in cluster)
        return [(c,start,end) for c in value if not c.isspace()]
    for offset,char in enumerate(str(text)):
        if offset%2048==0:check()
        for unit in unicodedata.normalize('NFKD',char):
            if unit.isspace():
                yield from emit();cluster=[];continue
            # Hangul Jamo compose across canonical starters; other starters end a cluster.
            joins=cluster and not unicodedata.combining(unit) and len(unicodedata.normalize('NFC',''.join(x[0] for x in cluster)+unit))==1
            if cluster and not unicodedata.combining(unit) and not joins:
                yield from emit();cluster=[]
            cluster.append((unit,offset,offset+1))
    yield from emit()


def normalize(text):
    items=list(normalized_characters(text))
    return ''.join(x[0] for x in items),[x[1] for x in items]


@dataclass(frozen=True, slots=True)
class Origin:
    source: str
    offset: int
    end: int
    location: dict
    file_id: str | None = None
    contributors: tuple = ()


@dataclass(frozen=True, slots=True)
class SourceText:
    text: str
    origins: tuple

    def _locate(self,start,end):
        from .text_origins import CompactOrigins
        if isinstance(self.origins,CompactOrigins):return self.origins.locate(start,end)
        if not 0 <= start < end <= len(self.origins):raise ValueError('invalid normalized span')
        spans=[]
        for mapped in self.origins[start:end]:
            for origin in (mapped,)+mapped.contributors:
                if spans and spans[-1]['source']==origin.source and spans[-1].get('file_id')==origin.file_id and origin.offset<=spans[-1]['end']:
                    spans[-1]['end']=max(spans[-1]['end'],origin.end)
                else:
                    spans.append({'source':origin.source,'block_id':origin.source,'file_id':origin.file_id,'start':origin.offset,'end':origin.end,'location':dict(origin.location)})
        return spans

    def locate(self,start,end):
        from .text_session import memo
        _,spans=memo('locations',(id(self),start,end),max(0,end-start),lambda:(self,self._locate(start,end)))
        return [{**span,'location':dict(span['location'])} for span in spans]


def _location(block):
    return {**(block.get('location') or {}),**block.get('layout',{})}


def _box(block):
    box=(block.get('location') or {}).get('bbox')
    if not isinstance(box,(list,tuple)) or len(box)!=4:return None
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and 0<=x<=1 for x in box):return None
    return box if box[0]<box[2] and box[1]<box[3] else None


def _layout_order(a,b,page_blocks):
    """Only unambiguous, aligned, neighbouring lines in a single text column.

    Parallel rectangles, rotations, unlocated images and large gaps fence order.
    OCR text accuracy remains unverified even when its line order is known.
    """
    x,y=_box(a),_box(b)
    if not x or not y:return False
    if any(f in (z.get('location') or {}).get('quality_flags',[]) for z in (a,b) for f in ('rotated_page_coordinates_unverified','docx_image_unlocated','no_coordinates')):return False
    h=max(x[3]-x[1],y[3]-y[1])
    if not (-.002<=y[1]-x[3]<=h*1.5 and abs(x[0]-y[0])<=.025):return False
    # Multiple columns/table cells on either line make page-wide order unknown.
    for other in page_blocks:
        if other is a or other is b:continue
        z=_box(other)
        if not z:return False
        if any(min(z[3],v[3])-max(z[1],v[1])>.3*min(z[3]-z[1],v[3]-v[1]) for v in (x,y)):return False
        if x[1]<z[1]<y[1]:return False
    return True


def _prepare_text(blocks):
    """Return runs plus explicit boundaries, marks and traceable exclusions."""
    runs=[];boundaries=[];marks=[];exclusions=[];chars=[];origins=[];previous=None
    pages={}
    for b in blocks:
        l=_location(b);pages.setdefault((b.get('file_id'),l.get('page')),[]).append(b)
    def flush():
        if chars:
            raw=''.join(chars)
            # A fixed-point NFKC run with one-to-one lowercase and no whitespace
            # needs no per-codepoint recomposition. Sigma is context-sensitive;
            # keep it on the original cluster path.
            import re
            lowered=raw.lower()
            if 'Σ' not in raw and len(lowered)==len(raw) and not re.search(r'\s',raw) and unicodedata.is_normalized('NFKC',raw) and not any(unicodedata.combining(ch) for ch in raw):
                from .text_origins import CompactOrigins
                runs.append(SourceText(lowered,CompactOrigins(origins)));chars.clear();origins.clear();return
            text=[];mapped=[]
            for unit,start,end in normalized_characters(raw):
                first=origins[start];text.append(unit)
                mapped.append(Origin(first.source,first.offset,first.end,first.location,first.file_id,tuple(origins[start+1:end])))
            if text:runs.append(SourceText(''.join(text),tuple(mapped)))
            chars.clear();origins.clear()
    for block in blocks:
        check()
        loc=_location(block);role=loc.get('role') or block.get('role');box=_box(block)
        excluded=role in ('header','footer') and loc.get('exclude_from_comparison') is True
        if role in ('header','footer') or (box and (box[3]<=.07 or box[1]>=.93)):
            marks.append({'source':block['source'],'role':role or 'margin_text','excluded':excluded,'basis':'explicit_role' if role else 'page_position','location':dict(loc)})
        reason=None
        if previous is not None:
            old=_location(previous);method=loc.get('method');line=loc.get('line')
            if previous.get('file_id')!=block.get('file_id'):reason='file_boundary'
            elif loc.get('page')!=old.get('page') or loc.get('flow_section')!=old.get('flow_section'):reason='page_boundary'
            elif any(z.get('sheet') or z.get('method')=='docx_table' for z in (old,loc)):reason='table_cell_boundary'
            elif role in ('header','footer') or (old.get('role') or previous.get('role')) in ('header','footer'):reason='header_footer_boundary'
            elif method=='docx_text' and (loc.get('flow_section') is None or old.get('flow_section') is None):reason='unverified_docx_page_boundaries'
            elif method in ('text','docx_text') and method==old.get('method') and isinstance(line,int) and not isinstance(line,bool) and isinstance(old.get('line'),int) and line==old['line']+1:pass
            elif method in ('pdf_text','ocr') and method==old.get('method') and loc.get('page') is not None and _layout_order(previous,block,pages[(block.get('file_id'),loc.get('page'))]):pass
            else:reason='unverified_reading_order'
        if reason:
            flush();boundaries.append({'left':previous['source'],'right':block['source'],'reason':reason,'left_location':dict(previous.get('location') or {}),'right_location':dict(loc)})
        if excluded:
            flush();exclusions.append({'source':block['source'],'start':0,'end':len(block.get('text','')),'location':dict(loc),'reason':'explicit_'+role,'text':block.get('text','')});previous=block;continue
        original_location=dict(block.get('location') or {})
        for offset,char in enumerate(str(block.get('text',''))):
            if offset%2048==0:check()
            chars.append(char);origins.append(Origin(str(block['source']),offset,offset+1,original_location,block.get('file_id')))
        previous=block
    flush()
    return {'runs':runs,'boundaries':boundaries,'marks':marks,'exclusions':exclusions,'normalization_version':VERSION}


def normalized_runs(blocks):
    return prepare_text(blocks)['runs']


def prepare_text(blocks):
    from .text_session import memo
    import hashlib,json
    identity=hashlib.sha256(json.dumps(blocks,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).digest()
    return memo('prepared',identity,sum(len(b.get('text','')) for b in blocks),lambda:_prepare_text(blocks))
