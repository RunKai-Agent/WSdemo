"""Likelihood-ratio evidence fusion with uncertainty and value-of-information.

Pure functions only: no model calls, deterministic Monte Carlo, same inputs give
the same interval. LRs are deliberately coarse buckets, documented per family.
"""
import math,random,hashlib

PRIOR=0.03
DRAWS=3000
Z=3.919   # ln(hi/lo) / 2 covers a ~95% lognormal band
TIERS=((0.15,'证据不足','证据强度不足以支持进一步核查'),
       (0.40,'一般','存在可解释的共性，需补充独立事实'),
       (0.70,'较强','多项独立证据同向，建议优先核查'),
       (1.01,'强','证据族同向且集中，建议作为重点核查对象'))


def tier(p):
    for limit,label,note in TIERS:
        if p<limit:return {'label':label,'note':note}
    return {'label':TIERS[-1][1],'note':TIERS[-1][2]}


def _sigma(lo,hi):
    return max(0.05,math.log(max(hi,1e-9)/max(lo,1e-9))/Z)


def sample(items,prior=PRIOR,seed=0):
    """Posterior draws; each item adds weight*log(LR) with lognormal LR noise."""
    rng=random.Random(seed);base=math.log(prior/(1-prior))
    draws=[]
    for _ in range(DRAWS):
        s=base
        for it in items:
            mu=math.log(it['lr']);sig=_sigma(it['lr_low'],it['lr_high'])
            s+=it.get('weight',1.0)*rng.gauss(mu,sig)
        draws.append(1/(1+math.exp(-s)))
    draws.sort()
    return {'median':_q(draws,0.5),'low':_q(draws,0.05),'high':_q(draws,0.95),
            'mean':sum(draws)/len(draws),'sd':_sd(draws),'n':len(draws)}


def _q(sorted_values,p):
    if not sorted_values:return 0.0
    k=min(len(sorted_values)-1,max(0,int(round(p*(len(sorted_values)-1)))))
    return sorted_values[k]


def _sd(values):
    mean=sum(values)/len(values)
    return math.sqrt(sum((v-mean)**2 for v in values)/len(values))


def path(items,prior=PRIOR):
    """Point path for the waterfall: start at prior, multiply median LRs in order."""
    steps=[];current=prior
    for it in items:
        odds=current/(1-current)*it['lr']**it.get('weight',1.0)
        nxt=odds/(1+odds)
        steps.append({'label':it['label'],'family':it['family'],'lr':it['lr'],
                      'from':current,'to':nxt,'delta':nxt-current,
                      'direction':it.get('direction','support'),'basis':it['basis']})
        current=nxt
    return {'steps':steps,'final':current}


def pair_family(items):
    """Collapse same-family evidence: strongest LR keeps full weight, corroboration damps."""
    groups={}
    for it in items:groups.setdefault(it['family'],[]).append(it)
    out=[]
    for family,members in groups.items():
        members.sort(key=lambda x:-math.log(x['lr']))
        head=dict(members[0]);extra=members[1:]
        if extra:
            boost=1.0
            for m in extra:boost*=m['lr']**0.1
            head['lr']=round(head['lr']*boost,2)
            head['lr_low']=round(head['lr_low']*max(1.0,boost**0.5),2)
            head['lr_high']=round(head['lr_high']*max(1.0,boost**0.5),2)
            head['merged']=[m['label'] for m in extra]
            head['basis']=head['basis']+'；另有 '+str(len(extra))+' 条同族证据按 0.1 次幂折减计入（避免同源重复计数）'
            head['weight']=1.0
        out.append(head)
    return out


def information_value(items,prior=PRIOR,seed=0):
    """Value of re-checking one evidence family.

    Two outcomes: confirmed (LR kept, its uncertainty halved) or refuted (evidence
    removed). Weighted by the current posterior, so an almost-certain fact has little
    left to tell us while a contested one can still move the conclusion.
    """
    current=sample(items,prior,seed);p=current['median']
    width=current['high']-current['low'];rows=[]
    for i,it in enumerate(items):
        confirmed=dict(it)
        mu=math.log(it['lr']);sig=_sigma(it['lr_low'],it['lr_high'])
        confirmed['lr_low']=round(math.exp(mu-sig/2),2)
        confirmed['lr_high']=round(math.exp(mu+sig/2),2)
        kept=sample(items[:i]+[confirmed]+items[i+1:],prior,seed+1)
        removed=sample(items[:i]+items[i+1:],prior,seed+2)
        w_kept=kept['high']-kept['low'];w_removed=removed['high']-removed['low']
        expected=p*w_kept+(1-p)*w_removed
        rows.append({'family':it['family'],'label':it['label'],
                     'p_now':p,'p_confirmed':kept['median'],'p_refuted':removed['median'],
                     'width_before':width,'width_expected':expected,
                     'shrink':max(0.0,(width-expected)/width) if width else 0.0,
                     'flip':tier(removed['median'])['label']!=tier(p)['label'],
                     'swing':abs(removed['median']-p),
                     'ci_before':[current['low'],current['high']],
                     'ci_confirmed':[kept['low'],kept['high']],
                     'ci_refuted':[removed['low'],removed['high']],
                     'evidence_ids':it.get('evidence_ids',[]),'pair':it.get('pair')})
    rows.sort(key=lambda r:(-int(r['flip']),-r['swing'],-r['shrink']))
    return {'sd':current['sd'],'rows':rows}


def robustness(items,prior=PRIOR,seed=0):
    full=sample(items,prior,seed)
    if not items:return {'full':full,'without_top':None,'flip':False}
    top=max(items,key=lambda x:abs(math.log(x['lr'])));rest=[x for x in items if x is not top]
    without=sample(rest,prior,seed+7)
    flip=tier(full['median'])['label']!=tier(without['median'])['label']
    return {'full':full,'without_top':dict(without,label=top['label']),'flip':flip,
            'note':'去掉最强一族证据后' + ('结论档位发生变化，说明结论依赖单一证据' if flip else '结论档位不变，结论不依赖单一证据')}


def seed_for(*parts):
    raw='|'.join(str(p) for p in parts).encode('utf-8')
    return int(hashlib.sha256(raw).hexdigest()[:8],16)


def r3(x):
    return round(float(x),3)
