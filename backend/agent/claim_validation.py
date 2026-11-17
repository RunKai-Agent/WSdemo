"""Content and ownership gates for generated factual claims."""
import json,re
from backend.db import db
from backend.tools.redaction import redact_identifiers

def source_text(case_id,eid):
 if eid.startswith('material:'):
  from backend.material_analysis.store import text
  return text(case_id,eid)
 from backend.agent.graph import verify_id
 if not verify_id(case_id,eid,{}):raise ValueError('invalid_evidence_reference')
 with db() as c:r=c.execute('SELECT excerpt FROM evidence_records WHERE case_id=? AND id=?',(case_id,eid)).fetchone()
 if r:return redact_identifiers(r['excerpt'])
 if eid.startswith('screen:'):
  from backend.tools.calculation_sources import read
  value=read(case_id,eid);data=value['data']
  labels={'matched_count':'匹配明细','valid_count':'有效明细','excluded_entries':'排除明细','ratio_median':'报价比值中位数','ratio_share':'固定比值占比','difference_median':'价差中位数','difference_share':'固定价差占比','repeat_share':'相同报价占比','exclusion_counts':'排除原因','reason_counts':'原因代码'}
  lines=['核查工具：'+data['tool'],'核查状态：'+data['status'],'材料版本：'+str(data['material_revision']),'待核查线索数量：'+str(data['active_clue_count']),'一般重复数量：'+str(data['general_count'])]
  lines.extend(labels.get(k,k)+'：'+(json.dumps(v,ensure_ascii=False) if isinstance(v,dict) else str(v)) for k,v in data['metrics'].items())
  return redact_identifiers('\n'.join(lines))
 if eid.startswith('annotation:'):
  from backend.tools.annotation_sources import read
  return redact_identifiers(json.dumps(read(case_id,eid),ensure_ascii=False))
 from backend.tools.business_screen import read_business_source
 from backend.tools.file_metadata import read_metadata_source
 from backend.api.s8_platform import read_s8_platform_source
 value=read_business_source(case_id,eid) or read_metadata_source(case_id,eid) or read_s8_platform_source(case_id,eid)
 return redact_identifiers(json.dumps(value,ensure_ascii=False))

def validate_claim(case_id,claim,assessment):
 texts=[source_text(case_id,eid) for eid in claim['evidence_ids']];joined='\n'.join(texts)
 # A shared ID is insufficient: dates, amounts, roles and quoted assertions
 # must occur in the actual sources. Strong identity claims need verified facts.
 for token in re.findall(r'\d+(?:\.\d+)?|项目经理|技术负责人|授权代理人|委托代理人',claim['text']):
  if token not in joined:raise ValueError('unsupported_claim_content')
 for quote in re.findall(r'[“「]([^”」]{3,})[”」]',claim['text']):
  if quote not in joined:raise ValueError('unsupported_claim_content')
 strong=any(x in claim['text'] for x in ('同一人员','同一人','身份一致','同一付款','共同编制','特殊错误','轮流中标'))
 if strong:
  issues=assessment.get('issues',[])
  if not any(set(i['evidence_ids'])<=set(claim['evidence_ids']) for i in issues):
   facts=claim.get('facts',[])
   if not facts or any(not isinstance(f,dict) or f.get('evidence_id') not in claim['evidence_ids'] or not f.get('quote') or f['quote'] not in source_text(case_id,f['evidence_id']) for f in facts):raise ValueError('unsupported_claim_content')
 return texts
