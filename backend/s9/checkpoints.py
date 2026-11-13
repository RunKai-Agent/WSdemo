"""SQLite checkpoint store for resumable, revision-bound screening jobs.

All mutating operations accept a caller-owned connection and commit atomically.
The worker lease token fences late writes after a lease is reclaimed.
"""
import json
import time
import uuid
from contextlib import contextmanager

@contextmanager
def transaction(conn):
    try:yield
    except BaseException:
        conn.rollback();raise
    else:conn.commit()



class LeaseLost(RuntimeError):
    pass


class StaleRevision(RuntimeError):
    pass


def install(conn):
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS s9_jobs (
      id TEXT PRIMARY KEY, case_id TEXT NOT NULL, material_revision INTEGER NOT NULL,
      input_key TEXT NOT NULL, status TEXT NOT NULL, total_batches INTEGER NOT NULL,
      completed_batches INTEGER NOT NULL DEFAULT 0, lease_token TEXT,
      lease_until REAL, cancel_requested INTEGER NOT NULL DEFAULT 0,
      error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE UNIQUE INDEX IF NOT EXISTS s9_one_active_job ON s9_jobs(case_id)
      WHERE status IN ('queued','running','paused');
    CREATE TABLE IF NOT EXISTS s9_batches (
      job_id TEXT NOT NULL, batch_no INTEGER NOT NULL, input_json TEXT NOT NULL,
      result_json TEXT, status TEXT NOT NULL DEFAULT 'queued',
      PRIMARY KEY(job_id,batch_no), FOREIGN KEY(job_id) REFERENCES s9_jobs(id)
    );
    ''')

    extend_schema(conn)

def create_job(conn, case_id, revision, input_key, batches):
    now=time.time(); job_id=uuid.uuid4().hex
    encoded=[json.dumps(batch,ensure_ascii=False,sort_keys=True,separators=(',',':')) for batch in batches]
    if not encoded:
        raise ValueError('job requires at least one batch')
    with transaction(conn):
        conn.execute('INSERT INTO s9_jobs(id,case_id,material_revision,input_key,status,total_batches,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                     (job_id,case_id,revision,input_key,'queued',len(encoded),now,now))
        conn.executemany('INSERT INTO s9_batches(job_id,batch_no,input_json) VALUES(?,?,?)',
                         ((job_id,n,value) for n,value in enumerate(encoded)))
    return job_id


def claim(conn, job_id, lease_seconds=60, now=None):
    now=time.time() if now is None else now
    token=uuid.uuid4().hex
    with transaction(conn):
        changed=conn.execute('''UPDATE s9_jobs SET status='running',lease_token=?,lease_until=?,updated_at=?
          WHERE id=? AND cancel_requested=0 AND (status='queued' OR (status='running' AND lease_until<?))''',
          (token,now+lease_seconds,now,job_id,now)).rowcount
    return token if changed else None


def heartbeat(conn, job_id, token, lease_seconds=60, now=None):
    now=time.time() if now is None else now
    with transaction(conn):
        changed=conn.execute("UPDATE s9_jobs SET lease_until=?,updated_at=? WHERE id=? AND status='running' AND lease_token=? AND lease_until>=?",(now+lease_seconds,now,job_id,token,now)).rowcount
    if not changed:
        raise LeaseLost(job_id)


def next_batch(conn, job_id, token, now=None):
    now=time.time() if now is None else now
    job=conn.execute("SELECT cancel_requested FROM s9_jobs WHERE id=? AND status='running' AND lease_token=? AND lease_until>=?",(job_id,token,now)).fetchone()
    if job is None:
        raise LeaseLost(job_id)
    if job[0]:
        return None
    row=conn.execute("SELECT batch_no,input_json FROM s9_batches WHERE job_id=? AND status='queued' ORDER BY batch_no LIMIT 1",(job_id,)).fetchone()
    return (row[0],json.loads(row[1])) if row else None


def finish_batch(conn, job_id, token, number, result, current_revision, now=None, auto_complete=True):
    now=time.time() if now is None else now
    payload=json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    with transaction(conn):
        # First write acquires SQLite's write lock before checking the lease.
        valid=conn.execute("UPDATE s9_jobs SET updated_at=? WHERE id=? AND status='running' AND lease_token=? AND lease_until>=? AND cancel_requested=0",(now,job_id,token,now)).rowcount
        if not valid:
            raise LeaseLost(job_id)
        revision,case_id=conn.execute('SELECT material_revision,case_id FROM s9_jobs WHERE id=?',(job_id,)).fetchone()
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_revisions'").fetchone():
            row=conn.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
            if not row or row[0]!=revision:
                raise StaleRevision(job_id)
        if revision!=current_revision:
            raise StaleRevision(job_id)
        changed=conn.execute("UPDATE s9_batches SET status='done',result_json=?,summary_json=? WHERE job_id=? AND batch_no=? AND status='queued'",(payload,json.dumps(batch_summary(result),ensure_ascii=False),job_id,number)).rowcount
        if changed:
            conn.execute('UPDATE s9_jobs SET completed_batches=completed_batches+1 WHERE id=?',(job_id,))
        else:
            row=conn.execute('SELECT result_json FROM s9_batches WHERE job_id=? AND batch_no=? AND status=\'done\'',(job_id,number)).fetchone()
            if row is None or row[0]!=payload:
                raise ValueError('batch missing or replay differs')
        if auto_complete:conn.execute("UPDATE s9_jobs SET status='completed',lease_token=NULL,lease_until=NULL WHERE id=? AND completed_batches=total_batches",(job_id,))


def cancel(conn, job_id, terminal=False):
    with transaction(conn):
        conn.execute("UPDATE s9_jobs SET cancel_requested=1,status='paused',lease_token=NULL,lease_until=NULL,updated_at=? WHERE id=? AND status IN ('queued','running')",(time.time(),job_id))
        if terminal:conn.execute("UPDATE s9_jobs SET status='cancelled' WHERE id=? AND status='paused'",(job_id,))


def resume(conn, job_id):
    with transaction(conn):
        return bool(conn.execute("UPDATE s9_jobs SET status='queued',cancel_requested=0,updated_at=? WHERE id=? AND status IN ('paused','cancelled','failed')",(time.time(),job_id)).rowcount)


def extend_schema(conn):
    from backend.s9.payloads import install
    install(conn)
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS s9_pair_results(dependency_key TEXT PRIMARY KEY,result_json TEXT NOT NULL,created_at REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS s9_publications(job_id TEXT PRIMARY KEY,screen_id TEXT NOT NULL UNIQUE);
    ''')
    conn.execute('CREATE INDEX IF NOT EXISTS s9_batch_pending ON s9_batches(job_id,status,batch_no)')
    batch_columns={r[1] for r in conn.execute('PRAGMA table_info(s9_batches)')}
    if 'summary_json' not in batch_columns:conn.execute('ALTER TABLE s9_batches ADD COLUMN summary_json TEXT')
    columns={r[1] for r in conn.execute('PRAGMA table_info(s9_jobs)')}
    for name in ('result_json','rules_key','manifest_json'):
        if name not in columns:conn.execute('ALTER TABLE s9_jobs ADD COLUMN '+name+' TEXT')
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_revisions'").fetchone():
        conn.executescript('''
        CREATE TRIGGER IF NOT EXISTS invalidate_s9_jobs AFTER UPDATE OF revision ON case_revisions WHEN NEW.revision<>OLD.revision BEGIN
          UPDATE s9_jobs SET status='failed',error='materials_changed',lease_token=NULL,lease_until=NULL
          WHERE case_id=NEW.case_id AND material_revision<>NEW.revision AND status IN ('queued','running','paused');
        END;
        ''')

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='screen_runs'").fetchone():
        columns={r[1] for r in conn.execute('PRAGMA table_info(screen_runs)')}
        if 'snapshot_key' not in columns:conn.execute('ALTER TABLE screen_runs ADD COLUMN snapshot_key TEXT')
        conn.execute('CREATE INDEX IF NOT EXISTS screen_snapshot_key ON screen_runs(case_id,snapshot_key)')


def batch_summary(result):
    return {'tool':result.get('tool'),'status':result.get('status'),'version':result.get('version'),'inputs':result.get('inputs',{}),
      'verified_candidate_count':len(result.get('findings_candidates',[])),
      'coverage':{'complete':result.get('coverage',{}).get('complete',True),'exact_catalogs_checked':result.get('coverage',{}).get('exact_catalogs_checked')},
      'metrics':{k:result['metrics'][k] for k in ('a','b') if isinstance(result.get('metrics',{}).get(k),dict)},'_progress_stub':True}
