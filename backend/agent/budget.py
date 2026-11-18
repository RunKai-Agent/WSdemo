"""Durable conservative reservations; unknown provider usage never becomes free."""
import json,uuid
from backend.db import db
INPUT_LIMIT=16000
OUTPUT_LIMIT=2000
TOKEN_LIMIT=120000
MODEL_LIMIT=20
TOOL_LIMIT=40
def estimate_input(text):
 # Local estimate, not a provider tokenizer. Charge CJK at two tokens per
 # character and other text at its UTF-8 byte size, plus message overhead.
 cjk=sum(0x3400<=ord(char)<=0x9fff for char in text)
 return len(text.encode('utf-8'))-cjk+512

class BudgetStop(RuntimeError):pass

def install(c):
 c.executescript('''CREATE TABLE IF NOT EXISTS agent_budget_batches(run_id TEXT NOT NULL,batch INTEGER NOT NULL,request_key TEXT NOT NULL,PRIMARY KEY(run_id,batch),UNIQUE(run_id,request_key));
 CREATE TABLE IF NOT EXISTS agent_budget_reservations(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,reserved INTEGER NOT NULL,charged INTEGER NOT NULL,state TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);''')

def ensure(c,run_id):
 fresh=c.execute("INSERT OR IGNORE INTO agent_budget_batches VALUES(?,1,'initial')",(run_id,)).rowcount
 if fresh:
  old=c.execute('SELECT input_tokens,output_tokens,model_calls FROM agent_runs WHERE id=?',(run_id,)).fetchone()
  charge=max(old[0]+old[1],old[2]*OUTPUT_LIMIT) if old else 0
  if charge:c.execute("INSERT OR IGNORE INTO agent_budget_reservations VALUES(?,?,?,?,?,CURRENT_TIMESTAMP)",('legacy:'+run_id,run_id,charge,charge,'legacy'))

def reserve(run_id,input_bound,phase=None):
 if input_bound>INPUT_LIMIT:raise BudgetStop('context_limit')
 with db() as c:
  c.execute('BEGIN IMMEDIATE');ensure(c,run_id)
  r=c.execute('SELECT model_calls,input_tokens,output_tokens FROM agent_runs WHERE id=?',(run_id,)).fetchone()
  if not r:raise LookupError('调查不存在')
  batches=c.execute('SELECT count(*) FROM agent_budget_batches WHERE run_id=?',(run_id,)).fetchone()[0]
  used=c.execute('SELECT COALESCE(SUM(charged),0) FROM agent_budget_reservations WHERE run_id=?',(run_id,)).fetchone()[0]
  used=max(used,r['input_tokens']+r['output_tokens'])
  amount=input_bound+OUTPUT_LIMIT
  if phase=='planning' and (r['model_calls']>=MODEL_LIMIT*batches-3 or used+amount+36000>TOKEN_LIMIT*batches):raise BudgetStop('planning_limit')
  if r['model_calls']>=MODEL_LIMIT*batches or used+amount>TOKEN_LIMIT*batches:raise BudgetStop('investigation_limit')
  ident=uuid.uuid4().hex;c.execute("INSERT INTO agent_budget_reservations VALUES(?,?,?,?,?,CURRENT_TIMESTAMP)",(ident,run_id,amount,amount,'uncertain'))
  c.execute('UPDATE agent_runs SET model_calls=model_calls+1 WHERE id=?',(run_id,))
 return ident

def settle(ident,metadata):
 if not metadata or not all(isinstance(metadata.get(k),int) and metadata[k]>=0 for k in ('input_tokens','output_tokens')):return
 with db() as c:c.execute("UPDATE agent_budget_reservations SET charged=?,state='settled' WHERE id=?",(metadata['input_tokens']+metadata['output_tokens'],ident))

def tool(run_id):
 with db() as c:
  c.execute('BEGIN IMMEDIATE');ensure(c,run_id)
  r=c.execute('SELECT tool_calls FROM agent_runs WHERE id=?',(run_id,)).fetchone()
  if not r:raise LookupError('调查不存在')
  batches=c.execute('SELECT count(*) FROM agent_budget_batches WHERE run_id=?',(run_id,)).fetchone()[0]
  if r[0]>=TOOL_LIMIT*batches:raise BudgetStop('investigation_limit')
  c.execute('UPDATE agent_runs SET tool_calls=tool_calls+1 WHERE id=?',(run_id,))

def extend(c,run_id,request_key):
 ensure(c,run_id)
 if not request_key or len(request_key)>100:raise ValueError('invalid continuation')
 if c.execute('SELECT 1 FROM agent_budget_batches WHERE run_id=? AND request_key=?',(run_id,request_key)).fetchone():return False
 batch=c.execute('SELECT count(*)+1 FROM agent_budget_batches WHERE run_id=?',(run_id,)).fetchone()[0]
 c.execute('INSERT INTO agent_budget_batches VALUES(?,?,?)',(run_id,batch,request_key));return True
