import copy
from test_screen_summary_api import ScreenSummaryApiTests
from backend.tools.operator_details import present
from backend.tools.service import screen_case
from backend.db import db
class OperatorApiTests(ScreenSummaryApiTests):
 def test_existing_authorization_is_linked_and_legacy_result_requests_refresh(self):
  for bidder,name in [('甲','张三'),('乙','李四')]:self.add(bidder+'.txt',f'投标人名称：{bidder}\n委托代理人：{name}\n授权委托人：{bidder}\n授权事项：办理本次投标文件递交','bid',bidder)
  result=screen_case(self.cid);g=next(g for g in result['results'] if g['tool']=='screen_bid_handlers')
  self.assertEqual(g['status'],'ok');self.assertFalse(g['exclusions']);self.assertFalse(result['presentation']['person_tasks'])
  with db() as c:
   sources=c.execute("SELECT e.id FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE f.case_id=? AND e.excerpt LIKE '委托代理人：%'",(self.cid,)).fetchall()
   before=c.execute('SELECT count(*) FROM screen_runs').fetchone()[0]
  legacy=copy.deepcopy(result);lg=next(g for g in legacy['results'] if g['tool']=='screen_bid_handlers');lg.update(status='needs_input',exclusions=[{'reason':'授权关系不完整或委托主体不明确','sources':[r['id']]} for r in sources])
  p=present(legacy);self.assertTrue(all(t['resolved_input'] for t in p['person_tasks']));self.assertIn('personnel_refresh',[t['id'] for t in p['tasks']]);self.assertNotIn('personnel_records',[t['id'] for t in p['tasks']]);self.assertIn('张三',next(t['summary'] for t in p['tasks'] if t['id']=='personnel_refresh'))
  with db() as c:self.assertEqual(before,c.execute('SELECT count(*) FROM screen_runs').fetchone()[0])
