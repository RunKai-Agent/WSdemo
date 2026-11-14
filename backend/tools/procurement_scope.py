"""Only explicit tender labels select a regime; absence never selects a law."""
import re
REGIMES={'工程招投标':'engineering','政府采购货物和服务':'government_goods_services','政府采购货物服务':'government_goods_services'}
def detect(documents):
 values=[];methods=[]
 for document in documents:
  if document.get('role')!='tender_template':continue
  for block in document.get('blocks',[]):
   text=block.get('text','')
   for label,value in re.findall(r'(适用制度|项目类型|采购方式|招标方式)\s*[:：]\s*([^\n；;，,]+)',text):
    value=value.strip()
    if label in ('适用制度','项目类型') and value in REGIMES:values.append((REGIMES[value],block['source']))
    if label in ('采购方式','招标方式') and value in ('公开招标','邀请招标'):methods.append((value,block['source']))
 regimes={v for v,_ in values};modes={v for v,_ in methods}
 return {'regime':next(iter(regimes)) if len(regimes)==1 else 'conflict' if regimes else 'unknown','method':next(iter(modes)) if len(modes)==1 else 'conflict' if modes else 'unknown','evidence_ids':sorted({e for _,e in values+methods}),'origin':'explicit_tender_labels' if values or methods else 'unknown','legal_finding':False}
