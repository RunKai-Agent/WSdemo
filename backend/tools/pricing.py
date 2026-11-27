"""Deterministic quote screens; all thresholds are demonstration settings."""
import json
import math
import re
from decimal import Decimal, localcontext
from pathlib import Path
from statistics import median
from .contracts import ToolResult

_FORMULA_ROW_RE = re.compile(r'(?<=[A-Za-z\$])\d+')
_TRIVIAL_FORMULA_RE = re.compile(r'^=[A-Z]+\{r\}\*[A-Z]+\{r\}$|^=SUM\([A-Z]+\{r\}:[A-Z]+\{r\}\)$')

def _pearson_r(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 5:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(vx * vy)

def _formula_skeleton(raw: str) -> str:
    s = re.sub(r'\s+', '', str(raw or '')).upper()
    if not s.startswith('='):
        return ''
    return _FORMULA_ROW_RE.sub('{r}', s)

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
        # P2-3: Pearson correlation with dual-metric tightness gate (ratio spread OR normalized
        # linear residual) so wide-price-range independent quotes don't false-positive while
        # preserving both proportional jitter (y ≈ k*x) and fixed-offset linear rigging (y ≈ k*x + c).
        pr=_pearson_r([float(x) for x in aa],[float(y) for y in bb])
        if pr is not None:
            metrics['pearson_r']=round(pr,6)
            if pr>=0.995 and not patterns and len(set(aa))>=cfg['linear_min_unique']:
                ratios_f=[float(r) for r in ratios]
                rm_f=float(rm)
                ratio_tight=bool(ratios_f) and (sum(abs(r-rm_f)<=0.03*max(abs(rm_f),1e-9) for r in ratios_f)/len(ratios_f))>=0.80
                resid_tight=False
                if linear is not None:
                    sf,inf=float(slope),float(intercept)
                    resid_tight=(sum(abs(float(y)-(sf*float(x)+inf))/max(abs(float(y)),1.0)<=0.02 for x,y in zip(aa,bb))/len(aa))>=0.80
                if ratio_tight or resid_tight:
                    patterns.append('分项报价高度线性相关')
        # P2-3: Excel formula skeleton homology restricted strictly to valid comparable items
        # (excluding rows already rejected for currency/tax/basis mismatch).
        valid_keys={tuple(item['key']) for item in items}
        a_form={tuple(str(r.get(k,'') or '').strip() for k in ('code','spec','unit')):_formula_skeleton(r.get('raw','')) for r in rows_a if str(r.get('raw','')).strip().startswith('=')}
        b_form={tuple(str(r.get(k,'') or '').strip() for k in ('code','spec','unit')):_formula_skeleton(r.get('raw','')) for r in rows_b if str(r.get('raw','')).strip().startswith('=')}
        shared_skels=[a_form[k] for k in (set(a_form)&set(b_form)&valid_keys) if a_form[k] and a_form[k]==b_form[k] and not _TRIVIAL_FORMULA_RE.match(a_form[k])]
        if len(shared_skels)>=5:
            metrics['shared_formula_skeletons']={'count':len(shared_skels),'samples':sorted(set(shared_skels))[:5]}
            patterns.append('Excel公式结构同源')
        if linear: linear['share']=ls
        metrics.update(ratio_median=str(rm),ratio_share=rs,difference_median=str(dm),difference_share=ds,repeat_share=reps,linear=linear,linear_unavailable_reason=None if linear else '取值变化不足，无法拟合线性关系')
    return ToolResult(status='ok',tool='analyze_quote_pattern',version=cfg['version'],material_revision=revision,metrics=metrics,findings_candidates=[{'patterns':patterns,'items':items}] if patterns else [],exclusions=exclusions,coverage=coverage,evidence_ids=evidence,warnings=['演示阈值不是统计显著性证明；共同定额或公开价需核对来源'])


def analyze_multi_party_quotes(quote_groups: list[dict], revision: int = 0, control_price: Decimal | None = None, control_price_source: str = '') -> ToolResult:
    """Detect 3+ bidder ladder pricing (arithmetic/geometric, incl. maximal subsets) and control-price edge clustering."""
    from itertools import combinations
    from .quote_diagnostics import _norm_field
    _SUMMARY_ROW_RE = re.compile(r'(?:合计|总计|小计|投标总价|总报价)')
    by_lot: dict[str, list[dict]] = {}
    for g in quote_groups:
        lot = str(g.get('lot_id') or '').strip()
        bidder = str(g.get('bidder_id') or '').strip()
        if not lot or not bidder:
            continue
        by_lot.setdefault(lot, []).append(g)

    candidates = []
    evidence = set()
    for lot, docs in by_lot.items():
        # Align rows strictly by (code, spec, unit, normalized_currency, tax_basis) and compute
        # true line totals (unit_price * quantity when price_basis == 'unit_price').
        # Never treat a bare unit_price without quantity as a line total.
        bidder_maps: dict[str, dict[tuple, Decimal]] = {}
        bidder_ev: dict[str, list[str]] = {}
        bidder_complete: dict[str, bool] = {}
        for d in docs:
            b = d['bidder_id']
            rmap = {}
            evs = []
            complete = True
            for r in d.get('rows', []):
                code_s = str(r.get('code', '') or '').strip()
                name_s = str(r.get('name', '') or '').strip()
                spec_s = str(r.get('spec', '') or '').strip()
                # Ignore grand-total / subtotal summary rows so they don't mark a complete BOQ incomplete.
                if not code_s and _SUMMARY_ROW_RE.search(name_s or spec_s):
                    continue
                base_key = tuple(str(r.get(k, '') or '').strip() for k in ('code', 'spec', 'unit'))
                curr = _norm_field('currency', r.get('currency'))
                tax = str(r.get('tax_basis') or '').strip()
                basis = str(r.get('price_basis') or '').strip()
                if not all(base_key) or not curr or not tax or basis not in ('unit_price', 'line_total'):
                    complete = False
                    continue
                try:
                    val = Decimal(str(r.get('amount', '')))
                    if not (val > 0 and val.is_finite()):
                        complete = False
                        continue
                    if basis == 'unit_price':
                        q_raw = str(r.get('quantity') if r.get('quantity') is not None else '').strip()
                        if not q_raw:
                            complete = False
                            continue
                        qty = Decimal(q_raw)
                        if not (qty > 0 and qty.is_finite()):
                            complete = False
                            continue
                        line_val = val * qty
                    else:
                        line_val = val
                except Exception:
                    complete = False
                    continue
                full_key = (*base_key, curr, tax)
                rmap[full_key] = line_val
                if r.get('source'):
                    evs.append(r['source'])
            if rmap:
                bidder_maps[b] = rmap
                bidder_ev[b] = evs
                bidder_complete[b] = complete
        if len(bidder_maps) < 3:
            continue
        common_keys = set.intersection(*(set(m.keys()) for m in bidder_maps.values()))
        if not common_keys:
            continue
        # Ensure all common keys share a single consistent (currency, tax_basis) so mixed regimes never aggregate.
        regimes = {(k[3], k[4]) for k in common_keys}
        if len(regimes) != 1:
            continue
        common_currency, _common_tax = next(iter(regimes))
        totals = sorted(
            [(sum(m[k] for k in common_keys), bidder) for bidder, m in bidder_maps.items()],
            key=lambda x: x[0],
        )
        bidders = [b for _, b in totals]

        def _check_arithmetic(sub_totals, *, max_cv: float):
            s_vals = [float(t) for t, _ in sub_totals]
            diffs = [s_vals[i + 1] - s_vals[i] for i in range(len(s_vals) - 1)]
            if not all(d > 0 for d in diffs):
                return None
            mean_d = sum(diffs) / len(diffs)
            std_d = math.sqrt(sum((d - mean_d) ** 2 for d in diffs) / len(diffs))
            cv_d = std_d / mean_d if mean_d > 0 else 1.0
            if cv_d <= max_cv and mean_d / max(1.0, s_vals[0]) >= 0.005:
                return cv_d, diffs
            return None

        def _check_geometric(sub_totals, *, max_spread: float):
            s_vals = [float(t) for t, _ in sub_totals]
            ratios = [s_vals[i + 1] / s_vals[i] for i in range(len(s_vals) - 1) if s_vals[i] > 0]
            if len(ratios) == len(s_vals) - 1 and all(r > 1.002 for r in ratios) and (max(ratios) - min(ratios)) <= max_spread:
                return ratios
            return None

        # 1) Arithmetic ladder: check full set first; if mixed with clean control bidders (4 <= N <= 12),
        # check maximal subsets >= 3 with strict <=0.5% CV to avoid multiple-testing coincidences.
        arith_matched_sets: list[set[str]] = []
        full_a = _check_arithmetic(totals, max_cv=0.05)
        if full_a is not None:
            cv_d, diffs = full_a
            evs = sorted({e for b in bidders for e in bidder_ev.get(b, [])[:5]})
            candidates.append({
                'kind': 'arithmetic_ladder',
                'rule_id': 'R05',
                'lot_id': lot,
                'subjects': bidders,
                'title': f"{'、'.join(bidders)} 呈等差阶梯报价分布",
                'reason': f"排序后相邻总价差值高度一致（变异系数 CV={cv_d:.4f}，差值={[round(d, 2) for d in diffs]}）",
                'totals': {b: str(t) for t, b in totals},
                'evidence_ids': evs,
            })
            evidence.update(evs)
            arith_matched_sets.append(set(bidders))
        elif 4 <= len(totals) <= 12:
            for k in range(len(totals) - 1, 2, -1):
                for sub in combinations(totals, k):
                    sub_b = [b for _, b in sub]
                    sub_set = set(sub_b)
                    if any(sub_set <= prev for prev in arith_matched_sets):
                        continue
                    res_a = _check_arithmetic(sub, max_cv=0.005)
                    if res_a is not None:
                        cv_d, diffs = res_a
                        evs = sorted({e for b in sub_b for e in bidder_ev.get(b, [])[:5]})
                        candidates.append({
                            'kind': 'arithmetic_ladder',
                            'rule_id': 'R05',
                            'lot_id': lot,
                            'subjects': sub_b,
                            'title': f"{'、'.join(sub_b)} 呈等差阶梯报价分布",
                            'reason': f"在同标段 {len(totals)} 家报价中，该 {len(sub_b)} 家子集排序后相邻总价差值高度一致（变异系数 CV={cv_d:.4f}，差值={[round(d, 2) for d in diffs]}）",
                            'totals': {b: str(t) for t, b in sub},
                            'evidence_ids': evs,
                        })
                        evidence.update(evs)
                        arith_matched_sets.append(sub_set)

        # 2) Geometric ladder: same full-then-strict-maximal-subset strategy.
        geom_matched_sets: list[set[str]] = []
        full_g = _check_geometric(totals, max_spread=0.005)
        if full_g is not None:
            evs = sorted({e for b in bidders for e in bidder_ev.get(b, [])[:5]})
            candidates.append({
                'kind': 'geometric_ladder',
                'rule_id': 'R05',
                'lot_id': lot,
                'subjects': bidders,
                'title': f"{'、'.join(bidders)} 呈等比阶梯报价分布",
                'reason': f"排序后相邻总价比值高度一致（比值={[round(r, 4) for r in full_g]}）",
                'totals': {b: str(t) for t, b in totals},
                'evidence_ids': evs,
            })
            evidence.update(evs)
            geom_matched_sets.append(set(bidders))
        elif 4 <= len(totals) <= 12:
            for k in range(len(totals) - 1, 2, -1):
                for sub in combinations(totals, k):
                    sub_b = [b for _, b in sub]
                    sub_set = set(sub_b)
                    if any(sub_set <= prev for prev in geom_matched_sets):
                        continue
                    res_g = _check_geometric(sub, max_spread=0.002)
                    if res_g is not None:
                        evs = sorted({e for b in sub_b for e in bidder_ev.get(b, [])[:5]})
                        candidates.append({
                            'kind': 'geometric_ladder',
                            'rule_id': 'R05',
                            'lot_id': lot,
                            'subjects': sub_b,
                            'title': f"{'、'.join(sub_b)} 呈等比阶梯报价分布",
                            'reason': f"在同标段 {len(totals)} 家报价中，该 {len(sub_b)} 家子集排序后相邻总价比值高度一致（比值={[round(r, 4) for r in res_g]}）",
                            'totals': {b: str(t) for t, b in sub},
                            'evidence_ids': evs,
                        })
                        evidence.update(evs)
                        geom_matched_sets.append(sub_set)

        # 3) Control-price edge clustering: compare FULL bid totals (never partial common-key subtotals)
        # against whole-project control_price, requiring complete CNY totals for each bidder.
        if control_price and control_price > 0 and common_currency == 'CNY':
            cp = float(control_price)
            full_totals = []
            for b in bidders:
                bmap = bidder_maps[b]
                if not bidder_complete.get(b, False):
                    continue
                if len({(k[3], k[4]) for k in bmap}) != 1:
                    continue
                full_totals.append((sum(bmap.values()), b))
            clustered = [(t, b) for t, b in full_totals if 0.975 * cp <= float(t) <= cp]
            if len(clustered) >= 3:
                c_bidders = [b for _, b in clustered]
                c_evs = sorted({e for b in c_bidders for e in bidder_ev.get(b, [])[:5]} | ({control_price_source} if control_price_source else set()))
                candidates.append({
                    'kind': 'control_price_clustering',
                    'rule_id': 'R05',
                    'lot_id': lot,
                    'subjects': c_bidders,
                    'title': f"{'、'.join(c_bidders)} 报价高度贴边聚拢最高限价",
                    'reason': f"{len(c_bidders)} 家投标人完整报价同时落在最高限价（{cp:.2f}）的 97.5%–100% 区间内",
                    'control_price': str(control_price),
                    'totals': {b: str(t) for t, b in clustered},
                    'evidence_ids': c_evs,
                })
                evidence.update(c_evs)

    return ToolResult(
        status='ok' if candidates or by_lot else 'needs_input',
        tool='analyze_multi_party_quotes',
        material_revision=revision,
        findings_candidates=candidates,
        evidence_ids=sorted(evidence),
        coverage={'lots_checked': len(by_lot)},
        warnings=[],
    )
