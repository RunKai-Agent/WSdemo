"""Append-only human quote-basis confirmations as case-scoped sources."""
import re,hashlib
from backend.db import db

def source_id(value):return 'annotation:quote_basis:'+str(value)
def read(case_id,eid):
 match=re.fullmatch(r'annotation:quote_basis:(\d+)',eid)
 if not match:return None
 with db() as c:
  r=c.execute('SELECT q.id,q.file_id,q.basis,q.revision,f.name,f.sha,m.role,m.bidder_id FROM quote_basis_history q JOIN files f ON f.id=q.file_id JOIN document_metadata m ON m.file_id=f.id WHERE q.id=? AND q.case_id=? AND f.case_id=?',(int(match[1]),case_id,case_id)).fetchone()
  latest=c.execute('SELECT id FROM quote_basis_history WHERE file_id=? ORDER BY id DESC LIMIT 1',(r['file_id'],)).fetchone() if r else None
 if not r or r['role']!='quote' or r['basis'] not in ('unit_price','line_total'):return None
 from backend.agent.graph import DATA_DIR
 from backend.ingestion.limits import file_valid
 path=DATA_DIR/r['file_id']
 if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(DATA_DIR.resolve()) or not file_valid(path,r['sha']):return None
 return {'id':eid,'source_type':'manual_material_annotation','file_id':r['file_id'],'name':r['name'],'data':{'bidder_id':r['bidder_id'],'price_basis':r['basis'],'price_basis_label':'单价' if r['basis']=='unit_price' else '合价','material_revision':r['revision'],'is_current':latest['id']==r['id'],'confirmation_method':'操作人员在材料标注中确认报价口径'}}
