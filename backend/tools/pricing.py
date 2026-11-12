"""Deterministic quote screens; all thresholds are demonstration settings."""
import json
from decimal import Decimal, InvalidOperation, localcontext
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

def compare_quotes(rows_a, rows_b, revision=0):
    cfg=rule_config(); exclusions=[]
    def index(rows, side):
        result={}; duplicates=set()
        for row in rows:
            key=tuple(str(row.get(k,'')).strip() for k in ('code','spec','unit'))
            if not all(key): exclusions.append({'side':side,'reason':'缺少清单编码、规格或单位','source':row.get('source')}); continue
            if key in result: duplicates.add(key)
            else: result[key]=row
        for key in duplicates:
            result.pop(key,None); exclusions.append({'side':side,'key':key,'reason':'重复清单键'})
        return result
    a,b=index(rows_a,'a'),index(rows_b,'b'); items=[]
    for key in sorted(a.keys() | b.keys()):
        if key not in a or key not in b:
            exclusions.append({'key':key,'reason':'另一方未匹配'});continue
        x,y=a[key],b[key]; reason=None
        if x.get('counterevidence') or y.get('counterevidence'):
            for ref in (x.get('counterevidence') or y.get('counterevidence')):
                exclusions.append({'key':key,'reason':'人工标注共同定额或公开价格依据，待复核','evidence_id':ref['evidence_id'],'note':ref['note'],'a_source':x.get('source'),'b_source':y.get('source')})
            continue
        if not x.get('source') or not y.get('source'): reason='缺少来源单元格'
        elif x.get('category') in ('统一费率','暂列金额','统一价') or y.get('category') in ('统一费率','暂列金额','统一价'): reason='统一费率、统一价或暂列金额，待核验来源'
        elif x.get('formula_unverified') or y.get('formula_unverified') or x.get('ocr_unverified') or y.get('ocr_unverified'): reason='公式结果待核验或识别数字待核验'
        elif not x.get('currency') or x.get('currency')!=y.get('currency'): reason='币种缺失或不一致'
        elif not x.get('tax_basis') or x.get('tax_basis')!=y.get('tax_basis'): reason='税口径缺失或不一致'
        elif not x.get('price_basis') or x.get('price_basis')!=y.get('price_basis') or x.get('price_basis') not in ('unit_price','line_total'): reason='报价口径未明确或不一致'
        elif x.get('price_basis')=='line_total' and (not x.get('quantity') or not y.get('quantity') or str(x['quantity'])!=str(y['quantity'])): reason='合价数量缺失或不一致'
        try:
            av,bv=Decimal(str(x.get('amount',''))),Decimal(str(y.get('amount','')))
            if not av.is_finite() or not bv.is_finite() or av<=0 or bv<=0: reason=reason or '金额不是正数'
            elif av.adjusted()>18 or bv.adjusted()>18 or av.adjusted() < -8 or bv.adjusted() < -8: reason=reason or '金额超出安全计算范围'
        except (InvalidOperation,ValueError): reason=reason or '金额无效'
        if reason: exclusions.append({'key':key,'reason':reason,'a_source':x.get('source'),'b_source':y.get('source')});continue
        items.append({'key':key,'a_amount':str(av),'b_amount':str(bv),'a_source':x['source'],'b_source':y['source'],'a_field_sources':x.get('field_sources',{}),'b_field_sources':y.get('field_sources',{}),'a_review_revision':x.get('review_revision'),'b_review_revision':y.get('review_revision'),'a_quantity':str(x.get('quantity','')),'b_quantity':str(y.get('quantity','')),'currency':x['currency'],'tax_basis':x['tax_basis'],'price_basis':x['price_basis'],'ratio':str(bv/av),'difference':str(bv-av)})
    coverage={'aligned':len(items),'a_rows':len(rows_a),'b_rows':len(rows_b),'a_coverage':len(items)/len(rows_a) if rows_a else 0,'b_coverage':len(items)/len(rows_b) if rows_b else 0}
    metrics={'valid_count':len(items),'items':items,'rule_config':cfg}
    if len(items)<cfg['min_items']:
        return ToolResult(status='needs_input',tool='analyze_quote_pattern',version=cfg['version'],material_revision=revision,metrics=metrics,coverage=coverage,exclusions=exclusions,warnings=['有效匹配项不足5项或报价口径未明确'])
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
    return ToolResult(status='ok',tool='analyze_quote_pattern',version=cfg['version'],material_revision=revision,metrics=metrics,findings_candidates=[{'patterns':patterns,'items':items}] if patterns else [],exclusions=exclusions,coverage=coverage,warnings=['达到演示阈值不能证明报价规律具有统计显著性。共同定额或公开价仍需核对来源。'])
