"""Deterministic checks for the likelihood-ratio fusion; no database, no model."""
import unittest
from backend.inference import bayes


def item(family,lr,lo,hi,weight=1.0):
    return {'family':family,'label':family,'lr':lr,'lr_low':lo,'lr_high':hi,'weight':weight,
            'basis':'','direction':'support','evidence_ids':[],'pair':('A','B')}


class InferenceMathTests(unittest.TestCase):
    def test_without_evidence_posterior_is_prior(self):
        p=bayes.sample([],bayes.PRIOR,1)
        self.assertAlmostEqual(p['median'],bayes.PRIOR,places=6)
        self.assertEqual(p['low'],p['high'])

    def test_same_seed_same_interval(self):
        items=[item('quote',8,4,16),item('person',9.6,5,18)]
        self.assertEqual(bayes.sample(items,seed=42),bayes.sample(items,seed=42))

    def test_more_evidence_raises_posterior(self):
        one=bayes.sample([item('quote',8,4,16)],seed=7)['median']
        two=bayes.sample([item('quote',8,4,16),item('text',3,1.6,6)],seed=7)['median']
        self.assertGreater(two,one)

    def test_wider_lr_band_widens_posterior_interval(self):
        tight=bayes.sample([item('quote',8,7.5,8.5)],seed=9)
        wide=bayes.sample([item('quote',8,1.5,40)],seed=9)
        self.assertGreater(wide['high']-wide['low'],tight['high']-tight['low'])

    def test_same_family_is_collapsed_and_damped(self):
        fused=bayes.pair_family([item('person',6,3,12),item('person',3,1.6,6),item('person',3.5,1.8,7)])
        self.assertEqual(len(fused),1)
        self.assertLess(fused[0]['lr'],6*3*3.5)
        self.assertGreaterEqual(fused[0]['lr'],6)

    def test_robustness_removes_strongest_family(self):
        r=bayes.robustness([item('quote',8,4,16),item('person',9.6,5,18)],seed=3)
        self.assertLess(r['without_top']['median'],r['full']['median'])
        self.assertIsInstance(r['flip'],bool)

    def test_information_value_ranks_the_evidence_that_can_flip(self):
        rows=bayes.information_value([item('quote',8,4,16),item('text',1.2,1.05,1.4)],seed=5)['rows']
        self.assertEqual(rows[0]['family'],'quote')
        self.assertLess(rows[0]['p_refuted'],rows[0]['p_now'])
        self.assertGreaterEqual(rows[0]['shrink'],0.0)

    def test_tiers_are_ordered(self):
        self.assertEqual(bayes.tier(0.05)['label'],'证据不足')
        self.assertEqual(bayes.tier(0.9)['label'],'强')


if __name__=='__main__':unittest.main()
