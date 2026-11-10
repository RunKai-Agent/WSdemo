import io
import re
import unittest
from PIL import Image,ImageDraw,ImageFont
from openpyxl import Workbook
from backend.ingestion.structured import parse_structured

LINES=['项目名称为城市道路建设工程','投标单位应提供有效营业执照','施工现场实行封闭安全管理','工程质量应符合国家验收标准','材料进场必须进行质量检验','项目经理负责现场协调工作','施工人员进入现场佩戴安全帽','计划工期为一百二十个日历天','投标报价应包含全部施工费用','各单位须按规定提交保证金']

def distance(a,b):
 prev=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  cur=[i]
  for j,y in enumerate(b,1):cur.append(min(cur[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
  prev=cur
 return prev[-1]

class StructuredParserTests(unittest.TestCase):
 def test_chinese_scan_character_error_and_positions(self):
  from pathlib import Path
  raw=(Path(__file__).resolve().parent.parent/'fixtures/demo/p2/frozen-scan.pdf').read_bytes()
  result=parse_structured(raw,'.pdf');got=''.join(b['text'] for b in result['blocks'])
  expected=''.join(LINES); normalize=lambda s:re.sub(r'[\s，。,.]','',s)
  cer=distance(normalize(expected),normalize(got))/len(normalize(expected))
  self.assertLessEqual(cer,0.05,f'CER={cer:.3f}; OCR={got}')
  self.assertEqual(len(result['blocks']),10)
  for i,b in enumerate(result['blocks']):
   self.assertEqual(b['page'],1);self.assertEqual(b['method'],'ocr')
   self.assertTrue(0<=b['bbox'][0]<b['bbox'][2]<=1)
   self.assertAlmostEqual(b['bbox'][1],(30+i*90)/1000,delta=0.035)
 def test_excel_cells_and_formula(self):
  wb=Workbook();ws=wb.active;ws.title='报价';ws['A1']='清单';ws['B2']=12345.67;ws['B3']='=B2*2'
  buf=io.BytesIO();wb.save(buf);wb.close();result=parse_structured(buf.getvalue(),'.xlsx')
  cells={x['address']:x for x in result['cells']};self.assertEqual(cells['B2']['value'],'12345.67');self.assertIsNone(cells['B3']['value']);self.assertIn('formula_requires_verification',cells['B3']['quality_flags'])
 def test_csv_fields(self):
  result=parse_structured('编码,报价\nA01,1250.00\n'.encode(),'.csv');cells={(x['row'],x['column']):x for x in result['cells']}
  self.assertEqual(cells[(2,2)]['value'],'1250.00')
