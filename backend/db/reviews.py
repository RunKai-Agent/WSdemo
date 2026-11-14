"""Versioned, evidence-backed deterministic findings and human reviews."""
import hashlib,json,uuid
from backend.tools.text_compare import normalize
from backend.s9.payloads import full_text

def install(c):
 c.executescript('''
 CREATE TABLE IF NOT EXISTS investigation_assessment_history(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,assessment_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS investigation_assessments(run_id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,assessment_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS case_findings(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,stable_key TEXT NOT NULL,kind TEXT NOT NULL,UNIQUE(case_id,stable_key));
 CREATE TABLE IF NOT EXISTS case_finding_versions(id TEXT PRIMARY KEY,finding_id TEXT NOT NULL,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,status TEXT NOT NULL,evidence_json TEXT NOT NULL,detail_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(finding_id,material_revision));
 CREATE TABLE IF NOT EXISTS finding_reviews(id TEXT PRIMARY KEY,version_id TEXT NOT NULL,decision TEXT NOT NULL,note TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
 CREATE INDEX IF NOT EXISTS case_finding_lookup ON case_findings(case_id,stable_key);
 ''')

def digest(kind,ids):return hashlib.sha256(json.dumps([kind,sorted(ids)],ensure_ascii=False).encode()).hexdigest()
def prepare_snapshot(c,result):
 case=result['case_id'];revision=result['material_revision'];current={}
 groups=list(result['results'])
 if result.get('contract_version')=='s9-result-v4':
  groups=[g for g in groups if g['tool']!='compare_documents']+[{'tool':'compare_documents','status':'ok','findings_candidates':result.get('text_content_groups',[])}]
 for group in groups:
  if group['status']!='ok' and not (group['tool'] in ('inspect_mixed_documents','screen_bid_handlers','screen_management_members') and group['status']=='partial'):continue
  for item in group['findings_candidates']:
   ids=[item[k] for k in ('left','right') if isinstance(item.get(k),str)]
   ids += [x for x in item.get('sources',[]) if isinstance(x,str)]
   ids += [x for x in item.get('evidence_ids',[]) if isinstance(x,str)]
   for row in item.get('items',[]):
    ids += [row[k] for k in ('a_source','b_source') if row.get(k)]
    ids += [eid for side in ('a_field_sources','b_field_sources') for eid in row.get(side,{}).values()]
   ids=sorted(set(ids))
   if not ids:continue
   key=digest(group['tool'],ids + ([item['content_group_id']] if item.get('contract_version')=='s9-result-v4' and item.get('content_group_id') else []) + ([json.dumps([item.get('roles'),item.get('relation'),item.get('field'),item.get('location'),item.get('subject_type'),item.get('subject_names')],ensure_ascii=False,sort_keys=True)] if group['tool'] in ('screen_bid_handlers','screen_management_members','inspect_mixed_documents') else []));current[key]=(group['tool'],ids,item,'candidate')
 for issue in result.get('assessment',{}).get('issues',[]):
  current['business:'+issue['id']]=('business:'+issue['rule_id'],issue['evidence_ids'],issue,issue['status'])
 # Mark a previous text candidate explained only when both actual excerpts are covered by template exclusions.
 old=c.execute('''SELECT f.stable_key,f.kind,v.evidence_json,v.detail_json FROM case_findings f JOIN case_finding_versions v ON v.id=(SELECT vv.id FROM case_finding_versions vv WHERE vv.finding_id=f.id ORDER BY vv.material_revision DESC LIMIT 1) WHERE f.case_id=?''',(case,)).fetchall()
 for prior in old:
  if prior['stable_key'] in current or prior['kind']!='compare_documents':continue
  ids=json.loads(prior['evidence_json']);detail=json.loads(prior['detail_json']);text=normalize(full_text(detail if detail.get('text') else detail.get('prior',{}),c=c))[0]
  if not text or len(ids)!=2:continue
  for group in result['results']:
   if group['tool']!='compare_documents' or group['status']!='ok':continue
   covered={x.get('document') for x in group.get('exclusions',[]) if text in normalize(full_text(x,result.get('text_objects'),c))[0]}
   if set(ids)<=covered:
    templates=sorted({x['template'] for x in group['exclusions'] if x.get('document') in ids and text in normalize(full_text(x,result.get('text_objects'),c))[0]})
    current[prior['stable_key']]=(prior['kind'],ids,{'prior':detail.get('prior',detail),'template_evidence_ids':templates,'contract_version':detail.get('contract_version',detail.get('prior',{}).get('contract_version','legacy')),'content_group_id':detail.get('content_group_id',detail.get('prior',{}).get('content_group_id'))},'explained');break
 return current

def insert_snapshot(c,result,prepared=None):
 case=result['case_id'];revision=result['material_revision']
 current=prepare_snapshot(c,result) if prepared is None else prepared
 for key,(kind,ids,detail,status) in current.items():
  row=c.execute('SELECT id FROM case_findings WHERE case_id=? AND stable_key=?',(case,key)).fetchone()
  fid=row['id'] if row else uuid.uuid4().hex
  if not row:c.execute('INSERT INTO case_findings VALUES(?,?,?,?)',(fid,case,key,kind))
  c.execute('INSERT OR IGNORE INTO case_finding_versions(id,finding_id,case_id,material_revision,status,evidence_json,detail_json) VALUES(?,?,?,?,?,?,?)',(uuid.uuid4().hex,fid,case,revision,status,json.dumps(ids,ensure_ascii=False),json.dumps(detail,ensure_ascii=False)))
