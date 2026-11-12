"""Project lot scope: use explicit tender evidence or a user decision, never absence."""
import hashlib,json,re
from backend.config import ROOT
from backend.ingestion.auto_label import LOT

WHOLE_PROJECT='__whole_project__'

def project_scope(c,case_id):
 manual=c.execute('SELECT mode,lot_id FROM project_lot_scope WHERE case_id=?',(case_id,)).fetchone()
 rows=c.execute("SELECT f.id,f.sha,p.blocks_json,p.cells_json,p.quality_json FROM files f JOIN document_metadata m ON m.file_id=f.id JOIN document_parses p ON p.file_id=f.id WHERE f.case_id=? AND m.role='tender_template'",(case_id,)).fetchall()
 ids=set();single=False;multi=False
 for row in rows:
  path=ROOT/'data'/row['id']
  try:
   if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha']:continue
  except OSError:continue
  if 'ocr_requires_review' in json.loads(row['quality_json']):continue
  blocks=json.loads(row['blocks_json']);cells=json.loads(row['cells_json'])
  lines=[b.get('text','') for b in blocks]+[str(x.get('raw','')) for x in cells]
  for line in lines:
   ids.update(m.group(1) for m in LOT.finditer(line))
   if re.search(r'(?:本项目|本次招标|本工程)?(?:不划分|不分)(?:标段|标包)|(?:共|划分为|划分成)\s*[一1]\s*个?(?:标段|标包)',line):single=True
   if re.search(r'(?:共|划分为|划分成)\s*(?:[二三四五六七八九2-9]|[1-9]\d+)\s*个?(?:标段|标包)',line):multi=True
  lookup={(x.get('sheet'),x.get('row'),x.get('column')):x for x in cells}
  for cell in cells:
   col=cell.get('column');value=lookup.get((cell.get('sheet'),cell.get('row'),col+1)) if isinstance(col,int) else None
   if str(cell.get('raw','')).strip().rstrip('：:') in ('标段编号','标段ID','标段号','标包编号') and value and re.fullmatch(r'[A-Za-z0-9\u4e00-\u9fff_-]{1,50}',str(value.get('raw','')).strip()):ids.add(str(value['raw']).strip())
 if len(ids)>1:multi=True
 if manual:
  mode=manual['mode'];lot=manual['lot_id'];origin='manual'
 else:
  mode='conflict' if single and multi else 'multi' if multi else 'single' if single else 'unknown';lot=(next(iter(ids)) if len(ids)==1 else WHOLE_PROJECT) if mode=='single' else '';origin='tender' if mode!='unknown' else 'unknown'
 if mode=='single':
  bound={r['lot_id'] for r in c.execute('SELECT l.lot_id FROM s8_document_lots l WHERE l.case_id=? AND l.id=(SELECT MAX(x.id) FROM s8_document_lots x WHERE x.case_id=l.case_id AND x.file_id=l.file_id)',(case_id,))}
  known=ids|bound
  if multi or len(known)>1 or (lot not in ('',WHOLE_PROJECT) and known and lot not in known):mode='conflict'
  elif lot==WHOLE_PROJECT and len(known)==1:lot=next(iter(known))
 return {'mode':mode,'lot_id':lot,'detected_lots':sorted(ids),'origin':origin}
