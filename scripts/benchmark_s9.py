"""Reproducible S9-0 index + verified pair retrieval probe; not final S9 engine.
Run each route in an isolated single-thread process. No position Cartesian output.
"""
import os
os.environ['OMP_NUM_THREADS']='1'
os.environ['OPENBLAS_NUM_THREADS']='1'
import argparse,bisect,hashlib,itertools,json,platform,random,resource,time,zlib
from pathlib import Path
from backend.tools.text_fingerprints import fingerprints,K


def corpus(kind):
    if kind=='actual':
        from backend.tools.text_sources import normalized_runs
        rows=json.loads(Path('fixtures/holdout/s9/actual-parsed.json').read_text())
        return [r.text for d in rows for b in d['blocks'] for r in normalized_runs([b])],None
    rng=random.Random(910)
    def text(n):return ''.join(chr(rng.randrange(0x4e00,0x9fff)) for _ in range(n))
    if kind=='small':
        base=text(100)
        return [base,base[:29]+'差'+text(70),text(20)+base[10:40]+text(20),base[:29], '甲'*90,'乙'+'甲'*60,'招标模板'*12,'招标模板'*12,base[:15]+base[15:],base[:14]+'误'+base[15:]],None
    docs=[text(20000) for _ in range(100)]
    if kind=='random':
        docs[1]=docs[1][:100]+docs[0][200:300]+docs[1][200:]
        return docs,{(0,1)}
    common=text(16000)
    return [common+d[16000:] for d in docs],set(itertools.combinations(range(100),2))


def oracle(docs):
    # Independent exhaustive 30-character equality; a >=30 run exists iff a 30-window exists.
    windows=[{s[i:i+30] for i in range(len(s)-29)} for s in docs]
    return {pair for pair in itertools.combinations(range(len(docs)),2) if windows[pair[0]]&windows[pair[1]]}


def build(docs,route):
    index={}
    if route=='winnowing':
        for d,s in enumerate(docs):
            for h,p in fingerprints(s):index.setdefault(h,[]).append((d,p))
        return index,10
    if route=='full30':
        for d,s in enumerate(docs):
            for p in range(len(s)-29):index.setdefault(s[p:p+30],[]).append((d,p))
        return index,30
    import numpy as np
    from pydivsufsort import divsufsort
    starts=[];parts=[];total=0
    for s in docs:
        starts.append(total);parts.append(s+'\0');total+=len(s)+1
    joined=''.join(parts);sa=divsufsort(np.fromiter(map(ord,joined),dtype=np.int32))
    # Sorted suffixes group exact 30-windows; keep all within-file positions.
    for pos in sa:
        pos=int(pos);d=bisect.bisect_right(starts,pos)-1;p=pos-starts[d]
        if p+30<=len(docs[d]):index.setdefault(docs[d][p:p+30],[]).append((d,p))
    return index,30


def retrieve(docs,index,k):
    pairs=set();witness={};groups=0
    for occurrences in index.values():
        bydoc={}
        for d,p in occurrences:bydoc.setdefault(d,[]).append(p)
        if len(bydoc)<2:continue
        groups+=1
        for a,b in itertools.combinations(sorted(bydoc),2):
            if (a,b) in pairs:continue
            found=False
            for i in bydoc[a]:
                if found:break
                for j in bydoc[b]:
                    # Hashes are not evidence. Compare Unicode and extend around seed.
                    if docs[a][i:i+k]!=docs[b][j:j+k]:continue
                    l=0;r=k
                    while i-l>0 and j-l>0 and docs[a][i-l-1]==docs[b][j-l-1] and r+l<30:l+=1
                    while i+r<len(docs[a]) and j+r<len(docs[b]) and docs[a][i+r]==docs[b][j+r] and r+l<30:r+=1
                    if r+l>=30:
                        pairs.add((a,b));witness[f'{a}:{b}']=[i-l,i+r,j-l,j+r];found=True;break
    return pairs,witness,groups


def run(kind,route):
    docs,expected=corpus(kind)
    if expected is None:expected=oracle(docs)
    digest=hashlib.sha256(json.dumps(docs,ensure_ascii=False).encode()).hexdigest()
    base=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start=time.perf_counter();index,k=build(docs,route);built=time.perf_counter()
    pairs,witness,groups=retrieve(docs,index,k);end=time.perf_counter()
    for key,(i,e,j,f) in witness.items():
        a,b=map(int,key.split(':'));assert e-i>=30 and docs[a][i:e]==docs[b][j:f]
    # Compact serialized index size measured streaming, without a second full copy.
    compressor=zlib.compressobj();size=0
    for key,value in index.items():size+=len(compressor.compress((json.dumps([key,value],ensure_ascii=False)+'\n').encode()))
    size+=len(compressor.flush())
    tp=len(pairs&expected)
    return dict(kind=kind,route=route,sha256=digest,characters=sum(map(len,docs)),documents=len(docs),index_seconds=built-start,query_seconds=end-built,seconds=end-start,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,baseline_rss_bytes=base,compressed_index_bytes=size,result_bytes=len(json.dumps(witness)),groups=groups,pairs=len(pairs),expected_pairs=len(expected),recall=tp/len(expected) if expected else 1,precision=tp/len(pairs) if pairs else 1,location_verified=len(witness),correct=pairs==expected,scope='index + exact verified file-pair detection and one witness per pair; not full occurrence expansion, template subtraction, API or recovery')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--kind',choices=['small','random','repeat','actual'],required=True);p.add_argument('--route',choices=['winnowing','full30','suffix'],required=True);a=p.parse_args();print(json.dumps(run(a.kind,a.route)))
