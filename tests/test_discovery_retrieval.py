import unittest
from backend.material_analysis.investigation import discovery_sources

def source(ident, name, file_id, role, text):
 return {'id':ident,'name':name,'file_id':file_id,'role':role,'payload':{'text':text}}

class DiscoveryRetrievalTests(unittest.TestCase):
 def test_named_appendix_keeps_distinct_business_facts_and_corroboration(self):
  rows=[source('cover','往来.pdf','appendix','supplement','归档往来'),
        source('arrangement','往来.pdf','appendix','supplement','甲方争取成交，乙方维持较高报价并配合投标。'),
        source('price','往来.pdf','appendix','supplement','价格总价暂定22,353,910.54元。'),
        source('fee','往来.pdf','appendix','supplement','配合费用：取得项目合同后结算80,000.00元。'),
        source('bid','乙投标函.pdf','bid','bid','总报价22353910.54元。')]
  found=discovery_sources(rows,'往来.pdf；其他附件.pdf',[{'source':'cover','file':'往来.pdf','file_id':'appendix','text':'归档往来'}],[])
  self.assertEqual({row['source'] for row in found},{'arrangement','price','fee','bid'})
 def test_unrelated_keyword_free_appendix_is_not_flagged(self):
  rows=[source('cover','归档.pdf','appendix','supplement','普通材料目录')]
  self.assertEqual(discovery_sources(rows,'归档.pdf',[],[]),[])
