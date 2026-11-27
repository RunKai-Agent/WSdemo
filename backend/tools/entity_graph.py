"""Lightweight heterogeneous entity-document graph for multi-point gang correlation and hidden link discovery."""
import re
from collections import defaultdict
from itertools import combinations

from .contracts import ToolResult

_MOBILE_RE = re.compile(r'(?<!\d)(1[3-9]\d{9})(?!\d)')
_EMAIL_RE = re.compile(r'\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b')
_IDCARD_RE = re.compile(r'(?<!\d)([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx])(?!\d)')
_BANK_RE = re.compile(r'(?:开户账号|银行账号|付款账户|收款账号|银行账户)[：:\s]*([0-9][0-9\-\s]{9,28}[0-9])')

_TOOL_DIM = {
    'compare_file_metadata': '数字取证',
    'compare_documents': '文本雷同',
    'detect_text_anomalies': '文本改写/稀有词',
    'analyze_quote_pattern': '报价规律',
    'analyze_multi_party_quotes': '多方阶梯/控价',
    'extract_and_link_entities': '实体关联',
    'screen_deposit_sources': '保证金同源',
    'inspect_company_mentions': '主体错置',
    'entity_graph': '跨文件实体暗线',
}

# Strong objective dimensions that warrant a multi-party cluster even on a single dimension
# when >=3 distinct bidders form a connected component; weak text-only dimensions require
# corroboration from >=2 independent dimensions to avoid amplifying single-dimension noise.
_STRONG_DIMS = frozenset((
    '数字取证',
    '报价规律',
    '多方阶梯/控价',
    '实体关联',
    '保证金同源',
    '主体错置',
    '跨文件实体暗线',
))


def _extract_entities(text: str) -> list[tuple[str, str]]:
    found = []
    for m in _MOBILE_RE.finditer(text):
        found.append(('手机号', m.group(1)))
    for m in _EMAIL_RE.finditer(text):
        found.append(('电子邮箱', m.group(1).lower()))
    for m in _IDCARD_RE.finditer(text):
        found.append(('证件号码', m.group(1).upper()))
    for m in _BANK_RE.finditer(text):
        digits = re.sub(r'[\s\-]+', '', m.group(1))
        if 10 <= len(digits) <= 25:
            found.append(('银行账号', digits))
    return found


def build_entity_graph(docs: list[dict], screen_results: list[dict], revision: int = 0) -> ToolResult:
    """Build bidder <-> entity/signal graph, surface 1-hop/2-hop links and multi-dimension gang clusters."""
    # Exclude entities that appear in tender templates (agency phones/emails/accounts).
    template_entities = set()
    for d in docs:
        if d.get('role') == 'tender_template':
            for blk in d.get('blocks', []):
                template_entities.update(_extract_entities(str(blk.get('text', ''))))

    # Map entity -> list of (bidder, lot, role, file_id, source_id)
    entity_holders: dict[tuple[str, str], list[dict]] = defaultdict(list)
    bidder_lots: dict[str, set[str]] = defaultdict(set)
    for d in docs:
        bidder = d.get('bidder_id')
        lot = d.get('lot_id') or ''
        role = d.get('role')
        if role not in ('bid', 'quote', 'supplement') or not bidder:
            continue
        if lot:
            bidder_lots[bidder].add(lot)
        seen_in_doc = set()
        for blk in d.get('blocks', []):
            text = str(blk.get('text', ''))
            for kind, val in _extract_entities(text):
                ent = (kind, val)
                if ent in template_entities or ent in seen_in_doc:
                    continue
                seen_in_doc.add(ent)
                entity_holders[ent].append({
                    'bidder': bidder,
                    'lot': lot,
                    'role': role,
                    'file_id': d['id'],
                    'source': blk.get('source', ''),
                })

    # Collect edges per lot: (lot, frozenset({b1, b2})) -> list of signal dicts
    pair_signals: dict[tuple[str, frozenset[str]], list[dict]] = defaultdict(list)
    entity_links = []

    for (kind, val), holders in entity_holders.items():
        by_lot = defaultdict(list)
        for h in holders:
            lots = [h['lot']] if h['lot'] else (list(bidder_lots.get(h['bidder'], [])) or ['__default__'])
            for lot in lots:
                by_lot[lot].append(h)
        for lot, lholders in by_lot.items():
            bidders = sorted({h['bidder'] for h in lholders})
            if len(bidders) < 2:
                continue
            evs = list(dict.fromkeys(h['source'] for h in lholders if h.get('source')))
            has_supplement = any(h['role'] == 'supplement' for h in lholders)
            link_kind = 'hidden_bridge_link' if has_supplement else 'shared_entity_link'
            title = f"{'、'.join(bidders)} 共用非模板{kind}（{val}）"
            link = {
                'kind': link_kind,
                'lot_id': '' if lot == '__default__' else lot,
                'entity_kind': kind,
                'entity_value': val,
                'subjects': bidders,
                'title': title,
                'reason': f"在{'跨附件/补充材料' if has_supplement else '不同投标材料'}中检出相同{kind}，已排除招标模板公开联系方式。",
                'evidence_ids': evs,
            }
            entity_links.append(link)
            for a, b in combinations(bidders, 2):
                pair_signals[(lot, frozenset((a, b)))].append({
                    'dimension': _TOOL_DIM['entity_graph'],
                    'tool': 'entity_correlation_graph',
                    'title': title,
                    'evidence_ids': evs,
                })

    # Absorb cross-bidder single-point signals from all screening tools into the correlation graph.
    for group in screen_results:
        tool = group.get('tool', '')
        dim = _TOOL_DIM.get(tool)
        if not dim:
            continue
        for cand in group.get('findings_candidates', []):
            if cand.get('support_only'):
                continue
            subjects = sorted({s for s in (cand.get('subjects') or []) if s})
            if len(subjects) < 2:
                # Try extracting subjects from quote items or file facts if not directly set.
                facts = cand.get('facts') or []
                subjects = sorted({f.get('bidder') for f in facts if f.get('bidder')})
            if len(subjects) < 2:
                continue
            lot = cand.get('lot_id') or next((next(iter(bidder_lots[s])) for s in subjects if bidder_lots.get(s)), '__default__')
            evs = list(dict.fromkeys(cand.get('evidence_ids') or []))
            title = cand.get('title') or cand.get('reason') or (', '.join(cand.get('patterns', [])) if cand.get('patterns') else dim)
            for a, b in combinations(subjects, 2):
                pair_signals[(lot, frozenset((a, b)))].append({
                    'dimension': dim,
                    'tool': tool,
                    'title': str(title)[:160],
                    'evidence_ids': evs,
                })

    # Find connected components (gang clusters) per lot that connect >=2 dimensions or >=3 bidders.
    adj_by_lot: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for (lot, pair), sigs in pair_signals.items():
        if not sigs:
            continue
        a, b = tuple(pair)
        adj_by_lot[lot][a].add(b)
        adj_by_lot[lot][b].add(a)

    gang_clusters = []
    for lot, adj in adj_by_lot.items():
        visited = set()
        for node in sorted(adj):
            if node in visited:
                continue
            comp = []
            stack = [node]
            visited.add(node)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nxt in sorted(adj[cur]):
                    if nxt not in visited:
                        visited.add(nxt)
                        stack.append(nxt)
            comp.sort()
            if len(comp) < 2:
                continue
            comp_sigs = []
            for a, b in combinations(comp, 2):
                comp_sigs.extend(pair_signals.get((lot, frozenset((a, b))), []))
            dims = sorted({s['dimension'] for s in comp_sigs})
            is_cross_dim = len(dims) >= 2
            is_strong_single_dim = len(dims) == 1 and dims[0] in _STRONG_DIMS and len(comp) >= 3
            if is_cross_dim or is_strong_single_dim:
                evs = list(dict.fromkeys(e for s in comp_sigs for e in s.get('evidence_ids', [])))
                title = (
                    f"{'、'.join(comp)} 存在跨 {len(dims)} 个维度的多点风险串联"
                    if is_cross_dim
                    else f"{'、'.join(comp)} 存在多方同维度客观关联（{dims[0]}）"
                )
                gang_clusters.append({
                    'kind': 'gang_cluster',
                    'rule_id': 'R08',
                    'lot_id': '' if lot == '__default__' else lot,
                    'subjects': comp,
                    'dimensions': dims,
                    'signal_count': len(comp_sigs),
                    'signals': [{'dimension': s['dimension'], 'tool': s['tool'], 'title': s['title']} for s in comp_sigs[:15]],
                    'title': title,
                    'reason': f"关联维度：{'、'.join(dims)}（共 {len(comp_sigs)} 条单点信号串联），建议深度调查核查共同来源与正常解释。",
                    'evidence_ids': evs[:40],
                })

    candidates = [*gang_clusters, *entity_links]
    all_evs = sorted({e for c in candidates for e in c.get('evidence_ids', [])})
    return ToolResult(
        status='ok',
        tool='entity_correlation_graph',
        material_revision=revision,
        findings_candidates=candidates,
        metrics={
            'entity_nodes': len(entity_holders),
            'entity_links': len(entity_links),
            'gang_clusters': len(gang_clusters),
        },
        evidence_ids=all_evs,
        coverage={'documents': len(docs), 'tools_ingested': len(screen_results)},
        warnings=[],
    )
