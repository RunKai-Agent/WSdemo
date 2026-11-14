"""Persistent runs, audit events, counters and idempotent tool receipts."""
import json, uuid
from backend.db import db

ACTIVE=('queued','running','waiting_input','recoverable')

def initialize_agent():
 with db() as c:
  c.executescript('''
  CREATE TABLE IF NOT EXISTS agent_task_queue(run_id TEXT NOT NULL,task_id TEXT NOT NULL,ordinal INTEGER NOT NULL,status TEXT NOT NULL,payload_json TEXT NOT NULL,PRIMARY KEY(run_id,task_id));
  CREATE TABLE IF NOT EXISTS agent_model_receipts(run_id TEXT NOT NULL,request_key TEXT NOT NULL,phase TEXT NOT NULL,model TEXT NOT NULL,context_json TEXT NOT NULL,instruction TEXT NOT NULL,response_json TEXT,error_code TEXT,input_tokens INTEGER,output_tokens INTEGER,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(run_id,request_key));
  CREATE TABLE IF NOT EXISTS investigation_assessment_history(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT NOT NULL,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,assessment_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS investigation_assessments(run_id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,assessment_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS agent_runs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,thread_id TEXT NOT NULL UNIQUE,status TEXT NOT NULL,model_calls INTEGER NOT NULL DEFAULT 0,tool_calls INTEGER NOT NULL DEFAULT 0,input_tokens INTEGER NOT NULL DEFAULT 0,output_tokens INTEGER NOT NULL DEFAULT 0,cancel_requested INTEGER NOT NULL DEFAULT 0,screen_json TEXT,final_json TEXT,error_code TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
  CREATE UNIQUE INDEX IF NOT EXISTS one_active_agent_per_case ON agent_runs(case_id) WHERE status IN ('queued','running','waiting_input','recoverable');
  CREATE TABLE IF NOT EXISTS agent_events(run_id TEXT NOT NULL,seq INTEGER NOT NULL,type TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(run_id,seq));
  CREATE TABLE IF NOT EXISTS agent_tool_receipts(run_id TEXT NOT NULL,request_key TEXT NOT NULL,tool_name TEXT NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(run_id,request_key));
  CREATE TRIGGER IF NOT EXISTS invalidate_agent_on_material_change AFTER UPDATE OF revision ON case_revisions WHEN NEW.revision<>OLD.revision BEGIN
    INSERT INTO agent_events(run_id,seq,type,payload)
      SELECT ar.id,COALESCE((SELECT MAX(e.seq) FROM agent_events e WHERE e.run_id=ar.id),0)+1,'partial','{"reason":"materials_changed"}'
      FROM agent_runs ar WHERE ar.case_id=NEW.case_id AND ar.material_revision<>NEW.revision AND ar.status IN ('queued','running','waiting_input','recoverable');
    UPDATE agent_runs SET status='partial',error_code='materials_changed',updated_at=CURRENT_TIMESTAMP
      WHERE case_id=NEW.case_id AND material_revision<>NEW.revision AND status IN ('queued','running','waiting_input','recoverable');
  END;
  ''')
  if 'parent_run_id' not in {r['name'] for r in c.execute('PRAGMA table_info(agent_runs)')}:
   c.execute('ALTER TABLE agent_runs ADD COLUMN parent_run_id TEXT')
  if 'args_json' not in {r['name'] for r in c.execute('PRAGMA table_info(agent_tool_receipts)')}:
   c.execute('ALTER TABLE agent_tool_receipts ADD COLUMN args_json TEXT')

def emit(run_id,kind,payload):
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  seq=c.execute('SELECT COALESCE(MAX(seq),0)+1 FROM agent_events WHERE run_id=?',(run_id,)).fetchone()[0]
  c.execute('INSERT INTO agent_events(run_id,seq,type,payload) VALUES(?,?,?,?)',(run_id,seq,kind,json.dumps(payload,ensure_ascii=False)))

def run_row(run_id):
 with db() as c:r=c.execute('SELECT * FROM agent_runs WHERE id=?',(run_id,)).fetchone()
 return dict(r) if r else None

def update(run_id,**fields):
 allowed={'status','screen_json','final_json','error_code','cancel_requested'}
 if not fields or not set(fields)<=allowed:raise ValueError('invalid run fields')
 with db() as c:c.execute('UPDATE agent_runs SET '+','.join(f'{x}=?' for x in fields)+',updated_at=CURRENT_TIMESTAMP WHERE id=?',(*fields.values(),run_id))

def create(case_id,focus="",evidence_ids=()):
 rid=uuid.uuid4().hex;thread=uuid.uuid4().hex
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if not c.execute('SELECT 1 FROM cases WHERE id=? AND NOT EXISTS (SELECT 1 FROM deleted_cases WHERE case_id=?)',(case_id,case_id)).fetchone():raise LookupError('项目不存在')
  r=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone();revision=r['revision'] if r else 0
  previous=c.execute('SELECT id FROM agent_runs WHERE case_id=? ORDER BY rowid DESC LIMIT 1',(case_id,)).fetchone()
  c.execute('INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status,parent_run_id) VALUES(?,?,?,?,?,?)',(rid,case_id,revision,thread,'queued',previous['id'] if previous else None))
 emit(rid,'status',{'status':'queued','material_revision':revision})
 if focus:emit(rid,'investigation_request',{'focus':focus,'evidence_ids':list(evidence_ids)})
 return rid

def check_run(run_id,ignore_cancel=False):
 r=run_row(run_id)
 if not r:raise LookupError('调查任务不存在')
 if r['cancel_requested'] and not ignore_cancel:raise InterruptedError('cancelled')
 with db() as c:cur=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(r['case_id'],)).fetchone()
 if not cur or cur['revision']!=r['material_revision']:raise InterruptedError('materials_changed')
 if r.get('screen_json'):
  from backend.s9.jobs import rules_key
  bound=json.loads(r['screen_json']).get('input_rules_key')
  if bound and bound!=rules_key():raise InterruptedError('rules_changed')
 return r

def reserve_model(run_id):
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  r=c.execute('SELECT model_calls FROM agent_runs WHERE id=?',(run_id,)).fetchone()
  if not r:raise LookupError('调查任务不存在')
  c.execute('UPDATE agent_runs SET model_calls=model_calls+1 WHERE id=?',(run_id,))

def usage(run_id,metadata):
 meta=metadata or {};i=int(meta.get('input_tokens') or 0);o=int(meta.get('output_tokens') or 0)
 with db() as c:c.execute('UPDATE agent_runs SET input_tokens=input_tokens+?,output_tokens=output_tokens+? WHERE id=?',(i,o,run_id))
 emit(run_id,'usage',{'input_tokens':i,'output_tokens':o})

def reserve_tool(run_id):
 with db() as c:
  c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT tool_calls FROM agent_runs WHERE id=?',(run_id,)).fetchone()
  if not r:raise LookupError('调查任务不存在')
  c.execute('UPDATE agent_runs SET tool_calls=tool_calls+1 WHERE id=?',(run_id,))

def save_tasks(run_id,tasks):
 with db() as c:
  for i,t in enumerate(tasks):
   c.execute('INSERT INTO agent_task_queue(run_id,task_id,ordinal,status,payload_json) VALUES(?,?,?,?,?) ON CONFLICT(run_id,task_id) DO UPDATE SET status=excluded.status,payload_json=excluded.payload_json',(run_id,t['id'],i,t['status'],json.dumps(t,ensure_ascii=False)))
