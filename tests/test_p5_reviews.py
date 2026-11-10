import unittest
from unittest.mock import patch
import backend.tools.service as service
from test_p3_api import P3ApiTests
from test_p3_tools import BASE,UNIQUE

class P5ReviewTests(P3ApiTests):
 def test_incremental_template_reviews_and_new_bidder(self):
  extra='独立供应方案使用特定现场管线组合以及专门配置的设备运行维护步骤以确保项目稳定运行。'
  self.add('模板.txt',BASE,'tender_template')
  self.add('甲.txt',BASE+'\n'+UNIQUE+'\n'+extra,'bid','甲')
  self.add('乙.txt',BASE+'\n'+UNIQUE+'\n'+extra,'bid','乙')
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/screen').status_code,200)
  first=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];text=[f for f in first if f['kind']=='compare_documents'];self.assertGreaterEqual(len(text),2)
  target=next(f for f in text if UNIQUE in f['detail']['text']);other=next(f for f in text if extra in f['detail']['text'])
  r=self.client.post(f"/api/finding-versions/{target['id']}/reviews",json={'decision':'confirmed','note':'人工确认待继续调查'});self.assertEqual(r.status_code,201)
  self.add('补充模板.txt',UNIQUE,'tender_template')
  self.assertEqual(self.client.post(f"/api/finding-versions/{target['id']}/reviews",json={'decision':'excluded'}).status_code,409)
  self.assertEqual(self.client.post(f'/api/cases/{self.cid}/screen').status_code,200)
  latest=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];changed=next(f for f in latest if f['finding_id']==target['finding_id']);unchanged=next(f for f in latest if f['finding_id']==other['finding_id'])
  self.assertEqual(changed['status'],'explained');self.assertFalse(changed['reviews']);self.assertEqual(unchanged['status'],'candidate');self.assertFalse(unchanged['reviews'])
  history=self.client.get(f"/api/findings/{target['finding_id']}/versions").json()['versions'];self.assertEqual(len(history),2);self.assertEqual(history[-1]['reviews'][0]['note'],'人工确认待继续调查')
  self.add('丙.txt',BASE+'\n'+extra,'bid','丙');screen=self.client.post(f'/api/cases/{self.cid}/screen').json();self.assertEqual(sum(r['tool']=='compare_documents' and r['status']=='ok' for r in screen['results']),3)
 def test_reuse_only_unchanged_dependencies(self):
  self.add('模板.txt',BASE,'tender_template');self.add('甲.txt',BASE+'\n'+UNIQUE,'bid','甲');self.add('乙.txt',BASE+'\n'+UNIQUE,'bid','乙')
  with patch.object(service,'compare_documents',wraps=service.compare_documents) as compare:
   first=self.client.post(f'/api/cases/{self.cid}/screen').json();self.assertEqual(compare.call_count,1)
   self.add('补充说明.txt','与计算无关的说明','supplement')
   second=self.client.post(f'/api/cases/{self.cid}/screen').json();self.assertEqual(compare.call_count,1);self.assertGreater(second['material_revision'],first['material_revision'])
   self.add('新模板.txt',UNIQUE,'tender_template');self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(compare.call_count,2)
 def test_repeated_screen_same_revision_keeps_version_and_reviews(self):
  self.add('模板.txt',BASE,'tender_template');self.add('甲.txt',BASE+'\n'+UNIQUE,'bid','甲');self.add('乙.txt',BASE+'\n'+UNIQUE,'bid','乙')
  self.client.post(f'/api/cases/{self.cid}/screen');f=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'][0]
  self.client.post(f"/api/finding-versions/{f['id']}/reviews",json={'decision':'needs_more','note':'补充来源'})
  self.client.post(f'/api/cases/{self.cid}/screen');same=next(x for x in self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'] if x['finding_id']==f['finding_id'])
  self.assertEqual(same['id'],f['id']);self.assertEqual(len(same['reviews']),1)
