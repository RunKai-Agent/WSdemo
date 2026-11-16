"""Bayesian evidence fusion endpoint: posterior, interval, next best check."""
from fastapi import APIRouter,HTTPException
from backend.api.demo import analytics
from backend.api.p3 import latest_screen
from backend.inference import bayes

router=APIRouter()

METHOD=[
    {'title':'似然比，而不是加权打分','text':'每条证据给出「有它 / 没它」的概率倍率（LR），并标明区间来源；没有阈值拍脑袋，换一个默认分也换不掉结论方向。'},
    {'title':'先验是基率，不是感觉','text':'从抽查经验基率 3% 出发。忽略基率会把「93% 的文本重合」直接读成「93% 的串标概率」——那是把 P(证据|可疑) 和 P(可疑|证据) 弄反了。'},
    {'title':'给区间，不给假精确','text':'LR 本身有不确定性，用 3000 次可复现抽样把不确定性传到后验，输出 90% 区间；区间宽就说明还不到下结论的时候。'},
    {'title':'同源证据不重复计数','text':'同一份材料、同一批人员产生的多条线索按证据族折减（0.1 次幂），避免「线索条数」虚增成「证据强度」。'},
    {'title':'缺数据不等于没风险','text':'未评估的工具单列，不当作阴性证据；把「没查」写成「没问题」是这类系统最常见的错误。'},
    {'title':'告诉你下一条该查什么','text':'按期望信息价值（复核后区间收窄幅度）排序，把有限的核查人力放在最能改变结论的那一条。'},
]

FAMILY_LABEL={'quote':'报价规律','text':'文本复用','person':'人员与联系方式','entity':'主体关联','meta':'文件声明元数据','mixed':'文件混装','history':'历史行为','handler':'办理人线索'}


def _num(x,default=0.0):
    try:return float(x)
    except (TypeError,ValueError):return default


def _quote_evidence(pair,quote):
    items=quote.get('items') or []
    ratios=[_num(i.get('ratio')) for i in items if _num(i.get('ratio'))>0]
    matched=int(quote.get('matched_count') or len(ratios))
    median=_num(quote.get('ratio_median'))
    patterns=quote.get('patterns') or []
    dispersion=(max(ratios)-min(ratios))/median if ratios and median else 0.0
    if matched<3:return None
    if '固定比例' in patterns and matched>=4:
        lr,lo,hi=7.0,4.0,12.0
        basis=f'{matched} 项清单同一比例 {median:.3f}，离散仅 {dispersion:.1%}'
    elif patterns:
        lr,lo,hi=5.0,2.5,10.0
        basis=f'{matched} 项清单命中「{patterns[0]}」，离散 {dispersion:.1%}'
    elif dispersion<0.05:
        lr,lo,hi=3.0,1.6,6.0
        basis=f'{matched} 项比率离散 {dispersion:.1%}，未命中固定比例'
    else:
        return None
    return {'family':'quote','label':FAMILY_LABEL['quote'],'lr':lr,'lr_low':lo,'lr_high':hi,'weight':1.0,'direction':'support',
            'basis':basis,'pair':pair,'evidence_ids':[i for i in (quote.get('evidence_ids') or [])][:6]}


def _text_evidence(pair,text):
    sides=text.get('sides') or {}
    coverage=max(_num((sides.get('a') or {}).get('non_template_coverage')),_num((sides.get('b') or {}).get('non_template_coverage')))
    if coverage<0.25:return None
    if coverage>=0.6:lr,lo,hi=5.0,3.0,9.0
    elif coverage>=0.4:lr,lo,hi=2.5,1.5,4.5
    else:lr,lo,hi=1.4,1.1,2.0
    return {'family':'text','label':FAMILY_LABEL['text'],'lr':lr,'lr_low':lo,'lr_high':hi,'weight':0.6,'direction':'support',
            'basis':f'剔除模板后双向重合 {coverage:.1%}，候选 {text.get("candidate_count") or 0} 组',
            'pair':pair,'evidence_ids':(text.get('evidence_ids') or [])[:6]}


def _masked(value):
    """脱敏占位符不能当同一性证据：掩码后的值人人相同，只说明被脱敏过。"""
    raw=str(value or '')
    if not raw:return True
    return any(token in raw for token in ('*','•','●','×','***')) or 'example.invalid' in raw or 'masked' in raw.lower() or '匿名' in raw


def _person_evidence(pairs,groups,skipped):
    rows=[]
    for group in groups:
        if group.get('tool')!='extract_and_link_entities':continue
        for link in (group.get('metrics') or {}).get('links') or []:
            subjects=link.get('subjects') or []
            if len(subjects)!=2 or subjects[0]==subjects[1]:continue
            pair=tuple(sorted(subjects))
            kind=link.get('kind');value=link.get('value')
            if _masked(value):
                skipped.append({'kind':kind,'value':str(value or ''),'reason':'脱敏掩码值，原件不可比，未计入证据'})
                continue
            if kind=='邮箱':lr,lo,hi=5.0,3.0,9.0
            elif kind=='项目负责人':lr,lo,hi=2.5,1.4,4.5
            elif kind=='联系人':lr,lo,hi=2.0,1.2,3.5
            else:continue
            rows.append({'family':'person','label':FAMILY_LABEL['person'],'lr':lr,'lr_low':lo,'lr_high':hi,'weight':1.0,
                         'direction':'support','basis':f'{kind}一致：{value}（{link.get("interpretation") or "待核验"}）',
                         'pair':pair,'evidence_ids':(link.get('sources') or [])[:6]})
    return rows


def _pairs(data):
    pairs=set()
    for row in (data.get('quote_pairs') or [])+(data.get('text_pairs') or []):
        if row.get('a') and row.get('b') and row['a']!=row['b']:pairs.add(tuple(sorted((row['a'],row['b']))))
    return sorted(pairs)


def _build_pair(pair,data,group_evidence,case_id):
    evidence=[]
    for quote in data.get('quote_pairs') or []:
        if tuple(sorted((quote.get('a'),quote.get('b'))))==pair:
            item=_quote_evidence(pair,quote)
            if item:evidence.append(item)
    for text in data.get('text_pairs') or []:
        if tuple(sorted((text.get('a'),text.get('b'))))==pair:
            item=_text_evidence(pair,text)
            if item:evidence.append(item)
    for item in group_evidence:
        if item['pair']==pair:evidence.append(item)
    fused=bayes.pair_family(evidence) if evidence else []
    seed=bayes.seed_for(case_id,'|'.join(pair))
    posterior=bayes.sample(fused,bayes.PRIOR,seed)
    return {'pair':list(pair),'evidence':fused,'raw_evidence':evidence,
            'posterior':{k:bayes.r3(v) if isinstance(v,float) else v for k,v in posterior.items()},
            'tier':bayes.tier(posterior['median']),
            'path':bayes.path(fused,bayes.PRIOR),'seed':seed}


@router.get('/api/cases/{case_id}/inference')
def inference(case_id:str):
    latest=latest_screen(case_id)
    if not latest.get('result'):raise HTTPException(409,'请先运行规则初筛')
    data=analytics(case_id)
    groups=latest['result'].get('results') or []
    pairs=_pairs(data)
    if not pairs:raise HTTPException(409,'缺少可比对的主体对')
    skipped=[]
    person=_person_evidence(pairs,groups,skipped)
    built=[_build_pair(pair,data,person,case_id) for pair in pairs]
    hero=max(built,key=lambda x:x['posterior']['median'])
    value=bayes.information_value(hero['evidence'],bayes.PRIOR,hero['seed'])
    robust=bayes.robustness(hero['evidence'],bayes.PRIOR,hero['seed'])
    unevaluated=[{'tool':g.get('tool'),'label':FAMILY_LABEL.get(g.get('tool',''),g.get('tool','')),
                  'state':(g.get('contract') or {}).get('label') or g.get('status'),
                  'warnings':(g.get('warnings') or [])[:2]} for g in groups
                 if g.get('status')=='needs_input']
    next_best=[{'family':r['family'],'label':r['label'],'p_now':bayes.r3(r['p_now']),
                'p_confirmed':bayes.r3(r['p_confirmed']),'p_refuted':bayes.r3(r['p_refuted']),
                'shrink':bayes.r3(r['shrink']),'flip':r['flip'],'swing':bayes.r3(r['swing']),
                'tier_now':bayes.tier(r['p_now'])['label'],'tier_refuted':bayes.tier(r['p_refuted'])['label'],
                'ci_before':[bayes.r3(x) for x in r['ci_before']],
                'ci_confirmed':[bayes.r3(x) for x in r['ci_confirmed']],
                'ci_refuted':[bayes.r3(x) for x in r['ci_refuted']],
                'evidence_ids':r['evidence_ids'][:3]} for r in value['rows'][:3]]
    return {'case_id':case_id,'material_revision':data.get('material_revision'),'stale':data.get('stale'),
            'prior':{'p':bayes.PRIOR,'label':'抽查经验基率 3%','note':'可配置;按公开稽查案例的经验水平,不代表本项目已成立'},
            'hero':{'pair':hero['pair'],'posterior':hero['posterior'],'tier':hero['tier'],
                    'path':hero['path'],'evidence_count':len(hero['evidence']),'seed':hero['seed']},
            'pairs':[{'pair':p['pair'],'posterior':p['posterior'],'tier':p['tier'],
                      'evidence':[{'label':e['label'],'lr':e['lr'],'basis':e['basis']} for e in p['evidence']]} for p in built],
            'next_best':next_best,'robustness':{'full':{k:bayes.r3(v) if isinstance(v,float) else v for k,v in robust['full'].items()},
                                                'without_top':(dict(robust['without_top']) if robust['without_top'] else None),
                                                'flip':robust['flip'],'note':robust.get('note','')},
            'method':METHOD,'unevaluated':unevaluated,'incomparable':skipped,
            'is_demo':bool(data.get('is_demo')),
            'warnings':['后验是线索强度，不是违法认定；区间宽表示证据仍不足。']
                       +(['演示材料中的人员与联系方式为合成构造，此处后验只演示流程，不代表真实判断。'] if data.get('is_demo') else [])}
