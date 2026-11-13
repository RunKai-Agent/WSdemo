import unittest
from backend.tools.pricing import compare_quotes

class PricingDiagnosticsTests(unittest.TestCase):
    def test_missing_basis_and_currency_are_independent(self):
        a=[{'code':'1','spec':'路面','unit':'项','amount':'123','source':'a','currency':'','tax_basis':'含税','price_basis':''}]
        b=[{'code':'1','spec':'路面','unit':'项','amount':'125','source':'b','currency':'CNY','tax_basis':'含税','price_basis':'unit_price'}]
        result=compare_quotes(a,b)
        self.assertEqual(result.metrics['matched_count'],1)
        self.assertEqual(result.metrics['valid_count'],0)
        self.assertEqual(len(result.exclusions),1)
        self.assertCountEqual(result.exclusions[0]['reasons'],['币种缺失','报价口径未明确'])
        self.assertEqual(result.exclusions[0]['missing_basis_sides'],['a'])
        self.assertEqual(result.metrics['exclusion_counts']['报价口径未明确'],1)
        self.assertEqual(result.exclusions[0]['a_amount'],'123')

    def test_success_also_reports_matched_count(self):
        rows=[{'code':str(i),'spec':'路面','unit':'项','amount':str(100+i),'source':str(i),'currency':'CNY','tax_basis':'含税','price_basis':'unit_price'} for i in range(5)]
        result=compare_quotes(rows,rows)
        self.assertEqual(result.status,'ok')
        self.assertEqual(result.metrics['matched_count'],5)

class DiagnosticMatrix(unittest.TestCase):
    def pair(self,n=8):
        a=[dict(code=str(i),name='项目'+str(i),spec='路面',unit='项',amount=str(100+i),quantity='1',currency='CNY',tax_basis='含税',price_basis='unit_price',source='a'+str(i)) for i in range(n)]
        return a,[{**r,'source':'b'+r['code']} for r in a]
    def codes(self,r):return set(r.metrics['reason_counts'])
    def test_one_and_both_missing_basis(self):
        for sides in [('a',),('a','b')]:
            a,b=self.pair()
            for rows,side in [(a,'a'),(b,'b')]:
                if side in sides:
                    for row in rows:row['price_basis']=''
            r=compare_quotes(a,b);self.assertEqual((r.metrics['matched_count'],r.metrics['valid_count'],r.metrics['excluded_entries']),(8,0,8))
            self.assertEqual(r.metrics['reason_occurrences'],8);self.assertEqual(r.exclusions[0]['missing_basis_sides'],list(sides))
            self.assertEqual(r.exclusions[0]['reason_details'][0]['sides'],list(sides))
    def test_basis_mismatch_and_invalid_are_distinct(self):
        for value,code in [('line_total','price_basis_mismatch'),('总报价','price_basis_invalid')]:
            a,b=self.pair()
            for row in b:row['price_basis']=value
            r=compare_quotes(a,b);self.assertEqual(self.codes(r),{code});self.assertEqual(r.metrics['valid_count'],0)
    def test_only_threshold_from_configuration(self):
        from unittest.mock import patch
        from backend.tools.pricing import rule_config
        a,b=self.pair(4);r=compare_quotes(a,b);self.assertEqual(r.status,'needs_input');self.assertEqual(r.metrics['valid_count'],4);self.assertEqual(r.metrics['excluded_entries'],0);self.assertEqual(r.metrics['reason_counts'],{})
        cfg=rule_config();cfg['min_items']=7
        with patch('backend.tools.pricing.rule_config',return_value=cfg):
            a,b=self.pair(6);r=compare_quotes(a,b);self.assertEqual(r.status,'needs_input');self.assertIn('7 条计算门槛',r.warnings[0]);self.assertEqual(r.metrics['threshold']['min_items'],7)
    def test_multiple_reasons_counts_at_both_outcomes(self):
        for n,status in [(1,'needs_input'),(8,'ok')]:
            a,b=self.pair(n);a[0].update(currency='',tax_basis='',price_basis='')
            r=compare_quotes(a,b);self.assertEqual(r.status,status);self.assertEqual(r.metrics['excluded_entries'],1);self.assertEqual(r.metrics['reason_occurrences'],3);self.assertEqual(r.metrics['excluded_row_count'],2)
            self.assertEqual(r.exclusions[0]['a_name'],'项目0');self.assertEqual(r.exclusions[0]['a_amount'],'100');self.assertEqual(len(r.exclusions[0]['reason_details']),3)
    def test_duplicates_keep_every_row_and_matching_side(self):
        a,b=self.pair();a.append({**a[0],'source':'a-duplicate','amount':'999'});b.append({**b[0],'source':'b-duplicate'})
        r=compare_quotes(a,b);e=r.exclusions[0];self.assertEqual(r.metrics['matched_count'],8);self.assertEqual(r.metrics['valid_count'],7);self.assertEqual(len(e['a_rows']),2);self.assertEqual(len(e['b_rows']),2);self.assertEqual(r.metrics['excluded_row_count'],4);self.assertIn('a-duplicate',r.evidence_ids);self.assertNotIn('unmatched',r.metrics['reason_counts'])
    def test_unmatched_points_to_absent_file(self):
        a,b=self.pair(1);r=compare_quotes(a,[],parties={'a':{'file_id':'A','file_name':'甲.csv'},'b':{'file_id':'B','file_name':'乙.csv'}})
        e=r.exclusions[0];self.assertEqual(e['missing_sides'],['b']);self.assertEqual(e['files']['b']['file_id'],'B');self.assertEqual(e['reason_details'][0]['files']['b']['file_name'],'乙.csv');self.assertEqual(e['a_rows'][0]['name'],'项目0');self.assertEqual(r.metrics['matched_count'],0)
    def test_missing_key_preserves_both_unalignable_records(self):
        a,b=self.pair(1);a[0]['unit']='';r=compare_quotes(a,b);self.assertEqual(len(r.exclusions),2);self.assertEqual(r.metrics['excluded_rows_by_side'],{'a':1,'b':1});self.assertEqual(set(r.evidence_ids),{'a0','b0'})
    def test_quantity_decimal_equivalence_and_invalid_values(self):
        for value,code in [('1.0',None),('','quantity_missing'),('2','quantity_mismatch'),('0','quantity_invalid'),('-1','quantity_invalid'),('NaN','quantity_invalid'),('wrong','quantity_invalid')]:
            a,b=self.pair(1);a[0]['price_basis']=b[0]['price_basis']='line_total';b[0]['quantity']=value
            r=compare_quotes(a,b);self.assertEqual(self.codes(r),{code} if code else set());self.assertEqual(r.metrics['valid_count'],0 if code else 1)
    def test_currency_tax_and_amount_independent(self):
        a,b=self.pair(1);a[0].update(currency='',tax_basis='含税',amount='NaN');b[0]['tax_basis']='不含税';r=compare_quotes(a,b)
        self.assertEqual(self.codes(r),{'currency_missing','tax_basis_mismatch','amount_invalid'})
        a,b=self.pair(1);b[0]['currency']='USD';self.assertIn('currency_mismatch',self.codes(compare_quotes(a,b)))
    def test_counterevidence_does_not_hide_other_reasons(self):
        a,b=self.pair(1);a[0].update(counterevidence=[{'evidence_id':'t1','note':'公开价'}],price_basis='');b[0]['counterevidence']=[{'evidence_id':'t2','note':'共同定额'}]
        r=compare_quotes(a,b);self.assertEqual(self.codes(r),{'public_basis','price_basis_missing'});self.assertTrue({'t1','t2'}<=set(r.evidence_ids));self.assertEqual(len(r.exclusions),1)
    def test_mapping_retains_fields_and_does_not_guess(self):
        from backend.tools.service import quote_rows
        from backend.ingestion.structured import parse_structured
        raw='清单编码,名称,规格,单位,数量,报价,币种,税口径,报价口径\n1,路面工程,路面,项,0,0,CNY,含税,未知\n'
        parsed=parse_structured(raw.encode(),'.csv')
        for c in parsed['cells']:c['source']='cell:'+c['address']
        rows,_=quote_rows({'id':'F','name':'报价.csv','cells':parsed['cells'],'quote_basis':'unit_price','quote_basis_revision':7})
        self.assertEqual(rows[0]['price_basis'],'未知');self.assertEqual(rows[0]['name'],'路面工程');self.assertEqual(rows[0]['amount'],'0');self.assertEqual(rows[0]['file']['file_id'],'F');self.assertIn('name',rows[0]['field_sources']);self.assertEqual(rows[0]['field_sources']['amount'],'cell:2:6')
        self.assertIn('price_basis_invalid',self.codes(compare_quotes(rows,rows)))
    def test_missing_currency_header_keeps_rows(self):
        from backend.tools.service import quote_rows
        from backend.ingestion.structured import parse_structured
        p=parse_structured('清单编码,规格,单位,单价,税口径\n1,路面,项,10,含税\n'.encode(),'.csv')
        for c in p['cells']:c['source']=c['address']
        rows,_=quote_rows({'cells':p['cells']});self.assertEqual(len(rows),1);self.assertIn('currency',rows[0]['missing_fields']);self.assertIn('currency_missing',self.codes(compare_quotes(rows,rows)))
    def test_header_basis_conflict_is_excluded(self):
        from backend.tools.service import quote_rows
        from backend.ingestion.structured import parse_structured
        p=parse_structured('清单编码,规格,单位,单价,税口径,币种,报价口径\n1,路面,项,10,含税,CNY,合价\n'.encode(),'.csv')
        for c in p['cells']:c['source']=c['address']
        rows,_=quote_rows({'cells':p['cells']});self.assertIn('price_basis_header_conflict',self.codes(compare_quotes(rows,rows)))

    def test_structural_errors_do_not_hide_field_reasons(self):
        a,b=self.pair(1);a.append({**a[0],'amount':'NaN','price_basis':''});r=compare_quotes(a,b)
        self.assertEqual(self.codes(r),{'duplicate_key','amount_invalid','price_basis_missing'});self.assertEqual(r.metrics['excluded_entries'],1)
        self.assertTrue({'duplicate_key','unmatched','amount_invalid','price_basis_missing'}<=self.codes(compare_quotes(a,[])))
        a,b=self.pair(1);a[0].update(unit='',price_basis='',amount='0');r=compare_quotes(a,b)
        self.assertTrue({'key_missing','price_basis_missing','amount_invalid','unmatched'}<=self.codes(r));self.assertEqual(r.metrics['excluded_row_count'],2)
