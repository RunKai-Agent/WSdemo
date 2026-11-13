import unittest
import test_p3_api as base_api
from backend.tools.text_sources import normalize

class SourceApiAcceptance(unittest.TestCase):
 setUp=base_api.P3ApiTests.setUp
 tearDown=base_api.P3ApiTests.tearDown
 add=base_api.P3ApiTests.add
 def test_upload_screen_all_sources_resolve_and_ids_stable(self):
  text='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
  self.add('template.txt','Unrelated tender requirements','tender_template')
  a=self.add('a.txt',text[:15]+'\n'+text[15:],'bid','A');b=self.add('b.txt',text[:20]+'\n'+text[20:],'bid','B')
  result=self.client.post(f'/api/cases/{self.cid}/screen').json()
  r=next(x for x in result['results'] if x['tool']=='compare_documents');m=next(x for x in r['findings_candidates'] if x.get('cross_block'))
  self.assertEqual(len(m['sources']),4)
  for side,file in [('left',r['inputs']['a']),('right',r['inputs']['b'])]:
   raw=[]
   for span in m[side+'_sources']:
    response=self.client.get(f"/api/cases/{self.cid}/evidence/{span['source']}");self.assertEqual(response.status_code,200)
    e=response.json();self.assertEqual(e['file_id'],file);self.assertEqual(span['file_id'],file);self.assertEqual(span['location'],e['source_location']);raw.append(normalize(e['excerpt'][span['start']:span['end']])[0])
   self.assertEqual(''.join(raw),m['text'])
  again=self.client.post(f'/api/cases/{self.cid}/screen').json();rr=next(x for x in again['results'] if x['tool']=='compare_documents');mm=next(x for x in rr['findings_candidates'] if x.get('cross_block'))
  self.assertEqual(mm['sources'],m['sources'])
 def test_uploaded_pdf_docx_cross_block_evidence(self):
  import io
  from reportlab.pdfgen.canvas import Canvas
  from tests.test_s9_source_acceptance import docx,paragraph
  self.add('template.txt','Unrelated tender requirements','tender_template')
  text='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
  for ext in ('.docx','.pdf'):
   ids=[]
   for index,split in enumerate((15,20)):
    if ext=='.docx':raw=docx(paragraph(text[:split])+paragraph(text[split:]))
    else:
     out=io.BytesIO();canvas=Canvas(out,pagesize=(600,800));canvas.setFont('Helvetica',12);canvas.drawString(50,700,text[:split]);canvas.drawString(50,684,text[split:]);canvas.save();raw=out.getvalue()
    name=str(index)+ext
    response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(name,raw,'application/octet-stream')});self.assertEqual(response.status_code,200);self.assertNotIn('error',response.json()[0])
    file=next(f for f in self.client.get(f'/api/cases/{self.cid}').json()['files'] if f['name']==name)
    ids.append(file['id']);response=self.client.put(f"/api/cases/{self.cid}/files/{file['id']}/role",json={'role':'bid','bidder_id':name});self.assertEqual(response.status_code,200)
   result=self.client.post(f'/api/cases/{self.cid}/screen').json()
   group=next(r for r in result['results'] if r['tool']=='compare_documents' and {r.get('inputs',{}).get('a'),r.get('inputs',{}).get('b')}==set(ids))
   candidate=next(m for m in group['findings_candidates'] if m.get('cross_block'));self.assertEqual(len(candidate['sources']),4)
   for side in ('left','right'):
    for span in candidate[side+'_sources']:
     response=self.client.get(f"/api/cases/{self.cid}/evidence/{span['source']}");self.assertEqual(response.status_code,200);e=response.json()
     self.assertEqual(e['file_id'],span['file_id']);self.assertEqual(e['source_location'],span['location'])
 def test_long_upload_uses_complete_indexed_comparison(self):
  import random
  rng=random.Random(916);long=''.join(chr(rng.randrange(0x4e00,0x7fff)) for _ in range(10000));passage=long[4080:4200]
  self.add('template.txt','Unrelated tender requirements','tender_template');a=self.add('long.txt',long,'bid','A');b=self.add('short.txt',passage,'bid','B')
  response=self.client.post(f'/api/cases/{self.cid}/screen');self.assertEqual(response.status_code,200)
  group=next(r for r in response.json()['results'] if r['tool']=='compare_documents');self.assertEqual(group['status'],'ok');self.assertTrue(group['coverage']['complete']);self.assertTrue(group['findings_candidates']);self.assertTrue(group['metrics']['match_catalogs'])
  for source in group['evidence_ids']:self.assertEqual(self.client.get(f'/api/cases/{self.cid}/evidence/{source}').status_code,200)
