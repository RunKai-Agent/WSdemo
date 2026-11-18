"""Extract explicitly labeled identifiers; never merge people on name alone."""
import re
from itertools import combinations
from .contracts import ToolResult

PATTERNS={
 '办公地址':re.compile(r'(?:办公地址|通讯地址)\s*[:：]\s*([^\n\r；;]{4,100})'),
 '联系人':re.compile(r'(?:联系人|联系人员)\s*[:：]\s*([\u4e00-\u9fff·]{2,8})(?![\u4e00-\u9fff·])'),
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
  from .labelled_fields import field_blocks
  for block in field_blocks(d.get('blocks',[])):
   text=block.get('text','')
   for kind,pattern in PATTERNS.items():
    for match in pattern.finditer(text):
     value=match.group(1).lower().replace(' ','').replace('-','')
     item={'kind':kind,'value':value,'bidder_id':d['bidder_id'],'source':block['source'],'additional_sources':block.get('_label_sources',[]),'span':[match.start(1)-block.get('_label_prefix',0),match.end(1)-block.get('_label_prefix',0)],'quality_flags':block.get('location',{}).get('quality_flags',[])}
     if kind=='联系电话' and (value.startswith('400') or len(set(value))<=2):exclusions.append({'item':item,'reason':'公共客服或占位号码'});continue
     entities.append(item)
 links=[]
 # Compare only equal fields across owners; avoid all-pairs work on full files.
 groups={}
 for item in entities:groups.setdefault((item['kind'],item['value']),{}).setdefault(item['bidder_id'],{}).setdefault(item['source'],item)
 pairs=((a,b) for owners in groups.values() for left,right in combinations(owners.values(),2) for a in left.values() for b in right.values())
 for a,b in pairs:
  if a['bidder_id']!=b['bidder_id'] and a['kind']==b['kind'] and a['value']==b['value']:
   links.append({'kind':a['kind'],'value':a['value'],'subjects':[a['bidder_id'],b['bidder_id']],'sources':list(dict.fromkeys([a['source'],b['source']]+a.get('additional_sources',[])+b.get('additional_sources',[]))),'quality_flags':sorted(set(a['quality_flags']+b['quality_flags'])),'interpretation':'同名候选，身份待核验' if a['kind'] in ('项目负责人','联系人') else ('登记标识一致，需核验主体' if a['kind']=='统一社会信用代码' else ('办公地址一致，不等于文件制作地点' if a['kind']=='办公地址' else '联系方式一致，不能推断控制关系'))})
 for link in links:
  if 'verify_ocr' in link.get('quality_flags',[]):link['interpretation']+='；OCR识别待人工核验'
 def mask(kind,value):
  if kind=='联系电话':return value[:3]+'****'+value[-4:] if len(value)>=7 else '****'
  if kind=='邮箱':
   local,sep,domain=value.partition('@');return (local[:1]+'***@'+domain) if sep else '***'
  if kind=='统一社会信用代码':return value[:4]+'**********'+value[-4:]
  return value
 for item in entities:item['value']=mask(item['kind'],item['value'])
 for item in links:item['value']=mask(item['kind'],item['value'])
 for item in exclusions:
  if item.get('item'):item['item']['value']=mask(item['item']['kind'],item['item']['value'])
 return ToolResult(status='ok',tool='extract_and_link_entities',material_revision=revision,metrics={'entities':entities,'links':links},findings_candidates=links,exclusions=exclusions,coverage={'documents':len(documents)},warnings=['同名人员没有合并，联系方式一致不等于控制关系；办公地址不代表制作地点；IP与上传日志未接入'])
