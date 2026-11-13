"""Deterministic quote screens; all thresholds are demonstration settings."""
import json
from decimal import Decimal, localcontext
from pathlib import Path
from statistics import median
from .contracts import ToolResult

RULES_PATH = Path(__file__).with_name('quote_rules.json')

def rule_config():
    config = json.loads(RULES_PATH.read_text())
    if config['min_items'] < 5 or config['linear_min_unique'] < 3: raise ValueError('报价规则配置无效')
    for key in ('min_share','ratio_tolerance','money_tolerance','linear_range_ratio'):
        x = Decimal(config[key])
        if not x.is_finite() or x <= 0: raise ValueError('报价规则配置无效')
    if Decimal(config['min_share']) > 1 or Decimal(config['linear_range_ratio']) < 1: raise ValueError('报价规则配置无效')
    return config

def compare_quotes(rows_a, rows_b, revision=0, *, parties=None):
    from .quote_diagnostics import diagnose
    cfg=rule_config()
    with localcontext() as ctx:
        ctx.prec=40
        metrics,coverage,exclusions,evidence=diagnose(rows_a,rows_b,cfg,parties)
    items=metrics['items']
    if len(items)<cfg['min_items']:
        detail='；'.join(f'{reason} {count} 条' for reason,count in metrics['exclusion_counts'].items())
        warning=f'匹配明细 {metrics["matched_count"]} 条，有效明细 {len(items)} 条，排除诊断明细 {metrics["excluded_entries"]} 条，未达到系统配置的 {cfg["min_items"]} 条计算门槛'
        if detail: warning+=f'；原因统计（同一明细可有多项原因）：{detail}'
        return ToolResult(status='needs_input',tool='analyze_quote_pattern',version=cfg['version'],material_revision=revision,metrics=metrics,coverage=coverage,exclusions=exclusions,evidence_ids=evidence,warnings=[warning])
    with localcontext() as ctx:
        ctx.prec=40
        aa=[Decimal(i['a_amount']) for i in items];bb=[Decimal(i['b_amount']) for i in items]
        ratios=[y/x for x,y in zip(aa,bb)];diffs=[y-x for x,y in zip(aa,bb)];rm=median(ratios);dm=median(diffs)
        linear=None
        if len(set(aa))>=cfg['linear_min_unique'] and max(aa)>=min(aa)*Decimal(cfg['linear_range_ratio']):
            am=sum(aa)/len(aa);bm=sum(bb)/len(bb);denom=sum((x-am)**2 for x in aa)
            slope=sum((x-am)*(y-bm) for x,y in zip(aa,bb))/denom;intercept=bm-slope*am
            linear={'slope':str(slope),'intercept':str(intercept)}
        for item,x,y,ratio,diff in zip(items,aa,bb,ratios,diffs):
            item.update(ratio_residual=str(ratio-rm),difference_residual=str(diff-dm),repeat_match=x==y,ratio_match=abs(ratio-rm)<=Decimal(cfg['ratio_tolerance']),difference_match=abs(diff-dm)<=Decimal(cfg['money_tolerance']))
            if linear:
                residual=y-(slope*x+intercept);item.update(linear_prediction=str(slope*x+intercept),linear_residual=str(residual),linear_match=abs(residual)<=Decimal(cfg['money_tolerance']))
        share=lambda key:sum(bool(i.get(key)) for i in items)/len(items)
        rs,ds,reps=share('ratio_match'),share('difference_match'),share('repeat_match'); ls=share('linear_match') if linear else None
        threshold=float(cfg['min_share']);patterns=[]
        if reps>=threshold:patterns.append('重复报价')
        if rs>=threshold:patterns.append('固定比例')
        if ds>=threshold:patterns.append('固定差额')
        if linear and ls>=threshold and not (rs>=threshold or ds>=threshold):patterns.append('线性关系')
        if linear: linear['share']=ls
        metrics.update(ratio_median=str(rm),ratio_share=rs,difference_median=str(dm),difference_share=ds,repeat_share=reps,linear=linear,linear_unavailable_reason=None if linear else '取值变化不足，无法拟合线性关系')
    return ToolResult(status='ok',tool='analyze_quote_pattern',version=cfg['version'],material_revision=revision,metrics=metrics,findings_candidates=[{'patterns':patterns,'items':items}] if patterns else [],exclusions=exclusions,coverage=coverage,evidence_ids=evidence,warnings=['演示阈值不是统计显著性证明；共同定额或公开价需核对来源'])
