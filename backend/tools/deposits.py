"""Explicit outgoing deposit receipts only; no bank integration or inferred accounts."""
import re,hashlib
from itertools import combinations
from backend.tools.contracts import ToolResult

def screen(documents,revision):
 records=[];unverified=[]
 for d in documents:
  if not d.get('bidder_id') or not d.get('lot_id'):continue
  for b in d.get('blocks',[]):
   text=b.get('text','')
   if '保证金' not in text:continue
   def field(label):
    m=re.search(label+r'\s*[:：]\s*([^\n；;，,]+)',text)
    return m.group(1).strip() if m else ''
   payer=field('付款账户');owner=field('付款户名');direction=field('资金方向');purpose=field('款项性质');bidder=field('投标人');lot=field('标段')
   if not all((payer,owner,direction,purpose,bidder,lot)):
    unverified.append({'reason':'保证金记录缺少付款账户、户名、方向、性质、投标人或标段','evidence_ids':[b['source']]});continue
   if direction!='支出' or purpose!='投标保证金' or bidder!=d['bidder_id'] or lot!=d['lot_id']:
    unverified.append({'reason':'付款性质、方向或材料归属未核实','evidence_ids':[b['source']]});continue
   if b.get('location',{}).get('method')=='ocr':
    unverified.append({'reason':'OCR付款字段尚未人工核验','evidence_ids':[b['source']]});continue
   records.append({'payer':re.sub(r'\s','',payer),'owner':owner,'bidder':bidder,'lot':lot,'source':b['source']})
 candidates=[]
 for a,b in combinations(records,2):
  if a['bidder']==b['bidder'] or a['lot']!=b['lot'] or (a['payer'],a['owner'])!=(b['payer'],b['owner']):continue
  candidates.append({'subjects':[a['bidder'],b['bidder']],'lot_id':a['lot'],'verified_outgoing_deposit':True,'payer_key':hashlib.sha256((a['payer']+'|'+a['owner']).encode()).hexdigest(),'evidence_ids':[a['source'],b['source']],'interpretation':'上传回单明确记载同一付款账户支出投标保证金；未向银行核验真实性'})
 return ToolResult(tool='screen_deposit_sources',material_revision=revision,status='partial' if unverified else 'ok' if records else 'needs_input',findings_candidates=candidates,exclusions=unverified,evidence_ids=sorted({r['source'] for r in records}|{x for e in unverified for x in e['evidence_ids']}),coverage={'records':len(records),'external_bank_connected':False},warnings=['仅核查上传回单明确字段，不代表已向银行验真']).model_dump()
