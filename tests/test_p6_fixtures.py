from pathlib import Path
import hashlib
from test_p3_api import P3ApiTests

class DemoFixtureTests(P3ApiTests):
 def test_holdout_candidates_and_template_counterexample(self):
  root=Path('fixtures/demo/p6/HOLDOUT_独立')
  manifest=Path('fixtures/demo/p6/HOLDOUT_SHA256.txt').read_text().splitlines()
  for line in manifest:
   digest,path=line.split(None,1);self.assertEqual(hashlib.sha256(Path(path.strip()).read_bytes()).hexdigest(),digest)
  for name,role,bidder in [('招标模板.txt','tender_template',''),('G投标文件.txt','bid','G'),('H投标文件.txt','bid','H'),('G报价.csv','quote','G'),('H报价.csv','quote','H')]:self.add(name,(root/name).read_text(),role,bidder)
  results=self.client.post(f'/api/cases/{self.cid}/screen').json()['results']
  self.assertTrue(next(x for x in results if x['tool']=='compare_documents')['findings_candidates'])
  self.assertIn('固定比例',next(x for x in results if x['tool']=='analyze_quote_pattern')['findings_candidates'][0]['patterns'])
 def test_cd_template_only_and_public_phone(self):
  root=Path('fixtures/demo/p6/CD_模板反例')
  for name,role,bidder in [('招标模板.txt','tender_template',''),('C投标文件.txt','bid','C'),('D投标文件.txt','bid','D')]:self.add(name,(root/name).read_text(),role,bidder)
  results=self.client.post(f'/api/cases/{self.cid}/screen').json()['results'];text=next(x for x in results if x['tool']=='compare_documents');entity=next(x for x in results if x['tool']=='extract_and_link_entities')
  self.assertFalse(text['findings_candidates']);self.assertTrue(text['exclusions']);self.assertTrue(entity['exclusions'])
 def test_ef_same_name_not_merged_and_missing_price(self):
  root=Path('fixtures/demo/p6/EF_主体缺口')
  for name,role,bidder in [('招标模板.txt','tender_template',''),('E投标文件.txt','bid','E'),('F投标文件.txt','bid','F'),('F不完整报价.csv','quote','F')]:self.add(name,(root/name).read_text(),role,bidder)
  results=self.client.post(f'/api/cases/{self.cid}/screen').json()['results'];entity=next(x for x in results if x['tool']=='extract_and_link_entities');self.assertEqual(next(x for x in results if x['tool']=='analyze_quote_pattern')['status'],'needs_input');self.assertEqual([x['interpretation'] for x in entity['findings_candidates']],['同名候选，身份待核验'])
