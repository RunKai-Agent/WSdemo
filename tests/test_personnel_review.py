"""Personnel corrections use real sources, preserve history and invalidate results."""
from tests.test_p3_api import P3ApiTests


class PersonnelReviewTests(P3ApiTests):
 def sources(self,file_id,**params):
  return self.client.get(f'/api/cases/{self.cid}/s8-person-sources',params={'file_id':file_id,**params})

 def test_source_picker_scope_pagination_and_case_isolation(self):
  fid=self.add('人员.txt','项目经理：张三\n技术负责人：李四\n授权代理人：王五','bid','甲')
  response=self.sources(fid,limit=1);self.assertEqual(response.status_code,200,response.text)
  first=response.json();self.assertEqual(first['bidder_id'],'甲');self.assertEqual(first['lot_id'],'__whole_project__');self.assertTrue(first['has_more'])
  second=self.sources(fid,limit=1,offset=1).json();self.assertNotEqual(first['sources'][0]['id'],second['sources'][0]['id'])
  found=self.sources(fid,search='技术负责人').json();self.assertEqual(len(found['sources']),1);self.assertIn('李四',found['sources'][0]['text'])
  other=self.client.post('/api/cases',json={'name':'其他'}).json()['id']
  self.assertEqual(self.client.get(f'/api/cases/{other}/s8-person-sources',params={'file_id':fid}).status_code,404)
  self.assertEqual(self.sources(fid,limit=101).status_code,422)
  self.assertEqual(self.sources(fid,search='字'*101).status_code,422)

 def test_unknown_lot_is_not_invented_and_template_not_offered(self):
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'unknown'})
  fid=self.add('待核对.txt','项目经理：张三','bid','甲');self.assertEqual(self.sources(fid).json()['lot_id'],'')
  template=self.add('模板.txt','项目经理：张三','tender_template');self.assertEqual(self.sources(template).status_code,404)

 def test_tampered_original_rejected(self):
  fid=self.add('原件.txt','项目经理：张三','bid','甲');self.assertEqual(self.sources(fid).status_code,200)
  path=self.root/'data'/fid;path.unlink();path.write_text('已被替换')
  self.assertEqual(self.sources(fid).status_code,409)

 def test_corrected_record_preserves_history_and_refreshes_screen(self):
  a=self.add('甲.txt','项目经理：张三 身份证 公安机关 证件编号：110101199001011237','bid','甲')
  self.add('乙.txt','项目经理：张三 身份证 公安机关 证件编号：110101199001011237','bid','乙')
  source=self.sources(a).json()['sources'][0]
  before=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(before.status_code,200,before.text)
  self.assertFalse(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
  body={'case_id':self.cid,'lot_id':'__whole_project__','bidder_id':'甲','source_system':'manual','external_id':'first','kind':'member','role':'project_manager','name':'张三','subject_type':'person','source_type':'document','source_id':source['id']}
  first=self.client.post(f'/api/cases/{self.cid}/s8-records',json=body);self.assertEqual(first.status_code,200,first.text)
  self.assertTrue(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
  second=self.client.post(f'/api/cases/{self.cid}/s8-records',json={**body,'external_id':'correction','supersedes_id':first.json()['id']});self.assertEqual(second.status_code,200,second.text)
  all_records=self.client.get(f'/api/cases/{self.cid}/s8-records').json()['records'];self.assertEqual(len(all_records),2)
  current=self.client.get(f'/api/cases/{self.cid}/s8-records?current_only=true').json()['records'];self.assertEqual([r['id'] for r in current],[second.json()['id']])
  screen=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(screen.status_code,200,screen.text)
  self.assertFalse(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
  members=next(g for g in screen.json()['results'] if g['tool']=='screen_management_members')
  self.assertTrue(any(source['id'] in f['sources'] for f in members['findings_candidates']))
