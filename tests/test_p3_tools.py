import unittest
from pathlib import Path
from backend.tools.text_compare import compare_documents
from backend.tools.pricing import compare_quotes
from backend.tools.entities import extract_links
from backend.tools.cardinal import screen_history

BASE='施工现场实施封闭管理并设置专职安全人员确保所有工程人员严格遵守安全生产管理规定。'
UNIQUE='质量管理计划采用特殊工序编号编号零九并在每周三下午三时实施交叉检查和记录。'

def block(text,source):return {'text':text,'source':source}
def quote(n,amount,category='普通',source=None):return {'code':str(n),'spec':'规格','unit':'项','amount':str(amount),'price_basis':'unit_price','currency':'CNY','tax_basis':'含税','category':category,'source':source or f'报价!B{n}'}

class TextTests(unittest.TestCase):
 def test_template_only_is_excluded(self):
  result=compare_documents([block(BASE,'a:1')],[block(BASE,'b:1')],[block(BASE,'招标:1')]);self.assertEqual(result.status,'ok');self.assertEqual(result.metrics['a']['raw_coverage'],1);self.assertEqual(result.metrics['a']['non_template_coverage'],0);self.assertFalse(result.findings_candidates);self.assertTrue(result.exclusions)
 def test_non_template_remains_and_offsets(self):
  x=block(BASE+'\n'+UNIQUE,'a:1');y=block(BASE+'\n'+UNIQUE,'b:2');r=compare_documents([x],[y],[block(BASE,'t:1')]);self.assertTrue(r.findings_candidates);m=r.findings_candidates[0];self.assertEqual(x['text'][slice(*m['left_span'])],m['text']);self.assertGreater(m['novel_characters'],30)
 def test_missing_template_needs_input(self):self.assertEqual(compare_documents([block(BASE,'a')],[block(BASE,'b')]).status,'needs_input')
 def test_long_block_is_computed(self):
  result=compare_documents([block('中'*20001,'a')],[block(BASE,'b')],[block(BASE,'t')]);self.assertEqual(result.status,'ok');self.assertTrue(result.coverage['complete']);self.assertFalse(result.findings_candidates)

class PriceTests(unittest.TestCase):
 def test_fixed_ratio_and_exclusions(self):
  a=[quote(i,i*100) for i in range(1,7)]+[quote(7,10,'统一费率')];b=[quote(i,i*102) for i in range(1,7)]+[quote(7,10,'统一费率')];r=compare_quotes(a,b);self.assertEqual(r.status,'ok');self.assertEqual(r.metrics['valid_count'],6);self.assertIn('固定比例',r.findings_candidates[0]['patterns']);self.assertTrue(r.exclusions)
 def test_mutation_changes_result(self):
  a=[quote(i,i*100) for i in range(1,7)];b=[quote(i,i*102) for i in range(1,7)];before=compare_quotes(a,b);b[0]['amount']='9999';b[1]['amount']='8888';after=compare_quotes(a,b);self.assertTrue(before.findings_candidates);self.assertFalse(after.findings_candidates)
 def test_ambiguous_and_small_counts_do_not_find(self):
  a=[quote(i,100) for i in range(1,5)];b=[quote(i,102) for i in range(1,5)];self.assertEqual(compare_quotes(a,b).status,'needs_input');a.append(quote(1,222));self.assertEqual(compare_quotes(a,b).metrics['valid_count'],3)

class EntityTests(unittest.TestCase):
 def test_names_are_candidates_not_merged_and_public_excluded(self):
  docs=[{'bidder_id':'a','blocks':[block('项目经理：张三 联系电话：13812345678 联系电话：400-123-4567','a:1')]},{'bidder_id':'b','blocks':[block('项目经理：张三 联系电话：13812345678 联系电话：400-123-4567','b:1')]}];r=extract_links(docs);links=r.metrics['links'];self.assertEqual(len(links),2);self.assertIn('待核验',links[0]['interpretation']);self.assertEqual(len(r.exclusions),2)
 def test_missing_binding(self):self.assertEqual(extract_links([{'blocks':[]}]).status,'needs_input')

class CardinalTests(unittest.TestCase):
 def test_official_binary_both_indicators(self):
  csv=Path('fixtures/demo/p3/history.csv').read_text();r=screen_history(csv);self.assertEqual(r.status,'ok');self.assertEqual(r.metrics['output']['OCID']['H1'],{'R024':0.01,'R028':1.0});self.assertEqual(r.metrics['engine'],'OCDS Cardinal 0.0.9');self.assertEqual(r.findings_candidates[0]['project_id'],'H1')
 def test_missing_data_does_not_become_no_risk(self):self.assertEqual(screen_history('project_id,amount\na,1').status,'needs_input')
