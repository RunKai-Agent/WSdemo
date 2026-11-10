"""Extract explicitly labeled identifiers; never merge people on name alone."""
import re
from itertools import combinations
from .contracts import ToolResult

PATTERNS={
 '项目负责人':re.compile(r'(?:项目负责人|项目经理)\s*[:：]\s*([\u4e00-\u9fff·]{2,8})'),
 '联系电话':re.compile(r'(?:联系电话|联系人电话)\s*[:：]\s*((?:\+?86[- ]?)?1[3-9]\d{9}|400[- ]?\d{3}[- ]?\d{4}|0\d{2,3}[- ]?\d{7,8})'),
 '统一社会信用代码':re.compile(r'(?:统一社会信用代码)\s*[:：]\s*([0-9A-HJ-NPQRTUWXY]{18})',re.I),
 '邮箱':re.compile(r'(?:电子邮箱|联系邮箱|邮箱)\s*[:：]\s*([\w.+-]+@[\w.-]+\.[A-Za-z]{2,})',re.I),
}

def extract_links(documents,revision=0):
 if any(not d.get('bidder_id') for d in documents):return ToolResult(status='needs_input',tool='extract_and_link_entities',warnings=['材料缺少明确的投标人绑定'])
 if any(not d.get('blocks') for d in documents):return ToolResult(status='needs_input',tool='extract_and_link_entities',material_revision=revision,warnings=['投标材料缺少可用的结构化文本，请先解析'])
 entities=[];exclusions=[]
 for d in documents:
  for block in d.get('blocks',[]):
   text=block.get('text','')
   for kind,pattern in PATTERNS.items():
    for match in pattern.finditer(text):
     value=match.group(1).lower().replace(' ','').replace('-','')
     item={'kind':kind,'value':value,'bidder_id':d['bidder_id'],'source':block['source'],'span':[match.start(1),match.end(1)]}
     if kind=='联系电话' and (value.startswith('400') or len(set(value))<=2):exclusions.append({'item':item,'reason':'公共客服或占位号码'});continue
     entities.append(item)
 links=[]
 for a,b in combinations(entities,2):
  if a['bidder_id']!=b['bidder_id'] and a['kind']==b['kind'] and a['value']==b['value']:
   links.append({'kind':a['kind'],'value':a['value'],'subjects':[a['bidder_id'],b['bidder_id']],'sources':[a['source'],b['source']],'interpretation':'同名候选，身份待核验' if a['kind']=='项目负责人' else ('登记标识一致，需核验主体' if a['kind']=='统一社会信用代码' else '联系方式一致，不能推断控制关系')})
 return ToolResult(status='ok',tool='extract_and_link_entities',material_revision=revision,metrics={'entities':entities,'links':links},findings_candidates=links,exclusions=exclusions,coverage={'documents':len(documents)},warnings=['同名人员没有合并，联系方式一致不等于控制关系'])
