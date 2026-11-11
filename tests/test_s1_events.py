import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ['BIAOZHENG_TESTING']='1'
from fastapi.testclient import TestClient
import backend.db.database as database
from backend.main import app

class BusinessEventTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); root=Path(self.tmp.name); (root/'data').mkdir()
  self.patches=[patch.object(database,'DB_PATH',root/'db.sqlite'),patch.object(database,'DATA_DIR',root/'data')]
  for p in self.patches:p.start()
  database.initialize();database.initialize();self.client=TestClient(app)
  self.case=self.client.post('/api/cases',json={'name':'合成'}).json()['id']
  self.url=f'/api/cases/{self.case}/business-events'
  self.client.post(f'/api/cases/{self.case}/business-bidders',json={'lot_id':'L1','bidder_id':'A','source_system':'demo'})
  self.event={'source_system':'demo','external_event_id':'X1','case_id':self.case,'lot_id':'L1','bidder_id':'A','event_type':'presentation_withdrawn','occurred_at':'2026-01-01T08:00:00+08:00','payload':{'session_id':'S1'},'source_ref':'demo:X1'}
 def tearDown(self):
  self.client.close()
  for p in self.patches:p.stop()
  self.tmp.cleanup()
 def test_replay_and_conflict(self):
  first=self.client.post(self.url,json=self.event);self.assertEqual(first.status_code,200)
  again=self.client.post(self.url,json=self.event);self.assertTrue(again.json()['replayed']);self.assertEqual(first.json()['event_id'],again.json()['event_id'])
  bad={**self.event,'bidder_id':'B'};self.assertEqual(self.client.post(self.url,json=bad).status_code,400)
  listing=self.client.get(self.url).json();self.assertEqual(listing['event_revision'],1);self.assertEqual(len(listing['items']),1)
 def test_cross_case_and_timezone(self):
  self.assertEqual(self.client.post(self.url,json={**self.event,'case_id':'other'}).status_code,400)
  self.assertEqual(self.client.post(self.url,json={**self.event,'occurred_at':'2026-01-01T00:00:00'}).status_code,422)
 def test_correction_preserves_original_and_filters(self):
  old=self.client.post(self.url,json=self.event).json()['event_id']
  new={**self.event,'external_event_id':'X2','supersedes_event_id':old,'payload':{'session_id':'S2'}}
  self.assertEqual(self.client.post(self.url,json=new).status_code,200)
  self.assertEqual(self.client.post(self.url,json={**new,'external_event_id':'X3'}).status_code,409)
  result=self.client.get(self.url,params={'bidder_id':'A','limit':1}).json();self.assertTrue(result['has_more']);self.assertEqual(result['event_revision'],2)
  self.assertEqual(len(self.client.get(self.url,params={'bidder_id':'B'}).json()['items']),0)
