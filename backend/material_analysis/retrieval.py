"""Local search with separate lexical, semantic and verified-fact retrieval."""
import json
import re
import unicodedata

from backend.db import db
from . import store

_HAN = re.compile(r'[\u3400-\u9fff]+')
_WORD = re.compile(r'[a-z]+|\d+(?:\.\d+)?')
_FORMULA = re.compile(r'\d+(?:\.\d+)?\s*[×*]\s*\d+(?:\.\d+)?\s*=\s*\d+(?:\.\d+)?')
_CONCEPTS = (
    (('乘积', '算错', '复算', '计算错误', '测算结果'), ('计算', '复算', '测算')),
    (('公开范例', '公共示例', '计算示例'), ('公共示例', '公开示例', '招标方', '填表方式')),
    (('水流', '排水', '通水'), ('通水', '排水', '导排')),
    (('通行', '交通'), ('通行', '应急通行', '应急通道')),
    (('截面', '断面'), ('断面', '截面', '自主测算')),
)


def normalize(value):
    return unicodedata.normalize('NFKC', value).casefold().replace('＊', '*')


def terms(value):
    text = normalize(value)
    cjk = [word[i:i + 2] for word in _HAN.findall(text) for i in range(len(word) - 1)]
    return list(dict.fromkeys([*cjk, *_WORD.findall(text)]))


def lexical_ranks(cid, revision, sources, query_terms):
    if not query_terms:
        return {}
    profile = store.segment_profile()
    with db() as c:
        c.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS material_search USING
                     fts5(case_id UNINDEXED, revision UNINDEXED, profile UNINDEXED,
                          source_id UNINDEXED, terms)""")
        c.execute("""CREATE TABLE IF NOT EXISTS material_search_versions(
                     case_id TEXT, revision INTEGER, profile TEXT, digest TEXT,
                     PRIMARY KEY(case_id,revision,profile))""")
        scope = (cid, revision, profile)
        digest = store.digest([s['id'] for s in sources])
        saved = c.execute('SELECT digest FROM material_search_versions WHERE case_id=? AND revision=? AND profile=?', scope).fetchone()
        if not saved or saved[0] != digest:
            c.execute('BEGIN IMMEDIATE')
            current = c.execute('SELECT revision FROM case_revisions WHERE case_id=?', (cid,)).fetchone()
            if not current or current[0] != revision:
                return {}
            c.execute('DELETE FROM material_search WHERE case_id=? AND profile=?', (cid, profile))
            c.execute('DELETE FROM material_search_versions WHERE case_id=? AND profile=?', (cid, profile))
            c.executemany('INSERT INTO material_search VALUES(?,?,?,?,?)', (
                (*scope, s['id'], ' '.join(terms((s['payload'].get('retrieval_text',s['payload']['text']) if s['payload'].get('layout',{}).get('table_id') else s['payload']['text']) + ' ' + s['name'])))
                for s in sources
            ))
            c.execute('INSERT INTO material_search_versions VALUES(?,?,?,?)', (*scope, digest))
        expression = ' OR '.join('"' + token + '"' for token in query_terms)
        hits = c.execute('''SELECT source_id FROM material_search WHERE material_search MATCH ?
                            AND case_id=? AND revision=? AND profile=? ORDER BY bm25(material_search),source_id LIMIT 120''',
                         (expression, *scope)).fetchall()
    return {r[0]: i + 1 for i, r in enumerate(hits)}


def calculation_refs(cid, revision, query):
    if not any(word in query for word in ('算错', '复算', '计算错误', '计算结果不符', '算术错误')):
        return set()
    from .adjudication import VERSION
    with db() as c:
        rows = c.execute("""SELECT json_extract(p.payload_json,'$.judgment.source_facts')
            FROM material_publications p
            WHERE p.case_id=? AND p.revision=? AND p.origin='screen'
            AND p.input_key=(SELECT input_key FROM material_analysis_jobs
              WHERE case_id=? AND revision=? ORDER BY created DESC LIMIT 1)
            AND json_extract(p.payload_json,'$.judgment.version')=?
            AND json_type(p.payload_json,'$.judgment.calculation')='array'
            AND NOT EXISTS(SELECT 1 FROM finding_reviews r WHERE r.version_id=p.id
               AND r.rowid=(SELECT MAX(q.rowid) FROM finding_reviews q WHERE q.version_id=p.id)
               AND r.decision='excluded')""", (cid, revision, cid, revision, VERSION)).fetchall()
    return {fact['evidence_id'] for row in rows for fact in json.loads(row[0] or '[]')
            if store.verify(cid, fact['evidence_id'])}


def rank(cid, revision, sources, query):
    if not sources or not query.strip():
        return sources
    from . import semantic
    import numpy as np

    query = normalize(query)[:500]
    values = [normalize(s['payload']['text']) for s in sources]
    concept_terms = tuple(tuple(words) for triggers, words in _CONCEPTS if any(w in query for w in triggers))
    query_terms = terms(query + ' ' + ' '.join(word for group in concept_terms for word in group))
    lexical = lexical_ranks(cid, revision, sources, query_terms)
    verified = calculation_refs(cid, revision, query)
    texts=[s['payload'].get('retrieval_text',s['payload']['text']) for s in sources]
    vectors=semantic.cached_embeddings(texts)
    lexical_texts=(text for item,text in sorted(zip(sources,texts),key=lambda pair:lexical.get(pair[0]['id'],121))
                   if item['id'] in lexical and text not in vectors)
    # Initial screening populates the full semantic candidate pool for prose.
    # Only a bounded set of lexical candidates needs inference on the request path.
    cold=list(dict.fromkeys(lexical_texts))[:48]
    if not vectors and not cold:
        cold=list(dict.fromkeys(texts))[:48]
    dense={}
    try:
        query_vector,*fresh=semantic.embeddings([query,*cold])
        vectors.update(zip(cold,fresh))
        scored=[(i,vectors[text]) for i,text in enumerate(texts) if text in vectors]
        if scored:
            order=np.argsort(-(np.stack([vector for _,vector in scored])@query_vector),kind='stable')
            dense={sources[scored[int(i)][0]]['id']:pos+1 for pos,i in enumerate(order)}
    except RuntimeError as exc:
        if str(exc)!='semantic_model_not_ready':
            raise
    formulas = [re.sub(r'\s+', '', f.replace('*', '×')) for f in _FORMULA.findall(query)]
    numbers = re.findall(r'(?<![a-z0-9])[a-z0-9]+(?:[.-][a-z0-9]+)*(?![a-z0-9])', query)
    code_tokens={token for token in numbers if len(token)>=5 and any(c.isdigit() for c in token)}
    column_terms=next((names for ask,names in (
        (('单价',),('单价',)),(('合价','本项金额'),('合价','本项金额','金额')),
        (('数量','工程量'),('数量','工程量')),(('单位',),('单位',)),
        (('税口径','含税'),('税','税口径')))
        if any(word in query for word in ask)),())
    asks_calculation = any(w in query for w in ('乘积', '算错', '复算', '估算', '合价', '计算'))
    asks_template = any(w in query for w in ('公开范例', '公共示例', '模板', '招标方'))
    asks_requirement = any(w in query for w in ('限制', '是否允许', '适用条件', '验收要求', '必须', '不得'))
    owners = {s['bidder_id'] for s in sources if s.get('bidder_id')}
    named = {owner for owner in owners if any(part and part in query for part in (
        normalize(owner), normalize(re.split(r'建工|道路|市政|工程|建设|有限', owner)[0])))}
    def score(i):
        item=sources[i]
        ident=item['id']
        text=values[i]
        compact=re.sub(r'\s+', '', text.replace('*', '×'))
        formula_hit=any(f in compact for f in formulas)
        words=set(re.findall(r'[a-z0-9]+(?:[.-][a-z0-9]+)*', text))
        match_number=any(n in words for n in numbers)
        rrf=(1/(60+lexical[ident]) if ident in lexical else 0)+(1/(60+dense[ident]) if ident in dense else 0)
        context=normalize(item['payload'].get('retrieval_text', text))
        is_table=item['payload'].get('layout',{}).get('table_id')
        header=context.split('\n',2)[1:2] if is_table else []
        code_in_row=bool(code_tokens and any(code in set(re.findall(r'[a-z0-9]+(?:[.-][a-z0-9]+)*', context)) for code in code_tokens))
        column_hit=any(term in title for title in header for term in column_terms)
        boost=.007*sum(any(w in text for w in group) for group in concept_terms)
        if asks_calculation and _FORMULA.search(text):boost+=.016
        if asks_template and item['role']=='tender_template':boost+=.010
        if asks_requirement and item['role']=='tender_template' and any(
                w in text for w in ('必须', '不得', '至少', '应维持', '应避开', '禁止')):
            boost+=.016
        if named and item['bidder_id'] in named:boost+=.010
        if concept_terms and any(w in context for group in concept_terms for w in group):boost+=.002
        if match_number:boost+=.020
        if code_in_row and column_hit:boost+=.060
        elif code_in_row:boost+=.014
        elif column_hit:boost+=.008
        return (formula_hit or ident in verified and (not named or item['bidder_id'] in named), rrf+boost)
    seen=set();ranked=[]
    for i in sorted(range(len(sources)), key=score, reverse=True):
        item=sources[i];payload=item['payload']
        identity=(item['file_id'],payload.get('parent') or item['id'],payload.get('offset',0),payload['text'])
        if identity not in seen:
            seen.add(identity);ranked.append(item)
    return ranked
