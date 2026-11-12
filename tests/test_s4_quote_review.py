import io, unittest
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFont
from tests.test_p2_api import P2ApiTests

class QuoteReviewTests(P2ApiTests):
 def setUp(self):
  super().setUp();self.extra=[patch('backend.tools.service.ROOT',self.root),patch('backend.agent.graph.DATA_DIR',self.root/'data')]
  for p in self.extra:p.start()
  from backend.agent.store import initialize_agent
  initialize_agent()
 def tearDown(self):
  for p in self.extra:p.stop()
  super().tearDown()
 def test_confirmation_revision_and_blocking(self):
  cid=self.client.post('/api/cases',json={'name':'合成照片报价'}).json()['id']
  self.client.put(f'/api/cases/{cid}/lot-scope',json={'mode':'single'})
  image=Image.new('RGB',(1800,650),'white');draw=ImageDraw.Draw(image);font=ImageFont.truetype('third_party/fonts/NotoSansSC-Regular.ttf',42)
  for i in range(1,6):draw.text((30,20+i*100),f'{i:02d} 规格 项 数量1 单价{i*100} 币种CNY 含税',fill='black',font=font)
  data=io.BytesIO();image.save(data,format='PNG');raw=data.getvalue()
  ids=[]
  for name,bidder in [('甲.png','甲'),('乙.png','乙')]:
   response=self.client.post(f'/api/cases/{cid}/files',files={'files':(name,raw,'image/png')});self.assertNotIn('error',response.json()[0]);files=self.client.get(f'/api/cases/{cid}').json()['files'];fid=next(x['id'] for x in files if x['name']==name);ids.append(fid)
   self.assertEqual(self.client.put(f'/api/cases/{cid}/files/{fid}/role',json={'role':'quote','bidder_id':bidder}).status_code,200)
  before=self.client.post(f'/api/cases/{cid}/screen').json();q=next(r for r in before['results'] if r['tool']=='analyze_quote_pattern');self.assertEqual(q['status'],'needs_input')
  foreign_sources=self.client.get(f'/api/cases/{cid}/files/{ids[1]}/ocr-quote-sources').json()['sources']
  invalid=self.client.post(f'/api/cases/{cid}/files/{ids[0]}/ocr-quote-reviews',json={'row_id':'bad','status':'draft','fields':{'amount':{'value':'1','evidence_id':foreign_sources[0]['evidence_id']}}});self.assertEqual(invalid.status_code,422)
  for fid in ids:
   sources=self.client.get(f'/api/cases/{cid}/files/{fid}/ocr-quote-sources').json()['sources'];self.assertGreaterEqual(len(sources),5)
   url=f'/api/cases/{cid}/files/{fid}/ocr-quote-reviews'
   bad=self.client.post(url,json={'row_id':'1','status':'confirmed','fields':{}});self.assertEqual(bad.status_code,422)
   for i in range(1,6):
    source=sources[i-1]['evidence_id'];values={'code':f'{i:02d}','spec':'规格','unit':'项','quantity':'1','amount':str(i*100),'currency':'CNY','tax_basis':'含税','price_basis':'unit_price'}
    body={'row_id':str(i),'status':'confirmed','fields':{k:{'value':v,'evidence_id':source} for k,v in values.items()}}
    r=self.client.post(url,json=body);self.assertEqual(r.status_code,200,r.text)
  result=self.client.post(f'/api/cases/{cid}/screen').json();q=next(r for r in result['results'] if r['tool']=='analyze_quote_pattern');self.assertEqual(q['status'],'ok');self.assertEqual(q['metrics']['valid_count'],5);self.assertEqual(q['metrics']['items'][0]['a_amount'],'100');self.assertTrue(q['metrics']['items'][0]['a_field_sources'])
  report=self.client.post(f'/api/cases/{cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text);report_id=report.json()['id'];old_report=self.client.get(f'/api/reports/{report_id}/pdf').content
  from pypdf import PdfReader
  self.assertIn('人工核验报价',''.join(page.extract_text() for page in PdfReader(io.BytesIO(old_report)).pages))
  history=self.client.get(f'/api/cases/{cid}/files/{ids[0]}/ocr-quote-reviews').json()['reviews'];self.assertEqual(len(history),5);self.assertIn('ocr_raw',history[0]['payload']['fields']['amount'])
  body['fields']['amount']['value']='101';r=self.client.post(url,json=body);self.assertEqual(r.status_code,200,r.text);self.assertTrue(self.client.get(f'/api/cases/{cid}/screen/latest').json()['stale'])
  self.assertEqual(self.client.get(f'/api/reports/{report_id}/pdf').content,old_report)
  corrected=self.client.get(f'/api/cases/{cid}/files/{ids[1]}/ocr-quote-reviews').json()['reviews'][-1];self.assertEqual(corrected['payload']['fields']['amount']['value'],'101');self.assertNotEqual(corrected['payload']['fields']['amount']['ocr_raw'],'101')
  newer=self.client.post(f'/api/cases/{cid}/screen').json();q=next(r for r in newer['results'] if r['tool']=='analyze_quote_pattern');self.assertTrue(any('101' in (x['a_amount'],x['b_amount']) for x in q['metrics']['items']))
