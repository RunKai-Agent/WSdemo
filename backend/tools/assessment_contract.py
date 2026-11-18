"""Business snapshot contract, deliberately independent from raw tool counts."""
import hashlib,json
VERSION='business-assessment-v3-metadata-support'
RULES={
 'R01':('编制或办理主体重合',['身份','本次授权或实际办理行为','竞争范围']),
 'R02':('管理人员重合',['身份','拟派岗位','投标归属','标段']),
 'R03':('文件主体错置',['关键主体字段','字段归属','合法引用反证']),
 'R04':('自主方案异常一致',['自主内容','特殊事实','共同来源反证']),
 'R05':('报价异常规律',['对齐清单','自主价格','口径','正常计价反证']),
 'R06':('保证金付款来源重合',['付款账户','资金方向','付款性质','项目']),
 'R07':('历史行为异常模式',['可比交易','历史覆盖','持续模式','独立事实','正常业务解释'])}
TOOL_RULE={'screen_bid_handlers':'R01','screen_management_members':'R02','inspect_mixed_documents':'R03','compare_documents':'R04','analyze_quote_pattern':'R05','screen_history':'R07','screen_participation':'R07','screen_deposit_sources':'R06'}

def digest(value):
 return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:24]

def references(candidate):
 ids={candidate[k] for k in ('left','right','source') if isinstance(candidate.get(k),str)}
 ids.update(x for k in ('sources','evidence_ids') for x in candidate.get(k,[]) if isinstance(x,str))
 for row in candidate.get('items',[]):
  ids.update(row[k] for k in ('a_source','b_source') if isinstance(row.get(k),str))
  ids.update(v for k in ('a_field_sources','b_field_sources') for v in row.get(k,{}).values() if isinstance(v,str))
 return sorted(ids)

def observations(snapshot):
 values=[]
 for group in snapshot.get('results',[]):
  rule=TOOL_RULE.get(group['tool'])
  for candidate in group.get('findings_candidates',[]):
   refs=references(candidate)
   parties=group.get('contract',{}).get('parties',[])
   subjects=sorted(set(candidate.get('subjects') or [candidate[k] for k in ('owner_bidder_id','mentioned_bidder_id','subject') if candidate.get(k)] or [p['bidder'] for p in parties if p.get('bidder')]))
   lots={p['lot_id'] for p in parties if p.get('lot_id')}
   lot=candidate.get('lot_id') or (next(iter(lots)) if len(lots)==1 else group.get('inputs',{}).get('scope',{}).get('lot_id',''))
   oid=digest([snapshot['case_id'],group['tool'],group.get('inputs'),candidate])
   values.append({'id':oid,'rule_id':rule,'tool':group['tool'],'case_id':snapshot['case_id'],
    'material_revision':snapshot['material_revision'],'rule_version':VERSION,'candidate':candidate,
    'subjects':subjects,'lot_id':lot,'evidence_ids':refs,'status':'supporting_information' if candidate.get('support_only') else 'needs_investigation','requirements':RULES[rule][1] if rule else ['实际主体与行为依据']})
  for excluded in group.get('exclusions',[]):
   refs=references(excluded)+[excluded[k] for k in ('document','template') if isinstance(excluded.get(k),str)]
   values.append({'id':digest([snapshot['case_id'],group['tool'],'exclusion',excluded]),'rule_id':rule,'tool':group['tool'],'case_id':snapshot['case_id'],'material_revision':snapshot['material_revision'],'rule_version':VERSION,'candidate':excluded,'evidence_ids':sorted(set(refs)),'status':'explained' if excluded.get('document') and excluded.get('template') else 'excluded_from_calculation','reason':excluded.get('reason') or excluded.get('interpretation') or '可追溯的模板或计算排除记录','requirements':[]})
 return values
