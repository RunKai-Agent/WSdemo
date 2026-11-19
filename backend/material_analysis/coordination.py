"""Locate explicit bid coordination records and bind them to competing submissions."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import re

RULE_ID = 'R08'
TITLE = '疑似投标前报价协调'
QUESTION = '核对双方是否在投标前约定报价或竞争角色，以及正式报价、沟通和费用记录能否相互印证。'
NORMAL = ['招标方统一限价或公开报价依据', '联合体、合法共同服务或仅有内部讨论', '不同标段、历史项目或开标后记录']

DATE = re.compile(r'(?<!\d)(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})日?')
DEADLINE = re.compile(r'(?:投标截止|标截止及开标|开标时间)[^。；\n]{0,14}?' + DATE.pattern)
DIRECT = re.compile(r'陪标|配合投标|不(?:再)?与.{1,30}争取|维持较高报价|不再另作降价|不用另行压价|轮流中标|约定.{0,18}(?:报价|中标|成交)|协调.{0,8}(?:投标价|报价)')
RECORD = re.compile(r'纪要|会议|会摘记|邮件|聊天|通话|往来|消息|沟通|函件|双方约定|双方商定|双方同意|双方确认')
AGREEMENT = re.compile(r'双方(?:约定|商定|同意|确认)|达成一致|维持较高报价并配合投标|(?:承诺|同意).{0,16}(?:陪标|配合投标)')
PRICE = re.compile(r'(?<![\d,.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?(?=\s*(?:元|人民币|[；;。\n]|$))')
PROPOSED = re.compile(r'拟报|暂定|报价.{0,8}(?:定为|安排|按)|(?:方案|报价).{0,12}(?:压价|降价)')
TOTAL = re.compile(r'投标总(?:报价|价)|标总价|报价总(?:金额|额|价)|报价合计|含税总价')
FEE = re.compile(r'(?:如|若)([^，。]{2,45}?)(?:获得|取得|中标|成交)[^，。]{0,30}[，,]([^，。]{2,45}?)(?:本次|的)?(?:配合投标|协调支出|配合费用)[^。]{0,80}(?:结算|支付)')
CONTRARY = re.compile(r'未达成(?:报价)?(?:协议|一致)|拒绝.{0,12}(?:报价|陪标|配合)|(?:不会|从未|不得|严禁|未曾).{0,8}(?:陪标|协调报价|商定报价)|禁止.{0,12}(?:陪标|串标|协调报价)|统一(?:最高限价|报价要求|发布)|(?:案例|示例|培训材料|情景演练)[：:]|历史项目|(?:联合体协议|共同投标协议)')
PUBLIC_TERMS = re.compile(r'(?:接受|允许|禁止)联合体|(?:统一|最高)限价|(?:统一|固定)报价|依法.{0,8}(?:联合体|共同投标)')
OPENING = re.compile(r'开标记录|开标结果|中标公示|结算|履约')
PROJECT_CODE = re.compile(r'(?:项目编号|招标编号)[：:\s]*([A-Za-z0-9][A-Za-z0-9_-]{3,})')
LOT = re.compile(r'标段(?:编号|号)?[：:\s]*([A-Za-z0-9][A-Za-z0-9_-]{0,20})')


def day(match):
    if match:
        try:
            return date(*map(int, match.groups()))
        except ValueError:
            pass
    return None


def clean(text):
    return re.sub(r'\s+', '', text)


def amounts(text):
    return {Decimal(m[0].replace(',', '')) for m in PRICE.finditer(text)}


def sections(rows):
    """Split page text at dated record headings, preserving every literal source."""
    pages = defaultdict(list)
    for doc in rows:
        pages[doc.get('page')].append(doc)
    for page in pages.values():
        blocks = []
        for row in page:
            text = row['text'].strip()
            if DATE.match(text) or not blocks:
                blocks.append([])
            blocks[-1].append(row)
        yield page, blocks


def find_candidates(docs, scope=None, check=lambda: None):
    """Bound work to indexed text, and return one candidate per pair and scope."""
    scope = scope or {}
    bids = defaultdict(list)
    attachments = defaultdict(list)
    tender = defaultdict(list)
    for doc in docs:
        if doc.get('quality'):
            continue
        if doc['role'] in ('bid', 'quote') and doc.get('bidder'):
            bids[doc['file_id']].append(doc)
        elif doc['role']=='tender_template':
            tender[doc['file_id']].append(doc)
        elif doc['role'] in ('supplement', 'unconfirmed'):
            attachments[doc['file_id']].append(doc)

    # File-level text may have the project/lot on the cover and price on a later page.
    profiles = defaultdict(list)
    for rows in bids.values():
        head = rows[:45]
        names = {clean(r['text']): r for r in head
                 if 8 <= len(clean(r['text'])) <= 65 and r['text'].rstrip().endswith(('工程', '项目', '采购'))}
        codes = {m[1].upper(): r for r in head for m in PROJECT_CODE.finditer(r['text'])}
        deadlines = [(d, r) for r in head if (d := day(DEADLINE.search(r['text'])))]
        totals = {}
        for row in rows:
            label = TOTAL.search(row['text'])
            if label:
                value = PRICE.search(re.split(r'[；;。]', row['text'][label.end():], maxsplit=1)[0])
                if value:
                    totals.setdefault(Decimal(value[0].replace(',', '')), row)
        first = rows[0]
        lot = first.get('lot') or ((scope.get('lot_id') or '__whole_project__') if scope.get('mode') == 'single' else '')
        profiles[first['bidder']].append((first, lot, names, codes, deadlines, totals))

    tender_context = []
    for rows in tender.values():
        cover = rows[:45]
        identifiers = {m[1].upper() for row in cover for m in PROJECT_CODE.finditer(row['text'])}
        titles = {clean(row['text']) for row in cover}
        terms = [row for row in rows if PUBLIC_TERMS.search(clean(row['text']))]
        if terms:
            tender_context.append((identifiers, titles, terms))

    findings = {}
    for rows in attachments.values():
        check()
        if not any(DIRECT.search(r['text']) for r in rows):
            continue
        for page, blocks in sections(rows):
            page_text = '\n'.join(r['text'] for r in page)
            page_codes = {m[1].upper() for m in PROJECT_CODE.finditer(page_text)}
            for block_index, block in enumerate(blocks):
                text = '\n'.join(r['text'] for r in block)
                compact = clean(text)
                if not DIRECT.search(compact) or not RECORD.search(compact) or CONTRARY.search(compact):
                    continue
                if OPENING.search(block[0]['text']) and not RECORD.search(block[0]['text']):
                    continue
                subjects = tuple(sorted(name for name in profiles if clean(name) in compact))
                if len(subjects) != 2:
                    continue
                left, right = subjects
                together = [(a, b) for a in profiles[left] for b in profiles[right]
                            if (not a[3] or not b[3] or a[3].keys() & b[3].keys())
                            and (not a[1] or not b[1] or a[1] == b[1])]
                if not together:
                    continue
                nearby_quotes = []
                for other in blocks[max(0, block_index-1):block_index+2]:
                    when = day(DATE.match(other[0]['text'].strip()))
                    related_text = clean(''.join(r['text'] for r in other))
                    if (when and PROPOSED.search(related_text) and DIRECT.search(related_text)
                            and not CONTRARY.search(related_text) and not OPENING.search(other[0]['text'])
                            and not any(clean(name) in related_text for name in profiles.keys()-set(subjects))):
                        nearby_quotes.append((when, other))
                event_date = day(DATE.match(block[0]['text'].strip()))
                if not event_date:
                    event_date = day(DATE.search(block[0]['text']))
                for a, b in together:
                    known_lots = {p[1] for name in subjects for p in profiles[name] if p[1]}
                    explicit_lots = {m[1].upper() for m in LOT.finditer(text)} | {str(r['lot']).upper() for r in block if r.get('lot')}
                    lot = a[1] if a[1] and a[1] == b[1] else ''
                    if explicit_lots and lot and explicit_lots != {lot.upper()}:
                        continue
                    common_codes = a[3].keys() & b[3].keys()
                    if page_codes and common_codes and not page_codes & common_codes:
                        continue
                    common_names = a[2].keys() & b[2].keys()
                    project = next((r for r in page if
                                    (clean(r['text']) in common_names or
                                     any(m[1].upper() in common_codes for m in PROJECT_CODE.finditer(r['text'])))), None)
                    deadlines = {d for d, _ in a[4]} & {d for d, _ in b[4]}
                    cutoff = next(iter(deadlines)) if len(deadlines) == 1 else None
                    if event_date and cutoff and event_date > cutoff:
                        continue
                    before = bool(event_date and cutoff and event_date < cutoff)
                    if not (event_date and cutoff):
                        before = bool(re.search(r'(?:投标|报价提交|开标)(?:截止)?前(?:的|已|双方|沟通|会议|邮件|约定|协商|，|：)', text))
                    exact = []
                    matching_amounts = []
                    for when, proposal in nearby_quotes:
                        if not cutoff or when >= cutoff:
                            continue
                        price_rows = {value: row for row in proposal if PROPOSED.search(clean(row['text']))
                                      for value in amounts(row['text'])}
                        shared = [set(p[5]) & price_rows.keys() for p in (a, b)]
                        if all(len(values) == 1 for values in shared) and shared[0] != shared[1]:
                            matching_amounts = [next(iter(values)) for values in shared]
                            exact = [(p[5][value], price_rows[value]) for p, value in zip((a, b), matching_amounts)]
                            exact.append((proposal[0], next(r for r in proposal if DIRECT.search(clean(r['text']))
                                                           or PROPOSED.search(clean(r['text'])))))
                            break
                    matched = bool(exact)
                    unique_scope = bool(lot and (explicit_lots or len(known_lots) == 1))
                    corroborated_scope = bool(unique_scope and (project or explicit_lots))
                    established = bool(corroborated_scope and before and
                                       (AGREEMENT.search(compact) or matched))
                    refs = [r['ref'] for r in block[:1]]
                    refs.extend(r['ref'] for r in block if any(clean(n) in clean(r['text']) for n in subjects)
                                or DIRECT.search(clean(r['text'])) or AGREEMENT.search(clean(r['text'])))
                    refs.extend((a[0]['ref'], b[0]['ref']))
                    if project:
                        refs.append(project['ref'])
                    if cutoff:
                        refs.extend(r['ref'] for d, r in [*a[4], *b[4]] if d == cutoff)
                    if matched:
                        refs.extend(r['ref'] for sources in exact for r in sources)
                    # Fees are optional corroboration. Link only the same named pair or the two
                    # unambiguous short names already occurring in their registered names.
                    fee = None
                    for row in page:
                        m = FEE.search(clean(row['text']))
                        if not m:
                            continue
                        aliases = [{name for name in profiles if alias in clean(name)}
                                   for alias in m.groups()]
                        if len(set.union(*aliases)) == 2 and all(len(group) == 1 for group in aliases):
                            if set.union(*aliases) == set(subjects):
                                fee = row
                                break
                    receipt_note = None
                    if fee:
                        refs.append(fee['ref'])
                        fee_record = next(other for other in blocks if fee in other)
                        receipt_note = next((r for r in fee_record if re.search(r'(?:不包含|未附|未见|未提供).{0,10}(?:付款回单|付款凭证|付款凭据)', r['text'])), None)
                        if receipt_note:
                            refs.append(receipt_note['ref'])
                    relevant_terms = {}
                    for identifiers, titles, terms in tender_context:
                        if not (common_codes & identifiers or common_names & titles):
                            continue
                        for row in terms:
                            if not row.get('lot') or not lot or row['lot']==lot:
                                relevant_terms.setdefault(PUBLIC_TERMS.search(clean(row['text']))[0], row['ref'])
                    refs.extend(list(relevant_terms.values())[:3])
                    missing = []
                    if not corroborated_scope:
                        missing.append('确认往来记录对应的项目和竞争标段。')
                    if not before:
                        missing.append('补充能确认沟通发生在投标截止前的日期或原始记录。')
                    if not (AGREEMENT.search(compact) or matched):
                        missing.append('补充双方达成报价安排的往来，或与计划报价吻合的正式报价。')
                    reason = '、'.join(subjects) + '的往来记录涉及报价或竞争角色安排。'
                    if established:
                        lot_display = lot if lot != '__whole_project__' else '单标段'
                        reason = f'往来记录载明{"、".join(subjects)}在投标截止前沟通安排报价或竞争角色（{lot_display}）。'
                        if '维持较高报价' in compact and re.search(r'争取(?:成交|中标)', compact):
                            reason += '记录载有一方维持较高报价、另一方争取成交的安排。'
                        if matched:
                            price_detail = '、'.join(f'{name}{value:,.2f}元' for name, value in zip(subjects, matching_amounts))
                            reason += f'两家的拟报价分别与正式投标总价吻合（{price_detail}）。'
                        if fee:
                            fee_amounts = amounts(fee['text'])
                            fee_detail = f'（{next(iter(fee_amounts)):,.2f}元）' if len(fee_amounts) == 1 else ''
                            payment_note = '归档说明载明未附付款凭证' if receipt_note else '付款情况尚未核实'
                            reason += f'同组记录载有与取得合同挂钩的配合费用安排{fee_detail}，{payment_note}。'
                    signature = (subjects, lot)
                    rank = (established, matched, bool(fee), bool(before))
                    candidate = {'subjects': list(subjects), 'lot_id': '' if lot == '__whole_project__' else lot,
                                 'evidence_ids': list(dict.fromkeys(refs)), 'established': established,
                                 'reason': reason, 'missing': missing, 'rank': rank}
                    if signature not in findings or rank > findings[signature]['rank']:
                        findings[signature] = candidate
    return list(findings.values())
