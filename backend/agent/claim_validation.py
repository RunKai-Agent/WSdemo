"""Content and ownership gates for generated factual claims."""
import json,re
from backend.db import db
from backend.tools.redaction import redact_identifiers

def source_text(case_id,eid):
 from backend.agent.graph import verify_id
 if not verify_id(case_id,eid,{}):raise ValueError('invalid_evidence_reference')
 with db() as c:r=c.execute('SELECT excerpt FROM evidence_records WHERE case_id=? AND id=?',(case_id,eid)).fetchone()
 if r:return redact_identifiers(r['excerpt'])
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
