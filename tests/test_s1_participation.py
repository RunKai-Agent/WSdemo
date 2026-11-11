import unittest
from tests.test_s1_events import BusinessEventTests
from backend.tools.participation import SyntheticHistory, common_projects

class ParticipationTests(BusinessEventTests):
 def post_event(self, typ, bidder, ident, when, payload):
  event={**self.event,'external_event_id':ident,'bidder_id':bidder,'event_type':typ,'occurred_at':when,'payload':payload}
  r=self.client.post(self.url,json=event);self.assertEqual(r.status_code,200,r.text);return r.json()['event_id']
 def setup_coverage(self,kind):
  r=self.client.post(f'/api/cases/{self.case}/business-coverage',json={'lot_id':'L1','bidder_id':'A','source_system':'demo','kind':kind,'start':'2025-01-01T00:00:00Z','end':'2027-01-01T00:00:00Z','source_ref':'demo:coverage'});self.assertEqual(r.status_code,200,r.text)
 def summary(self,at='2026-01-10T00:00:00Z'):
  r=self.client.get(f'/api/cases/{self.case}/participation-summary',params={'bidder_id':'A','lot_id':'L1','start':'2025-01-01T00:00:00Z','end':at,'at':at});self.assertEqual(r.status_code,200,r.text);return r.json()
 def test_high_quote_and_peers(self):
  for bidder,amount in [('A','110'),('B','100'),('C','100')]:
   self.client.post(f'/api/cases/{self.case}/business-bidders',json={'lot_id':'L1','bidder_id':bidder,'source_system':'demo'})
   self.post_event('quote_submitted',bidder,'quote'+bidder,'2026-01-01T00:00:00Z',{'amount':amount,'currency':'CNY','tax_basis':'含税','price_basis':'total','bid_status':'valid'})
  r=self.client.post(f'/api/cases/{self.case}/business-controls',json={'lot_id':'L1','amount':'100','currency':'CNY','tax_basis':'含税','price_basis':'total','source_ref':'demo:limit'});self.assertEqual(r.status_code,200,r.text)
  checks=self.summary()['high_quote']['checks'];self.assertEqual(len(checks),2);self.assertTrue(all(x['candidate'] for x in checks));self.assertEqual(checks[1]['sample_size'],2)
 def test_missing_deadline_and_submission(self):
  self.setup_coverage('documents')
  self.post_event('document_required','A','r','2026-01-01T00:00:00Z',{'requirement_id':'R','document_type':'资质','deadline':'2026-01-03T00:00:00Z'})
  self.post_event('document_reminded','A','m','2026-01-02T00:00:00Z',{'requirement_id':'R'})
  self.assertTrue(self.summary()['missing_documents']['requirements'][0]['overdue'])
  self.post_event('document_deadline_changed','A','d','2026-01-02T12:00:00Z',{'requirement_id':'R','deadline':'2026-01-11T00:00:00Z'})
  self.assertFalse(self.summary()['missing_documents']['requirements'][0]['overdue'])
  self.post_event('document_submitted','A','s','2026-01-09T00:00:00Z',{'requirement_id':'R'})
  v=self.summary()['missing_documents']['requirements'][0];self.assertFalse(v['overdue']);self.assertFalse(v['currently_missing'])
 def test_withdraw_coverage_and_cancel(self):
  self.post_event('presentation_withdrawn','A','w','2026-01-01T00:00:00Z',{'session_id':'S'})
  self.assertIsNone(self.summary()['withdrawals']['count'])
  self.setup_coverage('presentations');self.assertEqual(self.summary()['withdrawals']['count'],1)
  self.post_event('presentation_cancelled','A','c','2026-01-02T00:00:00Z',{'session_id':'S'})
  self.assertEqual(self.summary()['withdrawals']['count'],0)
 def test_document_unknown_and_late_submission(self):
  self.post_event('document_required','A','r2','2026-01-01T00:00:00Z',{'requirement_id':'R2','document_type':'证明','deadline':'2026-01-03T00:00:00Z'})
  self.post_event('document_reminded','A','m2','2026-01-02T00:00:00Z',{'requirement_id':'R2'})
  self.assertEqual(self.summary()['missing_documents']['status'],'needs_input')
  self.setup_coverage('documents')
  self.assertFalse(self.summary('2026-01-03T00:00:00Z')['missing_documents']['requirements'][0]['overdue'])
  self.post_event('document_submitted','A','s2','2026-01-05T00:00:00Z',{'requirement_id':'R2'})
  row=self.summary()['missing_documents']['requirements'][0];self.assertTrue(row['overdue']);self.assertFalse(row['currently_missing'])
 def test_missing_unreminded_and_cancelled(self):
  self.setup_coverage('documents')
  self.post_event('document_required','A','r3','2026-01-01T00:00:00Z',{'requirement_id':'R3','document_type':'证明','deadline':'2026-01-03T00:00:00Z'})
  self.assertFalse(self.summary()['missing_documents']['requirements'][0]['overdue'])
  self.post_event('document_requirement_cancelled','A','z3','2026-01-04T00:00:00Z',{'requirement_id':'R3'})
  self.assertTrue(self.summary()['missing_documents']['requirements'][0]['cancelled'])
 def test_incomparable_control_and_unauthorized_bidder(self):
  self.post_event('quote_submitted','A','q','2026-01-01T00:00:00Z',{'amount':'110','currency':'CNY','tax_basis':'含税','price_basis':'total'})
  self.client.post(f'/api/cases/{self.case}/business-controls',json={'lot_id':'L1','amount':'100','currency':'CNY','tax_basis':'不含税','price_basis':'total','source_ref':'demo:limit'})
  self.assertEqual(self.summary()['high_quote']['status'],'needs_input')
  self.assertEqual(self.client.post(self.url,json={**self.event,'bidder_id':'other'}).status_code,400)
 def test_history_contract(self):
  coverage={'complete':True,'start':'2025-01-01T00:00:00Z','end':'2027-01-01T00:00:00Z'}
  records=[{'kind':'participation','project_id':'P','lot_id':'L','bidder_id':b,'source_ref':b,'occurred_at':'2026-01-01T00:00:00Z'} for b in ['A','A','B']]
  r=common_projects(SyntheticHistory(records,coverage),['A','B'],'2025-01-01T00:00:00Z','2027-01-01T00:00:00Z');self.assertEqual(r['count'],1)
  self.assertEqual(self.summary()['common_projects']['status'],'needs_input')
  self.client.post(f'/api/cases/{self.case}/business-bidders',json={'lot_id':'L1','bidder_id':'B','source_system':'demo'})
  response=self.client.get(f'/api/cases/{self.case}/participation-summary',params={'bidder_id':'A','other_bidder_id':'B','lot_id':'L1','start':'2025-01-01T00:00:00Z','end':'2026-01-10T00:00:00Z','at':'2026-01-10T00:00:00Z','history_mode':'synthetic'})
  self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['common_projects']['count'],1);self.assertEqual(response.json()['common_projects']['coverage']['label'],'合成演示数据')
