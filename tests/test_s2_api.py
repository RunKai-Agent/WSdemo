import json
from pathlib import Path
from unittest.mock import patch
from test_p3_api import P3ApiTests
import backend.tools.pricing as pricing

class S2IntegrationTests(P3ApiTests):
 def prepare_prices(self):
  header='清单编码,规格,单位,报价,币种,税口径,类别\n'
  for bidder,factor in [('甲',100),('乙',102)]:
   text=header+''.join(f'{i},规格,项,{i*factor},CNY,含税,普通\n' for i in range(1,7))
   self.add(bidder+'.csv',text,'quote',bidder)
 def test_counterevidence_and_foreign_evidence(self):
  self.prepare_prices();self.add('依据.txt','共同定额：项目1统一价格。','tender_template')
  initial=self.client.post(f'/api/cases/{self.cid}/screen').json()
  q=next(r for r in initial['results'] if r['tool']=='analyze_quote_pattern');self.assertEqual(q['metrics']['valid_count'],6)
  with __import__('backend.db',fromlist=['db']).db() as c:
   ref=c.execute("SELECT e.id FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE f.name='依据.txt'").fetchone()['id']
  url=f'/api/cases/{self.cid}/quote-counterevidence';body={'code':'1','spec':'规格','unit':'项','evidence_id':ref,'note':'人工核实的共同定额依据'}
  self.assertEqual(self.client.post(url,json={**body,'evidence_id':'not-a-source'}).status_code,422)
  with patch('backend.agent.graph.DATA_DIR',self.root/'data'):
   r=self.client.post(url,json=body)
  self.assertEqual(r.status_code,200,r.text)
  self.assertTrue(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
  with patch('backend.agent.graph.DATA_DIR',self.root/'data'):
   after=self.client.post(f'/api/cases/{self.cid}/screen').json()
  q=next(r for r in after['results'] if r['tool']=='analyze_quote_pattern')
  self.assertEqual(q['metrics']['valid_count'],5);self.assertIn(ref,q['evidence_ids']);self.assertTrue(any(e.get('evidence_id')==ref for e in q['exclusions']))
 def test_rule_change_invalidates_versions(self):
  self.prepare_prices();self.client.post(f'/api/cases/{self.cid}/screen')
  old=self.client.get(f'/api/cases/{self.cid}/findings').json();self.assertTrue(old['findings'])
  path=self.root/'rules.json';cfg=pricing.rule_config();cfg['ratio_tolerance']='0.002';path.write_text(json.dumps(cfg))
  with patch.object(pricing,'RULES_PATH',path):
   self.assertTrue(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
   findings=self.client.get(f'/api/cases/{self.cid}/findings').json();self.assertTrue(all(f['stale'] for f in findings['findings']))
   result=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(result.status_code,200,result.text)
   self.assertGreater(result.json()['material_revision'],old['material_revision'])
