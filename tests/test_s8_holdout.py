"""Run the three frozen independent holdout expectations without changing them."""
import json,unittest
from pathlib import Path
from backend.tools.s8_identity import identity_relation,screen_people
from backend.tools.s8_mixed import inspect_mixed_documents

class HoldoutTests(unittest.TestCase):
 def test_frozen_expectations(self):
  cases={x['id']:x['expected'] for x in json.loads(Path('fixtures/holdout/s8/ground_truth.json').read_text())['cases']}
  def person(bidder,number,role='project_manager'):
   return {'case_id':'holdout','lot_id':'L','bidder_id':bidder,'source_id':bidder,'role':role,'name':'合成人员','identifier_type':'合成证书','issuer':'合成机关','identifier_value':number,'verification_status':'confirmed'}
  self.assertEqual(identity_relation(person('A','NO1'),person('B','NO2')),cases['holdout_same_name_conflict'])
  docs=[{'bidder_id':'A','blocks':[{'text':'联合体 投标人名称：合成乙方建设有限公司','source':'source-a','location':{'page':1}}]}]
  mixed=inspect_mixed_documents(docs,{'B':[{'name':'合成乙方建设有限公司','evidence_id':'source-b'}]})
  self.assertFalse(mixed.findings_candidates);self.assertTrue(mixed.exclusions);self.assertEqual(cases['holdout_joint_venture'],'context_review')
  a=person('A','NO1','authorization_agent');b=person('B','NO1','authorization_agent');a.update(principal='A',subject_type='person');b.update(principal='B',subject_type='person')
  self.assertEqual(screen_people([a,b],'handler').status,cases['holdout_agent_missing_scope'])
 def test_frozen_distinct_input_set(self):
  data=json.loads(Path('fixtures/holdout/s8/inputs.json').read_text());self.assertTrue(data['synthetic'])
  for case in data['cases']:
   if case['type'] in ('handler','management'):
    result=screen_people(case['records'],case['type']);items=result.findings_candidates+result.exclusions
    self.assertIn(case['expected'],[x.get('relation') for x in items],case['id'])
   else:
    docs=[{'bidder_id':case['owner'],'blocks':[{'text':case['text'],'source':'H-TEXT','location':{'page':1}}]}]
    result=inspect_mixed_documents(docs,{case['bidder']:[{'name':case['name'],'evidence_id':'H-NAME'}]})
    self.assertEqual('candidate' if result.findings_candidates else 'context_review',case['expected'],case['id'])
