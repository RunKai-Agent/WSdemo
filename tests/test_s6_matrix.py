"""Additional U02/U05 negative cases frozen for S6 acceptance."""
from tests.test_s1_participation import ParticipationTests
from backend.tools.participation import SyntheticHistory,common_projects

class S6MatrixTests(ParticipationTests):
 def test_u01_no_comparable_baseline_is_unknown(self):
  self.post_event('quote_submitted','A','q1','2026-01-01T00:00:00Z',{'amount':'110','currency':'CNY','tax_basis':'含税','price_basis':'total'})
  self.assertEqual(self.summary()['high_quote']['status'],'needs_input')
 def test_u02_equal_names_do_not_merge_stable_ids(self):
  coverage={'complete':True,'start':'2025-01-01T00:00:00Z','end':'2027-01-01T00:00:00Z'}
  records=[{'kind':'participation','project_id':p,'lot_id':'L','bidder_id':bidder,'name':'同名企业','source_ref':'synthetic:'+bidder,'occurred_at':'2026-01-01T00:00:00Z'} for p,bidder in [('P1','id-a'),('P2','id-b')]]
  result=common_projects(SyntheticHistory(records,coverage),['id-a','id-b'],coverage['start'],coverage['end']);self.assertEqual(result['count'],0)
 def test_u05_absence_is_not_withdrawal_and_correction_is_effective(self):
  self.setup_coverage('presentations')
  self.post_event('presentation_absent','A','absent','2026-01-01T00:00:00Z',{'session_id':'S1'})
  self.assertEqual(self.summary()['withdrawals']['count'],0)
  old=self.post_event('presentation_withdrawn','A','withdraw','2026-01-02T00:00:00Z',{'session_id':'S2'})
  self.assertEqual(self.summary()['withdrawals']['count'],1)
  correction={**self.event,'external_event_id':'corrected','event_type':'presentation_withdrawn','occurred_at':'2026-01-03T00:00:00Z','supersedes_event_id':old,'payload':{'session_id':'S1'}}
  self.assertEqual(self.client.post(self.url,json=correction).status_code,200)
  self.assertEqual(self.summary()['withdrawals']['count'],1)
  records=self.client.get(self.url).json()['items'];self.assertEqual(len(records),3)
