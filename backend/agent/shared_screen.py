"""Read only current, validated screening snapshots for investigation tools."""
from backend.db import db
from backend.s9.jobs import snapshot,digest
from backend.s9.payloads import loads_snapshot


def current_screen(case_id, revision):
    with db() as c:
        manifest = snapshot(c, case_id)
        if manifest['revision'] != revision:
            raise InterruptedError('materials_changed')
        row = c.execute("SELECT result_json FROM s9_jobs WHERE case_id=? AND input_key=? AND status='completed' ORDER BY rowid DESC LIMIT 1", (case_id,digest(manifest))).fetchone()
    if not row or not row['result_json']:
        return None
    result = loads_snapshot(row['result_json'])
    if result.get('material_revision') != revision or result.get('input_rules_key') != manifest['rules']:
        return None
    from backend.agent.graph import verify_id
    hashes = {}
    from backend.tools.source_verification import session as verification_session
    with verification_session():
        for group in result.get('results', []):
            if any(not verify_id(case_id, eid, hashes) for eid in group.get('evidence_ids', [])):
                raise ValueError('invalid_shared_evidence')
    return result


def read_tool(case_id, revision, tool):
    result = current_screen(case_id, revision)
    if result is None:
        return None
    groups = [g for g in result['results'] if g['tool'] == tool]
    if tool == 'screen_history':
        return {'status':'ok' if groups and all(g['status']=='ok' for g in groups) else 'needs_input','results':groups,'reused_snapshot':result.get('snapshot_key')}
    if not groups:
        return {'status':'needs_input','tool':tool,'warnings':['当前有效初筛没有该项结果']}
    if len(groups) != 1:
        return {'status':'partial','tool':tool,'results':groups,'warnings':['该工具有多个范围，请按范围核对'],'reused_snapshot':result.get('snapshot_key')}
    return {**groups[0], 'reused_snapshot':result.get('snapshot_key')}


def valid_case_sources(case_id):
    """Include readable current material even when no screening rule matched it."""
    from backend.agent.graph import verify_id
    with db() as c:
        rows=c.execute('SELECT id FROM evidence_records WHERE case_id=? ORDER BY id',(case_id,)).fetchall()
    hashes={}
    ids=[r['id'] for r in rows if verify_id(case_id,r['id'],hashes)]
    with db() as c:annotations=c.execute('SELECT q.id FROM quote_basis_history q WHERE q.case_id=? AND q.id=(SELECT MAX(n.id) FROM quote_basis_history n WHERE n.file_id=q.file_id)',(case_id,)).fetchall()
    ids.extend(eid for r in annotations if verify_id(case_id,(eid:='annotation:quote_basis:'+str(r['id'])),hashes))
    return ids
