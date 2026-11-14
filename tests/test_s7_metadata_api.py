from agent_component_fixture import component_model
import io
from unittest.mock import patch
from pypdf import PdfWriter
from tests.test_p2_api import P2ApiTests

class MetadataApiTests(P2ApiTests):
 def setUp(self):
  super().setUp();self.extra=[patch('backend.tools.service.ROOT',self.root),patch('backend.agent.graph.DATA_DIR',self.root/'data')]
  for p in self.extra:p.start()
  from backend.agent.store import initialize_agent
  initialize_agent()
 def tearDown(self):
  for p in self.extra:p.stop()
  super().tearDown()
 def test_metadata_sources_are_typed_case_scoped_and_tamper_evident(self):
  cid=self.client.post('/api/cases',json={'name':'合成元数据'}).json()['id'];ids=[]
  for bidder in ['甲','乙']:
   pdf=PdfWriter();pdf.add_blank_page(width=100,height=100);pdf.add_metadata({'/Author':'Synthetic Author'});buf=io.BytesIO();pdf.write(buf)
   name=bidder+'.pdf';up=self.client.post(f'/api/cases/{cid}/files',files={'files':(name,buf.getvalue(),'application/pdf')});self.assertNotIn('error',up.json()[0]);fid=next(f['id'] for f in self.client.get(f'/api/cases/{cid}').json()['files'] if f['name']==name);ids.append(fid)
   self.client.put(f'/api/cases/{cid}/files/{fid}/role',json={'role':'bid','bidder_id':bidder})
  screen=self.client.post(f'/api/cases/{cid}/screen');self.assertEqual(screen.status_code,200,screen.text)
  group=next(g for g in screen.json()['results'] if g['tool']=='compare_file_metadata');self.assertTrue(any(c['field']=='author' for c in group['findings_candidates']));eid=group['evidence_ids'][0]
  self.assertEqual(self.client.get(f'/api/cases/{cid}/evidence/{eid}').json()['source_type'],'declared_file_metadata')
  other=self.client.post('/api/cases',json={'name':'隔离'}).json()['id'];self.assertEqual(self.client.get(f'/api/cases/{other}/evidence/{eid}').status_code,404)
  from backend.agent import store
  import backend.agent.graph as graph
  rid=store.create(cid);script=[{'tool':'inspect_evidence','evidence_id':eid},{'tool':'finish'},{'tool':'compare_file_metadata'},{'claims':[{'text':'文件声明元数据一致需复核','evidence_ids':[eid]}],'missing':[]}]
  with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic-test'}),patch.object(graph,'call_json',side_effect=component_model):result=graph.run_graph(rid)
  self.assertTrue(result['final']['counter_tools_completed']);self.assertEqual(store.run_row(rid)['status'],'completed')
  report=self.client.post(f'/api/cases/{cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
  (self.root/'data'/ids[0]).unlink();self.assertEqual(self.client.post(f'/api/cases/{cid}/reports',json={'synthetic':True}).status_code,409)

 def test_different_or_missing_author_does_not_match(self):
  cid=self.client.post('/api/cases',json={'name':'不同作者'}).json()['id']
  for bidder,author in [('甲','Author A'),('乙','Author B'),('丙',None)]:
   writer=PdfWriter();writer.add_blank_page(width=100,height=100)
   if author:writer.add_metadata({'/Author':author})
   out=io.BytesIO();writer.write(out);name=bidder+'.pdf'
   response=self.client.post(f'/api/cases/{cid}/files',files={'files':(name,out.getvalue(),'application/pdf')});self.assertNotIn('error',response.json()[0]);fid=next(x['id'] for x in self.client.get(f'/api/cases/{cid}').json()['files'] if x['name']==name)
   self.client.put(f'/api/cases/{cid}/files/{fid}/role',json={'role':'bid','bidder_id':bidder})
  result=self.client.post(f'/api/cases/{cid}/screen').json();group=next(g for g in result['results'] if g['tool']=='compare_file_metadata');self.assertFalse(any(x['field']=='author' for x in group['findings_candidates']))
