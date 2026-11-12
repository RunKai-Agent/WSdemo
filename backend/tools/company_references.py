"""Compare only explicitly confirmed subject names against bid text."""
from .contracts import ToolResult

CONTEXT=('招标人','采购人','业绩','分包','联合体','模板','供应商名单','合作单位')

def inspect_company_mentions(documents,confirmed_names,revision=0):
 if any(not d.get('bidder_id') for d in documents):return ToolResult(status='needs_input',tool='inspect_company_mentions',material_revision=revision,warnings=['投标材料缺少主体绑定'])
 if not confirmed_names:return ToolResult(status='needs_input',tool='inspect_company_mentions',material_revision=revision,warnings=['尚未确认投标主体名称或别名'])
 matches=[];unconfirmed=[];examined=0
 for d in documents:
  own=d['bidder_id']
  for b in d.get('blocks',[]):
   text=b.get('text','');examined+=1
   if len(text)>2000:return ToolResult(status='partial',tool='inspect_company_mentions',material_revision=revision,warnings=['文本块超过安全比较上限'])
   for subject,names in confirmed_names.items():
    if subject==own:continue
    for record in names:
     n=record.get('name','') if isinstance(record,dict) else record
     identity_source=record.get('evidence_id') if isinstance(record,dict) else None
     identity_label=record.get('label_evidence_id') if isinstance(record,dict) else None
     if not isinstance(n,str) or len(n.strip())<4:continue
     pos=0
     while (pos:=text.find(n,pos))>=0:
      context=text[max(0,pos-50):min(len(text),pos+len(n)+50)]
      item={'owner_bidder_id':own,'mentioned_bidder_id':subject,'name':n,'source':b['source'],'span':[pos,pos+len(n)],'context':context,'evidence_ids':list(dict.fromkeys([b['source']]+([identity_source] if identity_source else [])+([identity_label] if identity_label else []))),'interpretation':'发现其他投标人名称，语境待人工核验'}
      own_names=[x.get('name','') if isinstance(x,dict) else x for x in confirmed_names.get(own,[])]
      if n in own_names:item['interpretation']='该名称同时归属于多个主体，身份待核验';unconfirmed.append(item)
      elif any(token in context for token in CONTEXT):item['interpretation']='可能为业绩、招标人、联合体或其他合理引用，需人工核验';unconfirmed.append(item)
      else:matches.append(item)
      pos+=len(n)
      if len(matches)+len(unconfirmed)>=500:return ToolResult(status='partial',tool='inspect_company_mentions',material_revision=revision,findings_candidates=matches,exclusions=unconfirmed,warnings=['命中超过500条，未完成全量核查'])
 return ToolResult(status='ok',tool='inspect_company_mentions',material_revision=revision,findings_candidates=matches,exclusions=unconfirmed,coverage={'blocks':examined},warnings=['名称出现仅为上下文线索，不能认定串用或串通']+(['部分主体名称来自自动识别，需对照原文核验'] if any(isinstance(x,dict) and x.get('origin')=='automatic' for values in confirmed_names.values() for x in values) else []))
