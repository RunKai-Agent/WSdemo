import io, unittest, re
from pathlib import Path
from PIL import Image
import pypdfium2 as pdfium
from backend.ingestion.structured import parse_structured
from tests.test_p2_api import P2ApiTests
from tests.test_p2_parser import LINES, distance

class ImageParserTests(unittest.TestCase):
 def test_invalid_or_disguised_image(self):
  with self.assertRaises(ValueError):parse_structured(b'not an image','.jpg')
  with self.assertRaises(ValueError):parse_structured(b'<html>not an image</html>','.png')
  # Renamed PNG saved with .jpg extension is safely decoded by actual image format.
  b=io.BytesIO();Image.new('RGB',(200,200),'white').save(b,format='PNG')
  parsed=parse_structured(b.getvalue(),'.jpg');self.assertEqual(parsed['pages'][0]['width'],200)
 def test_mixed_pdf_warns(self):
  from unittest.mock import patch
  from reportlab.pdfgen.canvas import Canvas
  from reportlab.lib.utils import ImageReader
  png=io.BytesIO();Image.new('RGB',(100,100),'white').save(png,format='PNG');png.seek(0)
  out=io.BytesIO();c=Canvas(out);c.drawString(30,800,'Header only');c.drawImage(ImageReader(png),30,300,width=300,height=300);c.save()
  # Solid/non-text embedded images are inspected without false "uncovered" warnings.
  clean=parse_structured(out.getvalue(),'.pdf');self.assertNotIn('mixed_pdf_image_unchecked',clean['quality_flags'])
  # Oversized/unreadable embedded images still emit mixed_pdf_image_unchecked and partial status.
  with patch('backend.ingestion.structured.MAX_IMAGE_PIXELS',100):
   parsed=parse_structured(out.getvalue(),'.pdf');self.assertIn('mixed_pdf_image_unchecked',parsed['quality_flags']);self.assertEqual(parsed['pages'][0]['status'],'partial')
 def test_blurred_image_requires_review(self):
  from PIL import ImageFilter
  with Image.open('fixtures/demo/s3/frozen-photo.png') as image:
   blurred=image.filter(ImageFilter.GaussianBlur(7));buf=io.BytesIO();blurred.save(buf,format='PNG')
  parsed=parse_structured(buf.getvalue(),'.png');self.assertIn('image_quality_unverified',parsed['quality_flags'])
 def test_pixel_limit(self):
  from unittest.mock import patch
  b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
  with patch('backend.ingestion.structured.MAX_IMAGE_PIXELS',100):
   with self.assertRaises(ValueError):parse_structured(b.getvalue(),'.png')
 def test_real_ocr_and_orientation(self):
  doc=pdfium.PdfDocument(str(Path('fixtures/demo/p2/frozen-scan.pdf')));page=doc[0];bitmap=page.render(scale=2);im=bitmap.to_pil();out=io.BytesIO();im.save(out,format='PNG');raw=out.getvalue();bitmap.close();page.close();doc.close()
  result=parse_structured(raw,'.png'); normalize=lambda s:re.sub(r'[\s，。,.]','',s); self.assertLessEqual(distance(normalize(''.join(LINES)),normalize(''.join(b['text'] for b in result['blocks'])))/len(normalize(''.join(LINES))),0.05); self.assertEqual(len(result['blocks']),10);
  for i,block in enumerate(result['blocks']): self.assertAlmostEqual(block['bbox'][1],(30+i*90)/1000,delta=0.035)
  self.assertIn('ocr_requires_review',result['quality_flags']);self.assertTrue(all(len(b['bbox'])==4 and all(0<=x<=1 for x in b['bbox']) for b in result['blocks']))
  rotated=im.transpose(Image.Transpose.ROTATE_90);exif=Image.Exif();exif[274]=6;out=io.BytesIO();rotated.save(out,format='JPEG',exif=exif)
  result=parse_structured(out.getvalue(),'.jpg');self.assertEqual(result['pages'][0]['exif_orientation'],6);self.assertEqual((result['pages'][0]['width'],result['pages'][0]['height']),im.size);self.assertEqual(len(result['blocks']),10)
  for i,block in enumerate(result['blocks']):self.assertAlmostEqual(block['bbox'][1],(30+i*90)/1000,delta=0.035)

class ImageUploadTests(P2ApiTests):
 def test_upload_png_and_preview_original(self):
  cid=self.client.post('/api/cases',json={'name':'图片测试'}).json()['id'];out=io.BytesIO();Image.new('RGB',(300,200),'white').save(out,format='PNG');raw=out.getvalue()
  r=self.client.post('/api/cases/'+cid+'/files',files={'files':('照片.png',raw,'image/png')});self.assertNotIn('error',r.json()[0])
  file=self.client.get('/api/cases/'+cid).json()['files'][0];fid=file['id'];self.assertEqual((self.root/'data'/fid).read_bytes(),raw)
  self.assertEqual(self.client.get(f'/api/files/{fid}/image-preview').headers['content-type'],'image/png');self.assertIn('image_quality_unverified',self.client.get(f'/api/files/{fid}/parse').json()['quality_flags'])
 def test_upload_jpeg_with_exif(self):
  cid=self.client.post('/api/cases',json={'name':'旋转照片'}).json()['id'];out=io.BytesIO();exif=Image.Exif();exif[274]=6;Image.new('RGB',(100,200),'white').save(out,format='JPEG',exif=exif)
  r=self.client.post('/api/cases/'+cid+'/files',files={'files':('photo.jpeg',out.getvalue(),'image/jpeg')});self.assertNotIn('error',r.json()[0]);fid=self.client.get('/api/cases/'+cid).json()['files'][0]['id'];preview=self.client.get(f'/api/files/{fid}/image-preview');self.assertEqual(Image.open(io.BytesIO(preview.content)).size,(200,100))
 def test_invalid_upload_is_failed(self):
  cid=self.client.post('/api/cases',json={'name':'损坏'}).json()['id'];r=self.client.post('/api/cases/'+cid+'/files',files={'files':('bad.jpg',b'invalid','image/jpeg')});self.assertIn('error',r.json()[0]);self.assertEqual(self.client.get('/api/cases/'+cid).json()['parse_jobs'],[])
