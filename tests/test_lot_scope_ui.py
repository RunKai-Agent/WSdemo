from tests.test_p3_api import P3ApiTests
from backend.db import db

class ProjectLotScopeTests(P3ApiTests):
 def clear_scope(self):
  with db() as c:c.execute('DELETE FROM project_lot_scope WHERE case_id=?',(self.cid,))
 def detail(self):return self.client.get(f'/api/cases/{self.cid}').json()
 def upload(self,name,text):
  response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(name,text.encode(),'text/plain')});self.assertEqual(response.status_code,200);self.assertNotIn('error',response.json()[0])
 def test_unknown_has_project_warning_and_comparison_is_blocked(self):
  self.clear_scope()
  for name in ('甲','乙'):self.upload(name+'.txt','合成项目投标文件\n投标人名称：合成'+name+'建设有限公司')
  d=self.detail();self.assertEqual(d['lot_scope']['mode'],'unknown');self.assertTrue(all('标段未识别或存在冲突' not in (f['auto_annotation']['reasons'] or []) for f in d['files']))
  result=self.client.post(f'/api/cases/{self.cid}/screen').json();self.assertEqual(next(x for x in result['results'] if x['tool']=='compare_documents')['status'],'needs_input')
 def test_single_tender_provides_default_and_multi_requires_assignment(self):
  self.clear_scope()
  self.upload('招标.txt','项目招标文件\n本项目共1个标段\n标段编号：L01')
  self.upload('投标.txt','合成项目投标文件\n投标人名称：合成甲方建设有限公司')
  d=self.detail();self.assertEqual(d['lot_scope']['mode'],'single');self.assertEqual(d['lot_scope']['lot_id'],'L01');self.assertFalse(any('请选择材料所属标段' in (f['auto_annotation']['reasons'] or []) for f in d['files']))
  self.upload('招标二.txt','项目招标文件\n本项目共2个标段\n标段编号：L02')
  d=self.detail();self.assertEqual(d['lot_scope']['mode'],'conflict')
 def test_manual_multi_prompts_and_bind_resolves(self):
  self.upload('投标.txt','合成项目投标文件\n投标人名称：合成甲方建设有限公司');f=self.detail()['files'][0]
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'multi'})
  self.assertIn('请选择材料所属标段',self.detail()['files'][0]['auto_annotation']['reasons'])
  self.client.post(f'/api/cases/{self.cid}/s8-document-lots',json={'file_id':f['id'],'lot_id':'L01'})
  self.assertNotIn('请选择材料所属标段',self.detail()['files'][0]['auto_annotation']['reasons'])
 def test_manual_single_default_without_fabricated_number(self):
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single'})
  self.upload('投标.txt','合成项目投标文件\n投标人名称：合成甲方建设有限公司')
  from backend.tools.service import load_case
  self.assertEqual(load_case(self.cid)[1][0]['lot_id'],'__whole_project__')
