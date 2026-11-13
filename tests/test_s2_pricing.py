import unittest
from backend.tools.pricing import compare_quotes

def rows(values, **extra):
 return [dict(code=str(i),spec='规格',unit='项',amount=str(v),currency='CNY',tax_basis='含税',price_basis='unit_price',source=f'file:{i}',**extra) for i,v in enumerate(values,1)]

class PriceRulesTests(unittest.TestCase):
 def test_frozen_patterns(self):
  a=rows([10,20,30,40,50])
  for values,pattern in [([10,20,30,40,50],'重复报价'),([20,40,60,80,100],'固定比例'),([13,23,33,43,53],'固定差额'),([23,43,63,83,103],'线性关系')]:
   with self.subTest(pattern=pattern):
    r=compare_quotes(a,rows(values));self.assertEqual(r.status,'ok');self.assertIn(pattern,r.findings_candidates[0]['patterns']);self.assertEqual(r.coverage['aligned'],5)
 def test_linear_coefficients_and_residuals(self):
  r=compare_quotes(rows([10,20,30,40,50]),rows([23,43,63,83,103]));self.assertEqual(r.metrics['linear']['slope'],'2');self.assertEqual(r.metrics['linear']['intercept'],'3');self.assertTrue(all(x['linear_match'] for x in r.metrics['items']))
 def test_missing_basis_and_unverified(self):
  a=rows([1,2,3,4,5]);b=rows([2,4,6,8,10]);a[0].pop('price_basis');a[1]['ocr_unverified']=True
  r=compare_quotes(a,b);self.assertEqual(r.status,'needs_input');self.assertEqual(r.metrics['valid_count'],3)
 def test_unit_total_and_tax_exclusions(self):
  a=rows([1,2,3,4,5]);b=rows([2,4,6,8,10]);a[0]['tax_basis']='不含税';a[1]['currency']='USD';a[2]['formula_unverified']=True;a[3]['price_basis']='line_total';b[3]['price_basis']='line_total';a[3]['quantity']='1';b[3]['quantity']='2'
  self.assertEqual(compare_quotes(a,b).metrics['valid_count'],1)
 def test_random_and_modified(self):
  a=rows([10,20,30,40,50]);b=rows([17,27,72,31,140]);self.assertFalse(compare_quotes(a,b).findings_candidates)
  b=rows([20,40,60,80,100]);before=compare_quotes(a,b);b[0]['amount']='1';b[1]['amount']='3';self.assertNotEqual(before.metrics['ratio_share'],compare_quotes(a,b).metrics['ratio_share'])
 def test_duplicate_and_unified(self):
  a=rows([1,2,3,4,5,6,7]);b=rows([1,2,3,4,5,6,7]);a.append(dict(a[0]));a[1]['category']='统一价';r=compare_quotes(a,b);self.assertEqual(r.metrics['valid_count'],5);self.assertEqual(len(r.exclusions),2);self.assertEqual(r.metrics['matched_count'],7);self.assertEqual(r.metrics['excluded_rows_by_side'],{'a':3,'b':2})

class PriceMappingTests(unittest.TestCase):
 def test_explicit_legacy_mapping_and_evidence(self):
  from backend.tools.service import quote_rows
  from backend.ingestion.structured import parse_structured
  raw=('清单编码,规格,单位,报价,币种,税口径\n'+''.join(f'{i},规格,项,{i*10},CNY,含税\n' for i in range(1,6))).encode()
  parsed=parse_structured(raw,'.csv')
  for c in parsed['cells']: c['source']='source:'+c['address']
  doc={'cells':parsed['cells']}; absent,_=quote_rows(doc)
  self.assertEqual(compare_quotes(absent,absent).status,'needs_input')
  doc['quote_basis']='unit_price';mapped,_=quote_rows(doc)
  result=compare_quotes(mapped,mapped);self.assertEqual(result.status,'ok');self.assertIn('重复报价',result.findings_candidates[0]['patterns']);self.assertTrue(all(r['a_source'].startswith('source:') for r in result.metrics['items']))
