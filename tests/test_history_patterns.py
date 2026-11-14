import unittest
from backend.tools.history_patterns import analyze
class HistoryPatternTests(unittest.TestCase):
 def text(self,winners=('A','B','A','B'),regions=None):
  header='project_id,bidder_id,amount,currency,bid_status,winner,price_only,occurred_at,project_type,region\n'
  return header+''.join(f'P{i},{bidder},{100+i},CNY,valid,{str(bidder==winner).lower()},true,2026-01-{i+1:02}T00:00:00Z,road,{regions[i] if regions else "north"}\n' for i,winner in enumerate(winners) for bidder in ('A','B'))
 def test_repeated_rotation_is_observation_with_actual_scope(self):
  a=analyze(self.text());self.assertEqual(len(a['patterns']),1);p=a['patterns'][0];self.assertEqual(p['cycles'],2);self.assertEqual(p['subjects'],['A','B']);self.assertEqual(len(p['source_rows']),8)
 def test_regions_and_single_exit_not_comparable_rotation(self):
  self.assertFalse(analyze(self.text(regions=['north','south','north','south']))['patterns']);self.assertFalse(analyze(self.text(winners=('A',)))['patterns'])
 def test_missing_context_is_not_evaluated(self):
  a=analyze('project_id,bidder_id\nP,A\n');self.assertEqual(a['state'],'not_evaluated');self.assertIn('occurred_at',a['missing_fields'])
 def test_high_win_rate_alone_not_rotation(self):self.assertFalse(analyze(self.text(winners=('A','A','A','A')))['patterns'])
