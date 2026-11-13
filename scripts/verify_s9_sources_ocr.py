"""One bounded real OCR check on a generated clean two-line image, no API calls."""
import io,json,time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from backend.ingestion import structured
from backend.tools.text_sources import prepare_text
from backend.tools.text_compare import compare_documents

def main():
 im=Image.new('RGB',(1000,180),'white');draw=ImageDraw.Draw(im)
 font=ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf',28)
 for i,text in enumerate(['Evidence mapping kept','Original sources retained']):draw.text((40,30+55*i),text,font=font,fill='black')
 b=io.BytesIO();im.save(b,format='PNG');start=time.perf_counter();parsed=structured.parse_image(b.getvalue(),'.png')
 def attach(file):return [{'source':file+str(i),'file_id':file,'text':v['text'],'location':{k:x for k,x in v.items() if k!='text'}} for i,v in enumerate(parsed['blocks'])]
 a=attach('a');p=prepare_text(a);result=compare_documents(a,attach('b'),[{'source':'t','text':'different template'}]);cross=[m for m in result.findings_candidates if m.get('cross_block')]
 assert cross and len(cross[0]['sources'])>=4,'Expected two-line source mapping'
 Path('artifacts/s9-1').mkdir(exist_ok=True)
 Path('artifacts/s9-1/live-ocr.json').write_text(json.dumps({'seconds':time.perf_counter()-start,'blocks':parsed['blocks'],'boundaries':p['boundaries'],'cross_candidates':cross,'notice':'Clean synthetic image only; not broad OCR accuracy or arbitrary layout validation'},ensure_ascii=False,indent=2))
 print('Real OCR source check passed:',len(a),'blocks')
if __name__=='__main__':main()
