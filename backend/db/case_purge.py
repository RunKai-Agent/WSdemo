"""Permanent case removal and retryable cleanup of legacy soft deletions."""
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Lock

from backend.db import database

_purge_lock = Lock()
ACTIVE = {
    's9_jobs': ('queued', 'running', 'paused'),
    'agent_runs': ('queued', 'running', 'waiting_input', 'recoverable'),
    'parse_jobs': ('queued', 'running'),
    'material_analysis_jobs': ('queued', 'running'),
    'user_demo_jobs': ('queued', 'importing', 'screening'),
}
DEPENDENTS = {
    'files': ('file_id', ('document_metadata', 'document_parses')),
    'agent_runs': ('run_id', ('agent_events', 'agent_task_queue', 'agent_tool_receipts',
                            'agent_model_receipts', 'agent_budget_batches', 'agent_budget_reservations',
                            'material_explorations')),
    's9_jobs': ('job_id', ('s9_batches', 's9_publications')),
    'case_finding_versions': ('version_id', ('finding_reviews',)),
    'findings': ('finding_id', ('finding_versions',)),
}


def tables(c):
    return {row[0] for row in c.execute("SELECT name FROM sqlite_schema WHERE type='table'")}


def owned(c, table, column):
    return {row[0] for row in c.execute(
        f'SELECT {column} FROM {table} WHERE case_id IN (SELECT id FROM purge_cases)')}


def _targets(c, ids):
    c.execute('CREATE TEMP TABLE purge_cases(id TEXT PRIMARY KEY)')
    c.executemany('INSERT INTO purge_cases VALUES(?)', ((cid,) for cid in ids))


def _queue(c):
    c.execute('CREATE TABLE IF NOT EXISTS case_purge_pending(id TEXT PRIMARY KEY)')


def _begin(c):
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA secure_delete=ON')
    c.execute('BEGIN IMMEDIATE')
    c.execute('PRAGMA defer_foreign_keys=ON')


def _erase_rows(c, names):
    for parent, (key, children) in DEPENDENTS.items():
        if parent in names:
            for child in children:
                if child in names:
                    c.execute(f'DELETE FROM {child} WHERE {key} IN '
                              f'(SELECT id FROM {parent} WHERE case_id IN (SELECT id FROM purge_cases))')
    # Delete findings before their audit records: the legacy trigger writes a history row.
    for table in sorted(names, key=lambda name: (name != 'findings', name)):
        if 'case_id' in {row[1] for row in c.execute(f'PRAGMA table_info("{table}")')}:
            c.execute(f'DELETE FROM "{table}" WHERE case_id IN (SELECT id FROM purge_cases)')
    c.execute('DELETE FROM cases WHERE id IN (SELECT id FROM purge_cases)')
    for cache in ('deterministic_cache', 's9_pair_results', 'material_vectors'):
        if cache in names:
            c.execute(f'DELETE FROM {cache}')
    if 's9_text_objects' in names:
        # Published snapshots carry their own object closure; unfinished batches do not.
        if 's9_batches' in names:
            c.execute("""WITH RECURSIVE retained(id) AS (
                SELECT DISTINCT j.value FROM s9_batches b, json_tree(b.result_json) j
                WHERE j.key='$ref' AND j.type='text'
                UNION
                SELECT j.value FROM retained r JOIN s9_text_objects o ON o.id=r.id,
                     json_tree(o.payload_json) j WHERE j.key='$ref' AND j.type='text'
            ) DELETE FROM s9_text_objects WHERE id NOT IN (SELECT id FROM retained)""")
        else:
            c.execute('DELETE FROM s9_text_objects')


def _checkpoint(c):
    busy, _, _ = c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
    if busy:
        raise OSError('project database WAL checkpoint blocked')


def _open(path):
    return closing(sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, timeout=10))


def _backup_files(data):
    directories = [data/'backups', data.parent/'work'/'local-preview']
    from backend.config import ROOT
    if data == ROOT/'data':
        directories += [ROOT/path for path in (
            'work/open-panels', 'work/screen-summary', 'work/agent-v3',
            'work/agent-v3/staging', 'work/agent-v3/staging/data',
            'work/agent-v3/quote-split-release', 'work/demo-secure/staging/data',
            'work/card-summary', 'work/business-remediation', 'work/operator-flow',
            'artifacts/risk-adjudication', 'artifacts/investigation-closure',
            'artifacts/integrated-screen',
        )]
    if data == Path('/var/lib/biaozheng/data'):
        root = data.parent/'backups'
        if root.exists():
            directories += [path for path in root.glob('????????T??????Z') if path.is_dir() and not path.is_symlink()]
    for directory in directories:
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in directory.iterdir():
            if path.suffix in ('.db', '.sqlite') and path.is_file() and not path.is_symlink():
                yield path


def _clean_auxiliary(path, names, threads):
    if 'checkpoints' in names and 'writes' in names:
        if not threads:
            return
        where = 'thread_id IN (SELECT id FROM purge_cases)'
        with _open(path) as c, c:
            _begin(c)
            _targets(c, threads)
            c.execute(f'DELETE FROM writes WHERE {where}')
            c.execute(f'DELETE FROM checkpoints WHERE {where}')
            c.commit()
            _checkpoint(c)
    elif {'file_index', 'content_index'} <= names:
        # This cache has no reliable case ownership key.
        with _open(path) as c, c:
            _begin(c)
            c.execute('DELETE FROM file_index')
            c.execute('DELETE FROM content_index')
            c.commit()
            _checkpoint(c)


def _region_hashes(c, match):
    return {row[0] for row in c.execute(f"""SELECT DISTINCT json_extract(payload_json,'$.image_hash')
        FROM material_sources WHERE kind='region' AND {match}""") if row[0]}


def _unlink(root, names, pattern):
    if root.is_symlink():
        raise OSError('invalid project storage directory')
    for name in names:
        if not re.fullmatch(pattern, name):
            raise ValueError('invalid project storage identifier')
        (root/name).unlink(missing_ok=True)


def _purge(ids):
    data = Path(database.DATA_DIR).resolve()
    backups = []
    threads = set()
    auxiliary = []
    files = set()
    with database.db() as c:
        _targets(c, ids)
        names = tables(c)
        files.update(owned(c, 'files', 'id'))
        if 'agent_runs' in names:
            threads.update(owned(c, 'agent_runs', 'thread_id'))
        if 'material_sources' in names:
            regions = _region_hashes(c, 'case_id IN (SELECT id FROM purge_cases)')
            regions -= _region_hashes(c, 'case_id NOT IN (SELECT id FROM purge_cases)')
        else:
            regions = set()
    for path in _backup_files(data):
        with _open(path) as c:
            names = tables(c)
            if 'cases' in names:
                backups.append((path, names))
                if 'agent_runs' in names:
                    _targets(c, ids)
                    threads.update(owned(c, 'agent_runs', 'thread_id'))
            else:
                auxiliary.append((path, names))
    for filename in ('agent-checkpoints.sqlite', 's9-text-index.sqlite'):
        path = data/filename
        if path.is_file() and not path.is_symlink():
            with _open(path) as c:
                auxiliary.append((path, tables(c)))
    for path, names in auxiliary:
        _clean_auxiliary(path, names, threads)
    for path, names in backups:
        with _open(path) as c, c:
            _begin(c)
            _targets(c, ids)
            if not c.execute('SELECT 1 FROM cases WHERE id IN (SELECT id FROM purge_cases)').fetchone():
                c.commit()
                _checkpoint(c)
                continue
            staged_files = owned(c, 'files', 'id') if path.name == 'cases.db' and 'files' in names else []
            _erase_rows(c, names)
            if staged_files:
                raw = path.parent/'data' if path.parent.name == 'staging' else path.parent
                if raw.is_dir():
                    _unlink(raw, staged_files, '[0-9a-f]{12}')
            c.commit()
            _checkpoint(c)
    with database.db() as c:
        _begin(c)
        _targets(c, ids)
        _erase_rows(c, tables(c))
        if c.execute('PRAGMA foreign_key_check').fetchone():
            raise sqlite3.IntegrityError('project data has surviving foreign references')
        _unlink(data, files, '[0-9a-f]{12}')
        if regions:
            _unlink(data/'material-regions', regions, '[0-9a-f]{64}')
    with database.db() as c:
        _checkpoint(c)
        c.executemany('DELETE FROM case_purge_pending WHERE id=?', ((cid,) for cid in ids))


def delete(cid):
    """Hide the case first, then purge. A failure leaves a durable retry marker."""
    from backend.s9.jobs import _compute_lock
    from backend.ingestion.upload_jobs import cancel_case
    cancel_case(cid)
    with _purge_lock:
        with database.db() as c:
            c.execute('BEGIN IMMEDIATE')
            _queue(c)
            if not c.execute('SELECT 1 FROM cases WHERE id=?', (cid,)).fetchone():
                if not c.execute('SELECT 1 FROM case_purge_pending WHERE id=?', (cid,)).fetchone():
                    raise LookupError('项目不存在')
            else:
                c.execute('INSERT OR IGNORE INTO deleted_cases(case_id) VALUES(?)', (cid,))
            names = tables(c)
            for table, states in ACTIVE.items():
                if table in names and c.execute(
                        f'SELECT 1 FROM {table} WHERE case_id=? AND status IN ({",".join("?" for _ in states)})',
                        (cid, *states)).fetchone():
                    raise RuntimeError('项目有未结束的任务，请先完成或取消任务')
            c.execute('INSERT OR IGNORE INTO case_purge_pending VALUES(?)', (cid,))
        with _compute_lock:
            _purge([cid])


def purge_pending():
    with _purge_lock:
        with database.db() as c:
            _queue(c)
            c.execute('INSERT OR IGNORE INTO case_purge_pending SELECT case_id FROM deleted_cases')
            ids = [row[0] for row in c.execute('SELECT id FROM case_purge_pending')]
        if ids:
            _purge(ids)
        return len(ids)
