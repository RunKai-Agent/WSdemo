"""Deterministic source segments and bounded context for BGE retrieval."""
from bisect import bisect_right
import re
import unicodedata

MAX_CHARS = 180
MODEL_BODY_LIMIT = 254
FORMULA = re.compile(r'\d+(?:\.\d+)?\s*[×*＊]\s*\d+(?:\.\d+)?\s*[=＝]\s*\d+(?:\.\d+)?')
SENTENCE_END = re.compile(r'[。！？；\n]+|(?<!\d)[.!?](?!\d)')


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
    """Table rows stay associated with their headers and original cell IDs."""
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
    heading=None
    for i,block in enumerate(blocks):
        layout=block.get('layout',{})
        text=block['text']
        if layout.get('table_id'):
            table,row=layout['table_id'],layout.get('table_row')
            row_blocks=rows[(table,row)]
            header_blocks=rows[(table,headers[table])]
            header_by_column={h.get('layout',{}).get('table_column'):h['text'] for h in header_blocks}
            context=[f"{header_by_column.get(b.get('layout',{}).get('table_column'),'')}：{b['text']}" for b in row_blocks if b['source']!=block['source']]
            own_column=next((h['text'] for h in header_blocks if h.get('layout',{}).get('table_column')==layout.get('table_column')),None)
            if own_column:context.insert(0,own_column)
            refs=[b['source'] for b in row_blocks]
        else:
            if len(text)<60 and re.match(r'^\s*(第[一二三四五六七八九十0-9]+[章节条]|[一二三四五六七八九十]+、|\d+(?:\.\d+)*[.、 ]+)',text):
                heading=block
            neighbors=[other for other in blocks[max(0,i-1):i+2] if other is not block and not other.get('layout',{}).get('table_id')]
            contextual=[*([heading] if heading and heading is not block else []),*neighbors]
            context=[b['text'] for b in contextual if b['text'].strip()]
            refs=[b['source'] for b in contextual]
        yield block,context,list(dict.fromkeys(refs))
