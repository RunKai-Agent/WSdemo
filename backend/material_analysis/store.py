"""Append-only evidence/publications; jobs are tied to complete material manifests."""
from backend.ingestion.limits import file_hash
import hashlib,json,time,uuid
from collections import OrderedDict
from pathlib import Path
from backend.db import db
VERSION='material-analysis-v8-structure-segments'
def segment_profile():
 import os
 profile=os.getenv('BIAOZHENG_SEGMENTATION')
 return {'legacy':'legacy-220','structure-v7':'material-analysis-v7-structure-segments'}.get(profile,VERSION)
_file_checks=OrderedDict()
def file_valid(path,sha):
 try:
  st=path.stat();key=(str(path),sha,st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
  if path.is_symlink() or not path.is_file():return False
  if key not in _file_checks:_file_checks[key]=file_hash(path)==sha
  while len(_file_checks)>512:_file_checks.popitem(last=False)
  return _file_checks[key]
 except OSError:return False
def dumps(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(value):return hashlib.sha256(dumps(value).encode()).hexdigest()
def install():
 with db() as c:c.executescript('''
 CREATE TABLE IF NOT EXISTS material_analysis_jobs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,revision INTEGER NOT NULL,input_key TEXT NOT NULL,manifest_json TEXT NOT NULL,status TEXT NOT NULL,phase TEXT NOT NULL DEFAULT 'index',progress INTEGER NOT NULL DEFAULT 0,error TEXT,coverage_json TEXT NOT NULL DEFAULT '{}',created REAL NOT NULL,updated REAL NOT NULL);
 CREATE UNIQUE INDEX IF NOT EXISTS material_analysis_active ON material_analysis_jobs(case_id) WHERE status IN ('queued','running');
 CREATE TABLE IF NOT EXISTS material_sources(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,file_id TEXT NOT NULL,revision INTEGER NOT NULL,kind TEXT NOT NULL,file_sha TEXT NOT NULL,payload_json TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS material_sources_lookup ON material_sources(case_id,revision,file_id);
 CREATE TABLE IF NOT EXISTS material_index_versions(case_id TEXT NOT NULL,revision INTEGER NOT NULL,version TEXT NOT NULL,PRIMARY KEY(case_id,revision));
 CREATE TABLE IF NOT EXISTS material_vectors(model_key TEXT NOT NULL,text_hash TEXT NOT NULL,vector BLOB NOT NULL,PRIMARY KEY(model_key,text_hash));
 CREATE TABLE IF NOT EXISTS material_publications(sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,stable_key TEXT NOT NULL,case_id TEXT NOT NULL,revision INTEGER NOT NULL,input_key TEXT NOT NULL,kind TEXT NOT NULL,state TEXT NOT NULL,origin TEXT NOT NULL,run_id TEXT,payload_json TEXT NOT NULL,evidence_json TEXT NOT NULL,created REAL NOT NULL);
 CREATE INDEX IF NOT EXISTS material_publication_lookup ON material_publications(case_id,revision,stable_key,sequence);
 CREATE INDEX IF NOT EXISTS material_publication_current ON material_publications(case_id,revision,input_key,stable_key,sequence);
 CREATE TABLE IF NOT EXISTS material_explorations(run_id TEXT PRIMARY KEY,input_key TEXT NOT NULL,result_json TEXT NOT NULL);
 ''')
def manifest(case_id):
 from backend.s9.jobs import snapshot
 from backend.material_analysis.semantic import MODEL_KEY
 with db() as c:value=snapshot(c,case_id)
 return {**value,'analysis_version':VERSION,'segment_profile':segment_profile(),'semantic_model':MODEL_KEY}
def source(case_id,revision,file,kind,payload):
 value=[case_id,revision,file['id'],file['sha'],kind,payload];ident='material:'+digest(value)[:32]
 from contextlib import nullcontext
 from .batch import current
 batch=current(case_id,revision)
 with (nullcontext(batch['connection']) if batch else db()) as c:
  c.execute('INSERT OR IGNORE INTO material_sources VALUES(?,?,?,?,?,?,?)',(ident,case_id,file['id'],revision,kind,file['sha'],dumps(payload)))
  if batch:
   batch['writes']+=1
   if batch['writes']%32==0:c.commit()
 return ident

def read_source(case_id,ident,check=True):
 from .verification import cached,remember
 prior=cached(case_id,ident) if check else None
 if prior is not None:return prior
 from backend.tools.source_verification import connection
 from .batch import current
 from contextlib import nullcontext
 batch=current(case_id)
 with (nullcontext(batch['connection']) if batch else connection()) as c:
  row=c.execute('SELECT s.*,f.name FROM material_sources s JOIN files f ON f.id=s.file_id AND f.case_id=s.case_id WHERE s.id=? AND s.case_id=?',(ident,case_id)).fetchone()
 if not row:raise LookupError('原文来源不存在')
 value=dict(row);payload=json.loads(value.pop('payload_json'));value['payload']=payload
 if check:
  from backend.db import database
  path=Path(database.DATA_DIR)/value['file_id']
  if not file_valid(path,value['file_sha']):raise ValueError('原件校验失败')
  expected='material:'+digest([case_id,value['revision'],value['file_id'],value['file_sha'],value['kind'],payload])[:32]
  if expected!=ident:raise ValueError('来源记录校验失败')
  if value['kind']=='relation':
   for ref in payload.get('parents',[]):
    if ref==ident or not verify(case_id,ref):raise ValueError('关联来源校验失败')
  if value['kind']=='region':
   image=Path(database.DATA_DIR)/'material-regions'/payload['image_hash']
   if not file_valid(image,payload['image_hash']):raise ValueError('区域缓存校验失败')
 if check:remember(case_id,ident,value)
 return value

def verify(case_id,ident):
 try:
  from .verification import known,remember
  if known(case_id,ident):return True
  value=read_source(case_id,ident);remember(case_id,ident,value);return True
 except (OSError,ValueError,LookupError):return False

def text(case_id,ident):
 value=read_source(case_id,ident);p=value['payload']
 if value['kind']=='text':
  from backend.tools.redaction import redact_identifiers
  return redact_identifiers(p['text'])
 return p.get('record','图像区域来源，需对照原件查看；不是文字原文。')

def source_signature(case_id,eid):
 if not eid.startswith('material:'):return eid
 value=read_source(case_id,eid);p=value['payload']
 if value['kind']=='text':return digest([p.get('parent'),p.get('offset',0),p.get('text','')])
 if value['kind']=='relation':return digest(['relation',sorted(source_signature(case_id,e) for e in p.get('parents',[])),p.get('record')])
 return digest([value['file_id'],value['file_sha'],value['kind'],p.get('page'),p.get('bbox'),p.get('image_hash')])

def publish(case_id,revision,input_key,kind,payload,evidence,state='candidate',origin='screen',run_id=None,stable_key=None,_group_decision=None):
 if not evidence or not all(verify(case_id,e) if e.startswith('material:') else __import__('backend.agent.graph',fromlist=['verify_id']).verify_id(case_id,e,{}) for e in evidence):raise ValueError('invalid_evidence_reference')
 from backend.material_analysis import adjudication,index
 from .batch import current
 batch=current(case_id,revision)
 templates=batch['refs'] if batch else [s['id'] for s in index.items(case_id,revision,'text') if s['role']=='tender_template']
 if _group_decision is not None:
  if _group_decision.get('version')!=adjudication.VERSION or _group_decision.get('decision') not in ('explained','insufficient','incomplete') or not set(_group_decision.get('evidence_ids',[]))<=set(evidence):raise ValueError('invalid_group_judgment')
  decision=_group_decision
 else:decision=adjudication.evaluate(case_id,evidence,kind,payload,templates)
 proposed=payload.get('agent_judgment',{})
 if origin=='agent' and proposed.get('version')==adjudication.VERSION and set(proposed.get('evidence_ids',[]))<=set(evidence):decision=proposed
 payload={**payload,'judgment':decision}
 if decision['decision']=='risk':
  evidence=list(dict.fromkeys([*evidence,*decision.get('evidence_ids',[])]));state='supported' if state=='supported' else 'clue'
 elif decision['decision']=='explained':state='explained'
 elif decision['decision']=='needs_materials':state='needs_materials'
 elif state=='supported':state='fact_supported'
 elif state not in ('candidate','incomplete'):state='candidate'
 signatures=[source_signature(case_id,eid) for eid in evidence]
 stable_key=stable_key or digest([kind,sorted(signatures),payload.get('question',payload.get('title'))])[:32]
 ident=digest([stable_key,revision,input_key,state,payload,evidence,origin,run_id])[:32]
 from contextlib import nullcontext
 with (nullcontext(batch['connection']) if batch else db()) as c:
  current_revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if not current_revision or current_revision[0]!=revision:raise InterruptedError('materials_changed')
  c.execute('INSERT OR IGNORE INTO material_publications(id,stable_key,case_id,revision,input_key,kind,state,origin,run_id,payload_json,evidence_json,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(ident,stable_key,case_id,revision,input_key,kind,state,origin,run_id,dumps(payload),dumps(evidence),time.time()))
  if batch:
   batch['writes']+=1
   if batch['writes']%32==0:c.commit()
 return ident

def current(case_id,input_key=None,include_history=False,migration_key=None):
 install()
 with db() as c:
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if not rev:raise LookupError('项目不存在')
  filters='';args=[case_id]
  if not include_history:
   filters+=' AND p.revision=?';args.append(rev[0])
   if input_key:filters+=' AND p.input_key=?';args.append(input_key)
  migration=" AND (p.input_key=? OR p.kind<>'semantic' OR p.origin='agent' OR p.state IN ('clue','supported','needs_materials') OR json_extract(p.payload_json,'$.judgment.decision') IS NULL OR json_extract(p.payload_json,'$.judgment.decision') IN ('risk','needs_materials'))" if migration_key else ''
  if migration_key:args.append(migration_key)
  rows=c.execute('SELECT * FROM material_publications p WHERE p.case_id=?'+filters+migration+' AND p.sequence=(SELECT MAX(q.sequence) FROM material_publications q WHERE q.case_id=p.case_id AND q.stable_key=p.stable_key AND q.revision=p.revision AND q.input_key=p.input_key) ORDER BY sequence DESC',args).fetchall()
  result=[]
  for row in rows:
   item=dict(row);item['payload']=json.loads(item.pop('payload_json'));item['evidence_ids']=json.loads(item.pop('evidence_json'));item['stale']=item['revision']!=rev[0] or bool(input_key and item['input_key']!=input_key)
   item['reviews']=[dict(r) for r in c.execute('SELECT id,decision,note,created_at FROM finding_reviews WHERE version_id=? ORDER BY rowid',(item['id'],))]
   if not item['stale'] or include_history:result.append(item)
 return result

def screening_risk_keys(case_id,revision,input_key=None):
 with db() as c:
  if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='material_publications'").fetchone():
   return set()
  query="""SELECT DISTINCT json_extract(payload_json,'$.judgment.fact_key')
   FROM material_publications WHERE case_id=? AND revision=? AND origin='screen'
   AND json_extract(payload_json,'$.judgment.decision')='risk'
   AND json_extract(payload_json,'$.reclassified_from') IS NULL"""
  args=[case_id,revision]
  if input_key:
   query+=' AND input_key=?'
   args.append(input_key)
  return {row[0] for row in c.execute(query,args) if row[0]}

def version_item(row,c):
 p=json.loads(row['payload_json']);refs=json.loads(row['evidence_json'])
 from backend.material_analysis.presentation import prose
 return {'id':row['id'],'finding_id':row['stable_key'],'case_id':row['case_id'],'kind':'material_analysis','material_revision':row['revision'],'status':row['state'],'evidence_ids':refs,'detail':{'title':prose(p.get('title','材料核查')),'reason':prose(p.get('reason','')),'contract_version':VERSION,'sources':refs},'reviews':[dict(r) for r in c.execute('SELECT id,decision,note,created_at FROM finding_reviews WHERE version_id=? ORDER BY rowid',(row['id'],))],'contract_version':VERSION}

def publication_stamp(c,cid):
 if not c.execute("SELECT 1 FROM sqlite_master WHERE name='material_publications'").fetchone():return (0,0)
 publication=c.execute('SELECT COALESCE(MAX(sequence),0) FROM material_publications WHERE case_id=?',(cid,)).fetchone()[0]
 review=c.execute('SELECT COALESCE(MAX(r.rowid),0) FROM finding_reviews r JOIN material_publications p ON p.id=r.version_id WHERE p.case_id=?',(cid,)).fetchone()[0]
 return publication,review
