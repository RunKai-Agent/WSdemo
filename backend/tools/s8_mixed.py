"""Conservative cross-bidder attachment indicators from explicitly labelled fields."""
import re
from .contracts import ToolResult
from .company_references import CONTEXT

CODE_LABEL=re.compile(r'(?:投标人统一社会信用代码|营业执照统一社会信用代码|统一社会信用代码)\s*[:：]\s*([0-9A-Z]{18})',re.IGNORECASE)
LABEL=re.compile(r'(营业执照持有人|证书持有人|授权书委托方|投标人名称)\s*[:：]\s*([^\n，,；;]{2,120})')

def inspect_mixed_documents(documents,names,revision=0,require_lot=False,identifiers=None):
 identifiers=identifiers or {}
 candidates=[]; exclusions=[]; examined=0;missing_lot=0
 for document in documents:
  owner=document.get('bidder_id')
  if not owner:continue
  if require_lot and not document.get('lot_id'):missing_lot+=1;continue
  blocks=list(document.get('blocks',[]))
  cells={(x.get('sheet'),x.get('row'),x.get('column')):x for x in document.get('cells',[])}
  for (sheet,row,column),cell in cells.items():
   value=cells.get((sheet,row,column+1)) if isinstance(column,int) else None
   label=str(cell.get('raw','')).strip().rstrip(':：')
   if value and label in ('营业执照持有人','证书持有人','授权书委托方','投标人名称','投标人统一社会信用代码','营业执照统一社会信用代码','统一社会信用代码'):
    blocks.append({'text':label+'：'+str(value.get('raw','')),'source':value['source'],'additional_source':cell['source'],'location':{'sheet':sheet,'address':value.get('address')}})
  for index,block in enumerate(blocks):
   text=block.get('text',''); examined+=1
   page=block.get('location',{}).get('page')
   previous=[b for b in blocks[max(0,index-2):index] if b.get('location',{}).get('page')==page]
   contextual_text=' '.join([b.get('text','') for b in previous]+[text])
   for match in CODE_LABEL.finditer(text):
    code=match.group(1).upper()
    for bidder,entries in identifiers.items():
     if bidder==owner:continue
     for identity in entries:
      if require_lot and identity.get('lot_id')!=document.get('lot_id'):continue
      if code!=identity.get('identifier'):continue
      item={'lot_id':document.get('lot_id',''),'owner_bidder_id':owner,'mentioned_bidder_id':bidder,'field':'统一社会信用代码','source':block['source'],'location':block.get('location',{}),'evidence_ids':list(dict.fromkeys([block['source'],identity['evidence_id']]+([identity['label_evidence_id']] if identity.get('label_evidence_id') else [])+([block['additional_source']] if block.get('additional_source') else []))),'interpretation':'其他投标人的已确认统一社会信用代码出现在主体字段，疑似混装，待复核'}
      owner_codes={x.get('identifier') for x in identifiers.get(owner,[])}
      if code in owner_codes or any(word in contextual_text for word in CONTEXT):
       item['interpretation']='代码归属或引用语境待人工核验';item['evidence_ids']=list(dict.fromkeys(item['evidence_ids']+[b['source'] for b in previous if any(word in b.get('text','') for word in CONTEXT)]));exclusions.append(item)
      else:candidates.append(item)
      if len(candidates)+len(exclusions)>=200:return ToolResult(status='partial',tool='inspect_mixed_documents',material_revision=revision,findings_candidates=candidates,exclusions=exclusions,evidence_ids=sorted({e for x in candidates+exclusions for e in x['evidence_ids']}),coverage={'blocks':examined,'candidate_limit':200},warnings=['候选达到200条上限，后续材料未覆盖'])
   for match in LABEL.finditer(text):
    field,value=match.groups()
    for bidder,identities in names.items():
     if bidder==owner:continue
     for identity in identities:
      if require_lot and identity.get('lot_id')!=document.get('lot_id'):continue
      name=identity.get('name','')
      if not name or value.strip()!=name:continue
      item={'lot_id':document.get('lot_id',''),'owner_bidder_id':owner,'mentioned_bidder_id':bidder,'field':field,'name':name,'source':block['source'],'location':block.get('location',{}),'evidence_ids':list(dict.fromkeys([block['source'],identity['evidence_id']]+([identity['label_evidence_id']] if identity.get('label_evidence_id') else [])+([block['additional_source']] if block.get('additional_source') else []))), 'interpretation':'疑似文件混装，需结合附件归属人工复核'}
      own_names={x.get('name','') for x in names.get(owner,[])}
      if name in own_names or any(word in contextual_text for word in CONTEXT):
       item['interpretation']='存在可能合理引用的语境，需人工核验';item['evidence_ids']=list(dict.fromkeys(item['evidence_ids']+[b['source'] for b in previous if any(word in b.get('text','') for word in CONTEXT)]));exclusions.append(item)
      else:candidates.append(item)
      if len(candidates)+len(exclusions)>=200:
       return ToolResult(status='partial',tool='inspect_mixed_documents',material_revision=revision,findings_candidates=candidates,exclusions=exclusions,evidence_ids=sorted({e for x in candidates+exclusions for e in x['evidence_ids']}),coverage={'blocks':examined,'candidate_limit':200},warnings=['候选达到200条上限，后续材料未覆盖；单条事实待人工复核'])
 status='partial' if documents and (names or identifiers) and (examined or not require_lot) else 'needs_input'
 return ToolResult(tool='inspect_mixed_documents',status=status,material_revision=revision,findings_candidates=candidates,exclusions=exclusions,evidence_ids=sorted({e for x in candidates+exclusions for e in x['evidence_ids']}),coverage={'blocks':examined},warnings=['仅核查可识别的明确字段；扫描质量、印章、页面边界及其他材料可能未覆盖，结果待人工复核']+(['部分材料缺少标段，未纳入混装比较'] if missing_lot else [])+(['部分主体名称来源未绑定标段，不参与混装比较'] if require_lot and any(not x.get('lot_id') for items in names.values() for x in items) else []))
