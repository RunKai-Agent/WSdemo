"""Isolated quote revision, evidence, Agent and report contract checks."""
import unittest
import test_p3_api as base
from backend.agent.store import initialize_agent

class QuoteApiTests(unittest.TestCase):
 def setUp(self):
  base.P3ApiTests.setUp(self);initialize_agent()
 tearDown=base.P3ApiTests.tearDown
 def upload(self,name,bidder,body):
  response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(name,body.encode(),'text/csv')});self.assertEqual(response.status_code,200)
  fid=next(f['id'] for f in self.client.get(f'/api/cases/{self.cid}').json()['files'] if f['name']==name)
  self.assertEqual(self.client.put(f'/api/cases/{self.cid}/files/{fid}/role',json={'role':'quote','bidder_id':bidder}).status_code,200)
  return fid
 def screen(self):
  response=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(response.status_code,200,response.text)
  result=response.json();return result,[g for g in result['results'] if g['tool']=='analyze_quote_pattern']
 header='清单编码,名称,规格,单位,数量,报价,币种,税口径\n'
 def csv(self):return self.header+''.join(f'{i},项目{i},路面,项,1,{100+i},CNY,含税\n' for i in range(8))
 def test_annotation_recomputes_version_sources_and_agent(self):
  ids=[self.upload(f'{name}.csv',name,self.csv()) for name in ('甲','乙','丙')]
  first,groups=self.screen();self.assertEqual(len(groups),3)
  for g in groups:
   self.assertEqual((g['metrics']['matched_count'],g['metrics']['valid_count'],g['metrics']['excluded_entries']),(8,0,8));self.assertEqual(g['metrics']['reason_counts'],{'price_basis_missing':8})
   for e in g['exclusions']:
    for side in ('a','b'):
     row=e[side+'_rows'][0];self.assertEqual(row['file']['file_id'],g['inputs'][side]);self.assertEqual(row['basis_origin'],'unknown');self.assertEqual(row['name'],'项目'+row['code'])
     for eid in row['field_sources'].values():self.assertEqual(self.client.get(f'/api/cases/{self.cid}/evidence/{eid}').status_code,200)
  for fid,name in zip(ids,('甲','乙','丙')):
   self.assertEqual(self.client.put(f'/api/cases/{self.cid}/files/{fid}/role',json={'role':'quote','bidder_id':name,'quote_basis':'unit_price'}).status_code,200)
  self.assertTrue(self.client.get(f'/api/cases/{self.cid}/screen/latest').json()['stale'])
  second,groups=self.screen();self.assertGreater(second['material_revision'],first['material_revision'])
  for g in groups:
   self.assertEqual(g['status'],'ok');self.assertEqual(g['metrics']['valid_count'],8);self.assertEqual(g['metrics']['reason_counts'],{});self.assertTrue(all(row['basis_annotation_revision'] for e in g['metrics']['items'] for side in ('a','b') for row in e[side+'_rows']))
  # Deterministic Agent tool must expose the identical diagnostics and file parties.
  from backend.agent import store
  from backend.agent.tools import execute,Action
  pair=groups[0]['inputs'];rid=store.create(self.cid)
  direct=execute(rid,Action(tool='analyze_quote_pattern',file_a=pair['a'],file_b=pair['b']))
  self.assertEqual(direct['metrics'],groups[0]['metrics']);self.assertEqual(direct['exclusions'],groups[0]['exclusions']);self.assertEqual(len(direct['contract']['parties']),2)
  from backend.db import db
  import json
  with db() as c:
   historical=json.loads(c.execute('SELECT result_json FROM screen_runs WHERE case_id=? ORDER BY rowid LIMIT 1',(self.cid,)).fetchone()[0])
  self.assertEqual(historical,first)
 def test_missing_side_file_and_report_diagnostics(self):
  a=self.upload('甲.csv','甲',self.csv());b=self.upload('乙.csv','乙',self.header+'99,另项,路面,项,1,12,USD,不含税\n')
  result,groups=self.screen();g=groups[0];self.assertEqual(g['metrics']['matched_count'],0);self.assertEqual(g['metrics']['excluded_entries'],9)
  for e in g['exclusions']:
   for side in e['missing_sides']:self.assertEqual(e['files'][side]['file_id'],g['inputs'][side])
  from backend.reports.reading import sections
  snapshot={'screen':result,'material_revision':result['material_revision'],'synthetic':True,'case':{'id':self.cid,'name':'测试'},'created_at':'2026-11-13T00:00:00+00:00','files':[],'findings':[],'historical_findings':[],'unresolved':[],'evidence':{},'screen_id':'s','review_revision':0,'run':None}
  rendered='\n'.join(str(value) for kind,value,refs in sections(snapshot))
  self.assertIn('匹配 0 条；有效 0 条；排除诊断明细 9 条',rendered);self.assertIn('对应材料：',rendered);self.assertNotIn('系统计算门槛',rendered);self.assertIn('甲.csv',rendered);self.assertIn('乙.csv',rendered)
