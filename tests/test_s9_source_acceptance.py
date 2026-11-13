import copy,io,unittest,zipfile
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from backend.ingestion.structured import parse_structured
from backend.tools.text_sources import prepare_text,normalized_runs,normalize,normalized_characters
from backend.tools.text_compare import compare_documents

TEXT='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'

def attach(parsed,file):
 return [{'text':b['text'],'source':f'{file}:{n}','file_id':file,'location':{k:v for k,v in b.items() if k!='text'}} for n,b in enumerate(parsed['blocks'])]

def docx(xml):
 out=io.BytesIO()
 with zipfile.ZipFile(out,'w') as z:z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+xml+'</w:body></w:document>')
 return out.getvalue()

def paragraph(t):return '<w:p><w:r><w:t>'+t+'</w:t></w:r></w:p>'

def line(text,source,n,**kw):return {'source':source,'text':text,'file_id':kw.pop('file_id','one'),'location':{'line':n,'method':'text',**kw}}

class SourceAcceptance(unittest.TestCase):
 def verify(self,left,right):
  before=copy.deepcopy([left,right]);result=compare_documents(left,right,[line('unrelated tender template','t',1,file_id='template')]);self.assertEqual([left,right],before)
  candidate=next(x for x in result.findings_candidates if x.get('cross_block'))
  self.assertGreaterEqual(candidate['length'],30)
  blocks={b['source']:b for b in left+right}
  for side in ('left','right'):
   spans=candidate[side+'_sources'];self.assertEqual(set(s['source'] for s in spans),set(b['source'] for b in (left if side=='left' else right)))
   restored=''.join(normalize(blocks[s['source']]['text'][s['start']:s['end']])[0] for s in spans)
   self.assertEqual(restored,candidate['text'])
   for s in spans:self.assertEqual(s['block_id'],s['source']);self.assertEqual(s['location'],blocks[s['source']]['location'])
  return result
 def test_real_txt_parser_cross_block_30(self):
  self.verify(attach(parse_structured((TEXT[:15]+'\n'+TEXT[15:]).encode(),'.txt'),'a'),attach(parse_structured((TEXT[:20]+'\n'+TEXT[20:]).encode(),'.txt'),'b'))
 def test_real_docx_parser_cross_paragraph(self):
  self.verify(attach(parse_structured(docx(paragraph(TEXT[:15])+paragraph(TEXT[15:])),'.docx'),'a'),attach(parse_structured(docx(paragraph(TEXT[:20])+paragraph(TEXT[20:])),'.docx'),'b'))
 def test_real_pdf_parser_coordinates(self):
  def pdf(split):
   out=io.BytesIO();c=Canvas(out,pagesize=(600,800));c.setFont('Helvetica',12);c.drawString(50,700,TEXT[:split]);c.drawString(50,684,TEXT[split:]);c.save();return attach(parse_structured(out.getvalue(),'.pdf'),str(split))
  self.verify(pdf(15),pdf(20))
 def test_ocr_parser_output_order_and_provenance(self):
  image=io.BytesIO();Image.new('RGB',(600,200),'white').save(image,format='PNG')
  result=SimpleNamespace(txts=[TEXT[:15],TEXT[15:]],boxes=[[[50,40],[250,40],[250,60],[50,60]],[[50,65],[300,65],[300,85],[50,85]]])
  with patch('backend.ingestion.structured._recognize',return_value=result):parsed=parse_structured(image.getvalue(),'.png')
  self.verify(attach(parsed,'a'),attach(parsed,'b'))
 def test_unicode_equivalence_and_composed_raw_span(self):
  value='Ａ ㍿ E\u0301 İ 가 ｶﾞ';items=list(normalized_characters(value))
  self.assertEqual(''.join(x[0] for x in items),'a株式会社éi̇가ガ')
  run=normalized_runs([line(value,'s',1)])[0];idx=run.text.index('é');span=run.locate(idx,idx+1)[0];self.assertEqual(value[span['start']:span['end']],'E\u0301')
  self.assertEqual(normalize('É')[0],normalize('E\u0301')[0])
 def test_exact_threshold_and_short_fragment_chain(self):
  blocks=[line(c,str(i),i+1) for i,c in enumerate(TEXT[:30])]
  self.verify(blocks,[line(TEXT[:15],'b0',1,file_id='b'),line(TEXT[15:30],'b1',2,file_id='b')])
  r=compare_documents([line(TEXT[:14],'a',1),line(TEXT[14:29],'a2',2)],[line(TEXT,'b',1)],[line('unrelated','t',1)])
  self.assertFalse(r.findings_candidates)
 def test_page_file_unknown_and_column_boundaries(self):
  cases=[([line(TEXT[:15],'a',1,page=1),line(TEXT[15:],'b',2,page=2)],'page_boundary'),([line(TEXT[:15],'a',1,file_id='a'),line(TEXT[15:],'b',2,file_id='b')],'file_boundary'),([line(TEXT[:15],'a',1),line(TEXT[15:],'b',3)],'unverified_reading_order')]
  for blocks,reason in cases:
   prepared=prepare_text(blocks);self.assertEqual(len(prepared['runs']),2);self.assertEqual(prepared['boundaries'][0]['reason'],reason)
   r=compare_documents(blocks,[line(TEXT,'other',1)],[line('unrelated','t',1)]);self.assertFalse(r.findings_candidates);self.assertTrue(r.coverage['source_boundaries']['a'])
  blocks=[{'source':str(i),'text':TEXT[:15] if i==0 else TEXT[15:],'location':{'page':1,'method':'ocr','bbox':box}} for i,box in enumerate([[.1,.2,.4,.23],[.6,.2,.9,.23]])]
  self.assertEqual(len(normalized_runs(blocks)),2)
 def test_docx_page_breaks_and_table_cells_fence(self):
  xml='<w:p><w:r><w:t>'+TEXT[:15]+'</w:t><w:br w:type="page"/><w:t>'+TEXT[15:]+'</w:t></w:r></w:p>'
  blocks=attach(parse_structured(docx(xml),'.docx'),'a');self.assertEqual(prepare_text(blocks)['boundaries'][0]['reason'],'page_boundary');self.assertEqual(len(normalized_runs(blocks)),2)
  table='<w:tbl><w:tr><w:tc>'+paragraph(TEXT[:15])+'</w:tc><w:tc>'+paragraph(TEXT[15:])+'</w:tc></w:tr></w:tbl>'
  blocks=attach(parse_structured(docx(table),'.docx'),'a');self.assertEqual(len(normalized_runs(blocks)),2);self.assertEqual(prepare_text(blocks)['boundaries'][0]['reason'],'table_cell_boundary')
 def test_repeated_headers_do_not_delete_same_body(self):
  blocks=[line(TEXT,'h',1,role='header'),line(TEXT,'body',2),line(TEXT,'f',3,role='footer')]
  prepared=prepare_text(blocks);self.assertEqual(len(prepared['runs']),3);self.assertEqual(len(prepared['marks']),2);self.assertFalse(prepared['exclusions'])
  blocks[0]['location']['exclude_from_comparison']=True;prepared=prepare_text(blocks);self.assertEqual(prepared['exclusions'][0]['source'],'h');self.assertTrue(any(r.origins[0].source=='body' for r in prepared['runs']))
 def test_margin_text_kept_and_legacy_docx_warned(self):
  block={'source':'h','text':TEXT,'location':{'page':1,'method':'pdf_text','bbox':[.1,.01,.6,.03]}}
  p=prepare_text([block]);self.assertEqual(len(p['marks']),1);self.assertEqual(p['runs'][0].text,TEXT.lower());self.assertFalse(p['exclusions'])
  blocks=[line(TEXT[:15],'a',1,method='docx_text'),line(TEXT[15:],'b',2,method='docx_text')]
  self.assertEqual(prepare_text(blocks)['boundaries'][0]['reason'],'unverified_docx_page_boundaries')

 def test_combining_character_across_trusted_blocks(self):
  blocks=[line('E','a',1),line('\u0301','b',2)]
  run=normalized_runs(blocks)[0];self.assertEqual(run.text,'é');spans=run.locate(0,1)
  self.assertEqual([(s['source'],s['start'],s['end']) for s in spans],[('a',0,1),('b',0,1)])
