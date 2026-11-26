"""Deterministic source segments and bounded context for BGE retrieval."""
from bisect import bisect_right
import re
import unicodedata

MAX_CHARS = 180
MODEL_BODY_LIMIT = 254
FORMULA = re.compile(r'\d+(?:\.\d+)?(?:\s*[×*＊+＋\-－/÷]\s*\d+(?:\.\d+)?)+(?:\s*[=＝]\s*\d+(?:\.\d+)?)|[0-9A-HJ-NPQRTUWXY]{18}|\b1[3-9]\d{9}\b')
SENTENCE_END = re.compile(r'[。！？；\n]+|(?<!\d)[.!?](?!\d)')
_HEADING_RE = re.compile(r'^\s*(第[一二三四五六七八九十0-9]+[章节条]|[一二三四五六七八九十]+、|（[一二三四五六七八九十0-9]+）|\([一二三四五六七八九十0-9]+\)|\d+(?:\.\d+)*[.、 ]+)')
_PAGE_NUM_RE = re.compile(r'^\s*(?:第\s*\d{1,4}\s*页(?:\s*共\s*\d{1,4}\s*页)?|[-—–]?\s*\d{1,4}\s*[-—–]?)\s*$')
_TOC_LINE_RE = re.compile(r'(?:\.{4,}|…{2,}|·{4,})\s*\d{1,4}\s*$')
_BLANK_PLACEHOLDER_RE = re.compile(r'^[\s_\-—/\\|·.,，。:：;；()（）\[\]【】年月日]+$')


def is_noise_text(text, location=None):
    """Filter headers/footers, bare page numbers, TOC dot leaders, and blank placeholders."""
    loc = location or {}
    if loc.get('role') in ('header', 'footer') or loc.get('part') in ('header', 'footer'):
        return True
    cleaned = str(text or '').strip()
    if not cleaned:
        return True
    if _PAGE_NUM_RE.match(cleaned) or _TOC_LINE_RE.search(cleaned) or _BLANK_PLACEHOLDER_RE.match(cleaned):
        return True
    return False


def _union_bbox(a, b):
    if not a or not b or len(a) != 4 or len(b) != 4:
        return a or b
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def token_upper_bound(text):
    # The shipped tokenizer yields at most one wordpiece per retained Unicode
    # codepoint after lowercasing and NFD normalization.
    return sum(unicodedata.category(ch)!='Mn' for ch in
               unicodedata.normalize('NFD', text.lower()) if not ch.isspace())


def segments(text, limit=MAX_CHARS, *, table_row=False, keep_formulas=True):
    """Prefer original paragraphs and sentences, retaining exact offsets."""
    if not 1 <= limit <= 256:
        raise ValueError('invalid segment limit')
    boundaries = [m.end() for m in SENTENCE_END.finditer(text)] + [len(text)]
    formulas = [(m.start(),m.end()) for m in FORMULA.finditer(text)] if keep_formulas else []
    start = 0
    while start < len(text):
        stop = min(start + limit, len(text))
        while stop > start+1 and token_upper_bound(text[start:stop])>MODEL_BODY_LIMIT:
            stop -= 1
        if stop < len(text):
            n=bisect_right(boundaries,stop)
            if n and boundaries[n-1]>start and not table_row:
                stop=boundaries[n-1]
            else:
                cut=max(text.rfind(c,start+limit//2,stop) for c in '，、,：: \t')
                if cut>=start+limit//2:
                    stop=cut+1
        for left,right in formulas:
            if left < stop < right:
                if left > start:
                    stop=left
                elif right-start <= 256 and token_upper_bound(text[start:right])<=MODEL_BODY_LIMIT:
                    stop=right
                break
        if text[start:stop].strip():
            yield start,text[start:stop]
        start=stop


def retrieval_text(part,context):
    """Keep the exact hit first; use the spare tokens for contextual text."""
    value=part
    for neighbor in context:
        candidate=value+'\n'+str(neighbor)
        if token_upper_bound(candidate)<=MODEL_BODY_LIMIT:
            value=candidate
    return value


def contextual_blocks(document):
    """Coalesce body lines into paragraphs, aggregate table rows, and strip noise."""
    blocks=list(document['blocks'])
    if not blocks:
        for cell in document['cells']:
            blocks.append({'text':str(cell.get('raw','')),'source':cell['source'],
                'location':{'sheet':cell['sheet'],'address':cell['address'],'row':cell['row'],'column':cell['column'],'quality_flags':cell.get('quality_flags',[])},
                'layout':{'table_id':cell['sheet'],'table_row':cell['row'],'table_column':cell['column']}})
    rows={};headers={}
    for block in blocks:
        layout=block.get('layout',{})
        if layout.get('table_id'):
            table,row=layout['table_id'],layout.get('table_row')
            rows.setdefault((table,row),[]).append(block)
            headers[table]=min(headers.get(table,row),row)
    seen_rows=set()
    major_heading=None;sub_heading=None
    i=0;n=len(blocks)
    while i<n:
        block=blocks[i]
        layout=block.get('layout',{})
        loc=block.get('location',{})
        text=str(block.get('text','')).strip()
        if loc.get('role') in ('header','footer') or loc.get('part') in ('header','footer'):
            i+=1;continue
        if layout.get('table_id'):
            table,row=layout['table_id'],layout.get('table_row')
            row_blocks=rows[(table,row)]
            header_blocks=rows[(table,headers[table])]
            header_by_column={h.get('layout',{}).get('table_column'):str(h.get('text','')).strip() for h in header_blocks}
            # Keep cell-level emission for compact 2-column key-value tables; aggregate 3+ column tables into 1 row chunk.
            if len(row_blocks)<=2:
                i+=1
                context=[f"{header_by_column.get(b.get('layout',{}).get('table_column'),'')}：{b['text']}" for b in row_blocks if b['source']!=block['source']]
                own_column=next((h['text'] for h in header_blocks if h.get('layout',{}).get('table_column')==layout.get('table_column')),None)
                if own_column:context.insert(0,own_column)
                yield block,context,list(dict.fromkeys(b['source'] for b in row_blocks))
                continue
            i+=1
            if (table,row) in seen_rows:
                continue
            seen_rows.add((table,row))
            parts=[]
            for rb in row_blocks:
                val=str(rb.get('text','')).strip()
                if not val:continue
                col_h=header_by_column.get(rb.get('layout',{}).get('table_column'),'')
                parts.append(f'{col_h}：{val}' if (col_h and row!=headers[table] and col_h!=val) else val)
            row_text='；'.join(parts)
            if not row_text or is_noise_text(row_text,loc):
                continue
            merged_block={
                'text':row_text,
                'source':row_blocks[0]['source'],
                'location':row_blocks[0].get('location',{}),
                'layout':{'table_id':table,'table_row':row},
                'quality_flags':list(dict.fromkeys(q for rb in row_blocks for q in rb.get('quality_flags',rb.get('location',{}).get('quality_flags',[])))),
            }
            path_ctx=[h['text'] for h in (major_heading,sub_heading) if h]
            refs=list(dict.fromkeys([*(h['source'] for h in (major_heading,sub_heading) if h),*(rb['source'] for rb in row_blocks)]))
            yield merged_block,path_ctx,refs
            continue
        if is_noise_text(text,loc):
            i+=1;continue
        is_heading=len(text)<60 and bool(_HEADING_RE.match(text))
        if is_heading:
            if re.match(r'^\s*(第[一二三四五六七八九十0-9]+[章]|[一二三四五六七八九十]+、)',text):
                major_heading=block;sub_heading=None
            else:
                sub_heading=block
            path_ctx=[h['text'] for h in (major_heading,sub_heading) if h and h is not block]
            refs=list(dict.fromkeys([*(h['source'] for h in (major_heading,sub_heading) if h),block['source']]))
            yield block,path_ctx,refs
            i+=1;continue
        # Coalesce consecutive body lines on the same page/flow_section into paragraph-level blocks.
        group=[block];combined=text;page=loc.get('page');flow_sec=layout.get('flow_section');bbox=loc.get('bbox')
        j=i+1
        while j<n and len(combined)<MAX_CHARS:
            nxt=blocks[j];nloc=nxt.get('location',{});nlay=nxt.get('layout',{})
            ntext=str(nxt.get('text','')).strip()
            if nlay.get('table_id') or is_noise_text(ntext,nloc):break
            if nloc.get('page')!=page or nlay.get('flow_section')!=flow_sec:break
            if len(ntext)<60 and _HEADING_RE.match(ntext):break
            if len(combined)+len(ntext)+1>MAX_CHARS:break
            if re.search(r'[。！？；]$',combined) and len(combined)>=80:break
            combined=combined+('' if re.search(r'[\u4e00-\u9fff]$',combined) and re.match(r'^[\u4e00-\u9fff]',ntext) else ' ')+ntext
            bbox=_union_bbox(bbox,nloc.get('bbox'))
            group.append(nxt);j+=1
        i=j
        merged_loc=dict(loc)
        if bbox is not None:merged_loc['bbox']=bbox
        merged_block={
            'text':combined,
            'source':group[0]['source'],
            'location':merged_loc,
            'layout':layout,
            'quality_flags':list(dict.fromkeys(q for g in group for q in g.get('quality_flags',g.get('location',{}).get('quality_flags',[])))),
        }
        path_ctx=[h['text'] for h in (major_heading,sub_heading) if h]
        refs=list(dict.fromkeys([*(h['source'] for h in (major_heading,sub_heading) if h),*(g['source'] for g in group)]))
        yield merged_block,path_ctx,refs
