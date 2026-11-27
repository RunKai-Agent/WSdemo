"""Advanced local text forensics: SimHash paraphrase detection and rare-term TF-IDF co-occurrence."""
import hashlib
import math
import re
from collections import Counter
from itertools import combinations

from .contracts import ToolResult

_CLEAN_RE = re.compile(r'[^\u4e00-\u9fffA-Za-z0-9]+')
_RARE_CODE_RE = re.compile(r'[A-Za-z]{1,6}[\u4e00-\u9fff]?\d+[A-Za-z0-9\-_./]*|[A-Za-z]{1,6}[-_][A-Za-z0-9\-_.]{2,}|\d{2,}[-_][A-Za-z0-9]{2,}')
_CJK_PHRASE_RE = re.compile(r'[\u4e00-\u9fff]{4,10}')
_COMMON_BOILERPLATE = frozenset((
    '投标人名称', '投标单位名称', '法定代表人', '授权委托人', '委托代理人',
    '统一社会信用代码', '营业执照复印件', '谈判采购文件', '竞争性磋商文件',
    '本项目不接受联合体', '满足采购需求', '符合国家标准', '中华人民共和国',
))

# Nationwide statutory certificate / public-declaration boilerplate printed on
# business licenses, qualification permits, ISO certificates, credit queries, etc.
# Subtracted at 3-gram level (never drops whole proposal paragraphs that merely mention a license).
_STATUTORY_BOILERPLATE_PHRASES = (
    '除依法须经批准的项目外凭营业执照依法自主开展经营活动',
    '依法须经批准的项目经相关部门批准后方可开展经营活动具体经营项目以相关部门批准文件或许可证件为准',
    '不得从事国家和本市产业政策禁止和限制类项目的经营活动',
    '不得从事国家和本地区产业政策禁止和限制类项目的经营活动',
    '市场主体应当于每年1月1日至6月30日通过国家企业信用信息公示系统报送公示年度报告',
    '企业应当于每年1月1日至6月30日通过国家企业信用信息公示系统报送公示年度报告',
    '国家企业信用信息公示系统网址',
    '统一社会信用代码登记机关市场监督管理局',
    '本证书有效期自发证之日起',
    '质量管理体系符合标准环境管理体系符合标准职业健康安全管理体系符合标准',
    '通过信用中国网站和中国政府采购网查询未被列入失信被执行人重大税收违法失信主体政府采购严重违法失信行为记录名单',
    '未被列入失信被执行人重大税收违法案件当事人名单政府采购严重违法失信行为记录名单',
    '本企业郑重声明根据政府采购促进中小企业发展管理办法的规定',
    '开户许可证基本存款账户编号中国人民银行核准',
    '建筑业企业资质证书安全生产许可证有效期',
)


def _norm(text: str) -> str:
    return _CLEAN_RE.sub('', str(text or '')).lower()


def _char_ngrams(norm_text: str, n: int = 3) -> list[str]:
    if len(norm_text) < n:
        return [norm_text] if norm_text else []
    return [norm_text[i:i + n] for i in range(len(norm_text) - n + 1)]


_STATUTORY_GRAMS = frozenset(
    g for phrase in _STATUTORY_BOILERPLATE_PHRASES for g in _char_ngrams(_norm(phrase), 3)
)


def simhash64(text: str) -> int:
    """Deterministic 64-bit SimHash over character 3-grams."""
    norm = _norm(text)
    grams = _char_ngrams(norm, 3)
    if not grams:
        return 0
    weights = Counter(grams)
    acc = [0] * 64
    for gram, w in weights.items():
        h = int.from_bytes(hashlib.blake2b(gram.encode('utf-8'), digest_size=8).digest(), 'little')
        for bit in range(64):
            acc[bit] += w if (h >> bit) & 1 else -w
    result = 0
    for bit in range(64):
        if acc[bit] > 0:
            result |= (1 << bit)
    return result


def hamming64(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _extract_rare_tokens(text: str) -> set[str]:
    tokens = set()
    for m in _RARE_CODE_RE.finditer(text):
        tok = m.group(0).strip('.-_')
        if len(tok) >= 5 and not tok.isdigit():
            tokens.add(tok)
    # Also capture distinctive parenthesized / quoted anomaly phrases (often typos or specific custom models).
    for m in re.finditer(r'[（(《“]([^）)》”]{4,16})[）)》”]', text):
        val = _norm(m.group(1))
        if len(val) >= 4 and val not in _COMMON_BOILERPLATE:
            tokens.add(val)
    return tokens


def detect_paraphrase_and_rare_terms(bids: list[dict], templates: list[dict] = (), revision: int = 0) -> ToolResult:
    """Detect paraphrased passages (SimHash) and shared rare/typo terms across bidders in the same lot."""
    template_norms = set()
    template_grams = set()
    template_tokens = set()
    for blk in templates:
        t = str(blk.get('text', ''))
        nt = _norm(t)
        if len(nt) >= 12:
            template_norms.add(nt)
            template_grams.update(_char_ngrams(nt, 3))
        template_tokens.update(_extract_rare_tokens(t))

    # Build per-bidder filtered passage list and rare-token index.
    passages_by_doc = {}
    doc_tokens = {}
    token_bidder_df = Counter()
    for doc in bids:
        bidder = doc.get('bidder_id')
        if not bidder:
            continue
        p_list = []
        t_map = {}
        for blk in doc.get('blocks', []):
            loc = blk.get('location') or {}
            lay = blk.get('layout') or {}
            if loc.get('role') in ('header', 'footer') or lay.get('role') in ('header', 'footer'):
                continue
            text = str(blk.get('text', '')).strip()
            nt = _norm(text)
            if not nt or nt in template_norms:
                continue
            if len(nt) >= 30:
                non_tpl = set(_char_ngrams(nt, 3)) - template_grams - _STATUTORY_GRAMS
                if len(non_tpl) >= 15:
                    p_list.append({
                        'text': text,
                        'norm': nt,
                        'grams': non_tpl,
                        'sig_grams': sorted(non_tpl)[:16],
                        'simhash': simhash64(nt),
                        'source': blk.get('source', ''),
                    })
            for tok in _extract_rare_tokens(text):
                if tok not in template_tokens and tok not in t_map:
                    t_map[tok] = blk.get('source', '')
        passages_by_doc[doc['id']] = p_list
        doc_tokens[doc['id']] = t_map
        for tok in t_map:
            token_bidder_df[tok] += 1

    distinct_bidders = len({d.get('bidder_id') for d in bids if d.get('bidder_id')})
    max_rare_df = max(2, math.ceil(distinct_bidders * 0.5)) if distinct_bidders >= 3 else 2

    candidates = []
    seen_pairs = set()
    for a, b in combinations(bids, 2):
        if not a.get('bidder_id') or not b.get('bidder_id') or a['bidder_id'] == b['bidder_id']:
            continue
        if not a.get('lot_id') or a.get('lot_id') != b.get('lot_id'):
            continue

        # 1) Inverted-index + SimHash paraphrase matching (sub-linear instead of O(N^2)).
        pa, pb = passages_by_doc.get(a['id'], []), passages_by_doc.get(b['id'], [])
        pb_buckets: dict[str, list[int]] = {}
        for idx_b, xb in enumerate(pb):
            for g in xb['sig_grams']:
                pb_buckets.setdefault(g, []).append(idx_b)
        paraphrase_hits = []
        for xa in pa:
            cand_indices = set()
            for g in xa['sig_grams']:
                bucket = pb_buckets.get(g)
                if bucket and len(bucket) <= 64:
                    cand_indices.update(bucket)
            for idx_b in cand_indices:
                xb = pb[idx_b]
                if xa['norm'] == xb['norm']:
                    continue  # exact match is already handled by compare_documents
                dist = hamming64(xa['simhash'], xb['simhash'])
                if dist > 16:
                    continue
                ga = xa['grams']
                gb = xb['grams']
                inter = len(ga & gb)
                union = len(ga | gb)
                jacc = inter / union if union else 0.0
                if inter >= 15 and jacc >= 0.45:
                    paraphrase_hits.append((jacc, dist, xa, xb))
        paraphrase_hits.sort(key=lambda item: (-item[0], item[1]))
        for jacc, dist, xa, xb in paraphrase_hits[:5]:
            key = ('paraphrase', tuple(sorted((xa['source'], xb['source']))))
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            candidates.append({
                'kind': 'paraphrase_match',
                'rule_id': 'R04',
                'lot_id': a['lot_id'],
                'subjects': [a['bidder_id'], b['bidder_id']],
                'title': f"{a['bidder_id']}、{b['bidder_id']} 存在高度近似改写段落",
                'reason': f"SimHash 汉明距离 {dist}，3-gram 重合度 {jacc:.2f}（非字面完全一致，排除模板后仍高度相似）",
                'hamming_distance': dist,
                'jaccard': round(jacc, 4),
                'a_excerpt': xa['text'][:300],
                'b_excerpt': xb['text'][:300],
                'evidence_ids': [e for e in (xa['source'], xb['source']) if e],
            })

        # 2) Rare-term / non-standard code / typo co-occurrence.
        ta, tb = doc_tokens.get(a['id'], {}), doc_tokens.get(b['id'], {})
        shared_rare = sorted(tok for tok in (set(ta) & set(tb)) if token_bidder_df[tok] <= max_rare_df)
        if len(shared_rare) >= 3:
            ev_ids = list(dict.fromkeys([*(ta[tok] for tok in shared_rare[:6] if ta[tok]), *(tb[tok] for tok in shared_rare[:6] if tb[tok])]))
            candidates.append({
                'kind': 'rare_term_cooccurrence',
                'rule_id': 'R04',
                'lot_id': a['lot_id'],
                'subjects': [a['bidder_id'], b['bidder_id']],
                'title': f"{a['bidder_id']}、{b['bidder_id']} 共现 {len(shared_rare)} 处非模板稀有特征词/异常编号",
                'reason': '共现稀有特征：' + '、'.join(shared_rare[:8]),
                'shared_rare_terms': shared_rare[:12],
                'evidence_ids': ev_ids,
            })

    all_ev = sorted({e for c in candidates for e in c.get('evidence_ids', [])})
    return ToolResult(
        status='ok',
        tool='detect_text_anomalies',
        material_revision=revision,
        findings_candidates=candidates,
        evidence_ids=all_ev,
        coverage={'bid_files': len(bids), 'template_blocks': len(templates)},
        warnings=[],
    )
