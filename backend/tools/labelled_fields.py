"""Read adjacent PDF label/value rectangles without changing stored sources."""
import re

def field_blocks(blocks):
 for i,block in enumerate(blocks):
  yield block
  if i+1==len(blocks) or not re.fullmatch(r'[\u4e00-\u9fff]{2,16}\s*[:：]',block.get('text','').strip()):continue
  other=blocks[i+1];a=block.get('location',{});b=other.get('location',{})
  x,y=a.get('bbox'),b.get('bbox')
  if a.get('page') is None or a.get('page')!=b.get('page') or not x or not y:continue
  overlap=min(x[3],y[3])-max(x[1],y[1]);height=min(x[3]-x[1],y[3]-y[1])
  if height<=0 or overlap<.7*height or not -.002<=y[0]-x[2]<=.08:continue
  if a.get('method')!=b.get('method') or any(f in a.get('quality_flags',[])+b.get('quality_flags',[]) for f in ('rotated_page_coordinates_unverified','no_coordinates')):continue
  yield {**other,'text':block['text']+other['text'],'_label_sources':[block['source']],'_label_prefix':len(block['text'])}
