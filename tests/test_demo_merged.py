"""Merged demo case and overview analytics regression; no model calls."""
import os, tempfile, unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
os.environ['BIAOZHENG_TESTING']='1'
from fastapi.testclient import TestClient
import backend.db.database as database
from backend.main import app


class DemoMergedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        self.patches=[patch.object(database,'DB_PATH',self.root/'cases.db'),patch.object(database,'DATA_DIR',self.root/'data'),
                      patch('backend.api.routes.ROOT',self.root),patch('backend.tools.service.ROOT',self.root),
                      patch('backend.agent.graph.DATA_DIR',self.root/'data'),
                      patch('backend.agent.graph.call_json',side_effect=AssertionError('demo must not call a model'))]
        for p in self.patches:p.start()
        database.initialize()
        from backend.agent.store import initialize_agent
        initialize_agent()
        self.client=TestClient(app)

    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()

    def test_import_overview_and_idempotent_supplement(self):
        old=self.client.post('/api/cases',json={'name':'保留原有案件'}).json()['id']
        imported=self.client.post('/api/demo/import')
        self.assertEqual(imported.status_code,200,imported.text)
        cid=imported.json()['case_id'];self.assertNotEqual(cid,old)
        state=self.client.get(f'/api/cases/{cid}/analytics').json()
        self.assertEqual(state['counts']['bidders'],3)
        self.assertGreaterEqual(state['counts']['findings'],1)
        self.assertTrue(state['is_demo']);self.assertFalse(state['stale'])
        self.assertEqual(state['material_origins']['anonymized_source'],1)
        pair=next(p for p in state['quote_pairs'] if any('甲方' in n for n in (p['a'],p['b'])) and any('乙方' in n for n in (p['a'],p['b'])))
        ratio=Decimal(pair['ratio_median']);self.assertLess(abs((ratio if '甲方' in pair['a'] else 1/ratio)-Decimal('1.02')),Decimal('1e-20'))
        self.assertEqual(len(pair['items']),6)
        self.assertIn('固定比例',pair['patterns']);self.assertTrue(pair['items'][0]['a_source'])
        self.assertTrue(state['text_pairs'])
        again=self.client.post('/api/demo/import').json()
        self.assertTrue(again['replayed']);self.assertEqual(again['case_id'],cid)
        first=self.client.post(f'/api/cases/{cid}/demo/supplement')
        self.assertEqual(first.status_code,200,first.text)
        self.assertFalse(first.json()['replayed'])
        second=self.client.post(f'/api/cases/{cid}/demo/supplement').json()
        self.assertTrue(second['replayed']);self.assertEqual(second['material_revision'],first.json()['material_revision'])
        self.assertGreater(first.json()['material_revision'],state['material_revision'])
        catalog=self.client.get('/api/demo/catalog').json()
        self.assertEqual(catalog['case_id'],cid);self.assertEqual(len(catalog['files']),9)
        self.assertEqual(self.client.get(f'/api/cases/{old}').status_code,200)
        self.assertTrue((self.root/'data/backups/before-demo-import.sqlite').is_file())

    def test_bad_download_and_asset_tamper_fail_closed(self):
        download=self.client.get('/api/demo/download/docx')
        self.assertEqual(download.status_code,200)
        self.assertTrue(download.content.startswith(b'PK'))
        self.assertEqual(self.client.get('/api/demo/download/map').status_code,404)
        self.assertEqual(self.client.get('/api/cases/missing/analytics').status_code,404)
        with tempfile.TemporaryDirectory() as tmp,patch('backend.api.demo.ASSETS',Path(tmp)):
            self.assertEqual(self.client.post('/api/demo/import').status_code,503)


if __name__=='__main__':unittest.main()
