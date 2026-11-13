"""Compatibility adapter for callers requesting explicit cross-block candidates.

Production screening and Agent tools use the lossless grouped comparator.
This adapter returns expanded candidates for bounded, explicit small inputs.
"""
from .text_sources import normalized_runs
from .text_exact import maximal_matches
from .text_fingerprints import MIN_MATCH
from .text_index import fingerprint_index



def compare_crossblock(left_blocks,right_blocks,template_blocks):
    left=normalized_runs(left_blocks); right=normalized_runs(right_blocks)
    templates=normalized_runs(template_blocks)
    def lookup(runs,role):
        index={}
        for i,run in enumerate(runs):
            values,_,_=fingerprint_index(run.text,role,run.locate(0,len(run.text)))
            for value in values:index.setdefault(value,set()).add(str(i))
        return index
    def candidate_keys(text,index):
        values,_,_=fingerprint_index(text)
        return set().union(*(index.get(value,set()) for value in values))
    index=lookup(right,'bid');tindex=lookup(templates,'template')
    pairs=[]; masks={}; work=0
    for side, runs in (('a',left),('b',right)):
        for i,run in enumerate(runs):
            tc=sorted(int(k) for k in candidate_keys(run.text,tindex))
            masks[(side,i)]=[False]*len(run.text)
            for n in tc:
                work+=len(run.text)*len(templates[n].text)
                for start,end,_,_ in maximal_matches(run.text,templates[n].text):
                    masks[(side,i)][start:end]=[True]*(end-start)
    for i,run in enumerate(left):
        for n in sorted(int(k) for k in candidate_keys(run.text,index)):
            work+=len(run.text)*len(right[n].text)
            pairs.append((i,n))
    matches=[]
    for i,j in pairs:
        a,b=left[i],right[j]
        for x,y,u,v in maximal_matches(a.text,b.text):
            a_spans=a.locate(x,y); b_spans=b.locate(u,v)
            if len({s['source'] for s in a_spans})<2 and len({s['source'] for s in b_spans})<2:
                continue
            # A candidate needs an actual contiguous non-template stretch.
            longest=length=0
            for p in range(y-x):
                if not masks[('a',i)][x+p] and not masks[('b',j)][u+p]:
                    length+=1; longest=max(longest,length)
                else:length=0
            if longest<MIN_MATCH:continue
            matches.append({'left':a_spans[0]['source'],'right':b_spans[0]['source'],
                'left_span':[a_spans[0]['start'],a_spans[0]['end']],
                'right_span':[b_spans[0]['start'],b_spans[0]['end']],
                'left_sources':a_spans,'right_sources':b_spans,
                'sources':list(dict.fromkeys(s['source'] for s in a_spans+b_spans)),
                'text':a.text[x:y],'length':y-x,'novel_characters':longest,
                'cross_block':True})
    return matches,True,''
