"""Exact monetary comparison. Inputs must have explicit provenance and basis."""
from decimal import Decimal,InvalidOperation
from statistics import median
from .contracts import ToolResult

def compare_quotes(rows_a,rows_b,revision=0):
 exclusions=[]
 def index(rows,side):
  out={};duplicates=set()
  for r in rows:
   key=tuple(str(r.get(k,'')).strip() for k in ('code','spec','unit'))
   if not all(key):exclusions.append({'side':side,'row':r,'reason':'缺少清单编码、规格或单位'});continue
   if key in out:duplicates.add(key)
   else:out[key]=r
  for k in duplicates:out.pop(k,None);exclusions.append({'side':side,'key':k,'reason':'重复清单键'})
  return out
 a=index(rows_a,'a');b=index(rows_b,'b');valid=[]
 for key in sorted(a.keys()|b.keys()):
  if key not in a or key not in b:exclusions.append({'key':key,'reason':'另一方未匹配'});continue
  x,y=a[key],b[key]
  reason=None
  if not x.get('source') or not y.get('source'):reason='缺少来源单元格'
  elif x.get('category') in ('统一费率','暂列金额') or y.get('category') in ('统一费率','暂列金额'):reason='统一费率或暂列金额'
  elif x.get('formula_unverified') or y.get('formula_unverified'):reason='公式结果待核验'
  elif not x.get('currency') or not y.get('currency') or x['currency']!=y['currency']:reason='币种缺失或不一致'
  elif not x.get('tax_basis') or not y.get('tax_basis') or x['tax_basis']!=y['tax_basis']:reason='税口径缺失或不一致'
  try:
   av,bv=Decimal(str(x.get('amount',''))),Decimal(str(y.get('amount','')))
   if not av.is_finite() or not bv.is_finite() or av<=0 or bv<=0:reason=reason or '金额不是正数'
   elif av.adjusted()>18 or bv.adjusted()>18 or av.adjusted() < -8 or bv.adjusted() < -8:reason=reason or '金额超出安全计算范围'
  except (InvalidOperation,ValueError):reason=reason or '金额无效'
  if reason:exclusions.append({'key':key,'reason':reason});continue
  valid.append({'key':key,'a_amount':str(av),'b_amount':str(bv),'a_source':x['source'],'b_source':y['source'],'a_quantity':str(x.get('quantity','')),'b_quantity':str(y.get('quantity','')),'currency':x['currency'],'tax_basis':x['tax_basis'],'ratio':str(bv/av),'difference':str(bv-av)})
 if len(valid)<5:return ToolResult(status='needs_input',tool='analyze_quote_pattern',material_revision=revision,metrics={'valid_count':len(valid),'items':valid},exclusions=exclusions,warnings=['有效匹配项不足5项'])
 ratios=[Decimal(x['ratio']) for x in valid];diffs=[Decimal(x['difference']) for x in valid];rm=median(ratios);dm=median(diffs)
 for item,ratio,difference in zip(valid,ratios,diffs):
  item['ratio_residual']=str(ratio-rm);item['difference_residual']=str(difference-dm)
 ratio_share=sum(abs(x-rm)<=Decimal('0.001') for x in ratios)/len(valid);diff_share=sum(abs(x-dm)<=Decimal('0.01') for x in diffs)/len(valid)
 patterns=[]
 if ratio_share>=0.8:patterns.append('固定比例')
 if diff_share>=0.8:patterns.append('固定差额')
 return ToolResult(status='ok',tool='analyze_quote_pattern',material_revision=revision,metrics={'valid_count':len(valid),'ratio_median':str(rm),'ratio_share':ratio_share,'difference_median':str(dm),'difference_share':diff_share,'items':valid},findings_candidates=[{'patterns':patterns,'items':valid}] if patterns else [],exclusions=exclusions,coverage={'aligned':len(valid)},warnings=['演示阈值不是统计显著性证明'])
