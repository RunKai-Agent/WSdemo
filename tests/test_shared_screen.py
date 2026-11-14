"""Integration checks for current snapshot reuse and authenticity."""
from unittest.mock import patch
import json
from test_p4_agent import AgentTests
from backend.agent import store
from backend.agent.shared_screen import current_screen, read_tool
from backend.agent.tools import Action,execute
import backend.agent.graph as graph
import backend.db.database as database

class SharedScreenTests(AgentTests):
 def test_agent_reuses_screen_without_compute(self):
  self.seed();rid=store.create(self.cid)
  with patch.object(graph,'screen_case',side_effect=AssertionError('unexpected full screen')):
   graph.load_screen({'run_id':rid})
  with database.db() as c:
   self.assertTrue(c.execute("SELECT 1 FROM agent_events WHERE run_id=? AND type='screen_reused'",(rid,)).fetchone())
 def test_single_tool_read_never_runs_whole_screen(self):
  self.seed();rid=store.create(self.cid)
  with patch('backend.agent.tools.screen_case',side_effect=AssertionError('unexpected full screen')):
   result=execute(rid,Action(tool='compare_file_metadata'))
  self.assertIn(result['status'],('ok','partial','needs_input'))
 def test_revision_change_does_not_reuse_old_snapshot(self):
  self.seed()
  with database.db() as c:revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.cid,)).fetchone()[0]
  self.assertIsNotNone(current_screen(self.cid,revision))
  self.add('补充.txt','补充内容','supplement')
  with self.assertRaisesRegex(InterruptedError,'materials_changed'):current_screen(self.cid,revision)
  with database.db() as c:current_revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.cid,)).fetchone()[0]
  self.assertIsNone(current_screen(self.cid,current_revision))
 def test_rules_change_does_not_reuse_old_snapshot(self):
  self.seed();rid=store.create(self.cid);revision=store.run_row(rid)['material_revision']
  with patch('backend.s9.jobs.rules_key',return_value='changed-rules'):
   self.assertIsNone(current_screen(self.cid,revision))
 def test_tampered_original_rejects_shared_snapshot(self):
  a,_,_=self.seed();rid=store.create(self.cid)
  (self.root/'data'/a).write_text('tampered')
  with self.assertRaisesRegex(ValueError,'invalid_shared_evidence'):
   current_screen(self.cid,store.run_row(rid)['material_revision'])
 def test_bound_agent_rejects_rule_change_before_resume(self):
  self.seed();rid=store.create(self.cid);graph.load_screen({'run_id':rid})
  with patch('backend.s9.jobs.rules_key',return_value='changed'):
   with self.assertRaisesRegex(InterruptedError,'rules_changed'):store.check_run(rid)
 def test_cached_inspection_does_not_bypass_original_validation(self):
  a,_,eid=self.seed();rid=store.create(self.cid);first=execute(rid,Action(tool='inspect_evidence',evidence_id=eid));self.assertEqual(first['status'],'ok')
  (self.root/'data'/a).write_text('tampered')
  second=execute(rid,Action(tool='inspect_evidence',evidence_id=eid));self.assertEqual(second['status'],'error');self.assertNotIn('evidence',second)
 def test_unmatched_short_source_can_be_read_for_user_focus(self):
  self.add('短段落.txt','无公共来源的短段落','supplement');rid=store.create(self.cid,'核查短段落的来源');state=graph.load_screen({'run_id':rid})
  with database.db() as c:eid=c.execute('SELECT id FROM evidence_records WHERE case_id=?',(self.cid,)).fetchone()[0]
  self.assertIn(eid,state['evidence_ids'])
  directory=execute(rid,Action(tool='list_evidence'));self.assertIn(eid,directory['evidence_ids'])
  text=execute(rid,Action(tool='inspect_evidence',evidence_id=eid));self.assertEqual(text['evidence']['excerpt'],'无公共来源的短段落')
 def test_agent_text_comparison_rejects_different_lots(self):
  a,b,_=self.seed()
  with database.db() as c:
   c.execute('INSERT INTO s8_document_lots(case_id,file_id,lot_id,revision) VALUES(?,?,?,?)',(self.cid,a,'L1',1))
   c.execute('INSERT INTO s8_document_lots(case_id,file_id,lot_id,revision) VALUES(?,?,?,?)',(self.cid,b,'L2',1))
  rid=store.create(self.cid);result=execute(rid,Action(tool='compare_documents',file_a=a,file_b=b));self.assertEqual(result['status'],'needs_input');self.assertFalse(result.get('findings_candidates'))
