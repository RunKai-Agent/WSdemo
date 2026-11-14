import unittest
from backend.tools.deposits import screen
from backend.tools.business_assessment import assess
class DepositTests(unittest.TestCase):
 def doc(self,bidder,**kw):
  text=f'投标人：{bidder}；标段：L；付款账户：123456；付款户名：付款主体；资金方向：支出；款项性质：投标保证金'
  return {'id':bidder,'bidder_id':bidder,'lot_id':'L','blocks':[{'source':bidder,'text':text,'location':{}}],**kw}
 def test_same_outgoing_account_is_actual_fact(self):
  result=screen([self.doc('A'),self.doc('B')],1)
  self.assertEqual(len(result['findings_candidates']),1)
  a=assess({'case_id':'c','material_revision':1,'results':[result]},lambda e:True)
  self.assertEqual(a['issue_count'],1);self.assertEqual(a['issues'][0]['rule_id'],'R06')
 def test_same_receiving_account_does_not_prove_payment_source(self):
  docs=[self.doc('A'),self.doc('B')]
  for d in docs:d['blocks'][0]['text']=d['blocks'][0]['text'].replace('付款账户','收款账户')
  self.assertFalse(screen(docs,1)['findings_candidates'])
 def test_other_lot_and_ocr_not_promoted(self):
  self.assertFalse(screen([self.doc('A'),self.doc('B',lot_id='OTHER')],1)['findings_candidates'])
  docs=[self.doc('A'),self.doc('B')];docs[0]['blocks'][0]['location']={'method':'ocr'}
  self.assertFalse(screen(docs,1)['findings_candidates'])
 def test_tampered_sources_not_promoted(self):
  group=screen([self.doc('A'),self.doc('B')],1)
  self.assertEqual(assess({'case_id':'c','material_revision':1,'results':[group]},lambda e:False)['issue_count'],0)
