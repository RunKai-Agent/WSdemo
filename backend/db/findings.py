"""Persist successive investigation results without deleting findings or reviews."""
import hashlib
import json
import uuid


def key_for(kind, evidence):
    references = sorted((str(e.get('file_id','')), str(e.get('location','')), str(e.get('excerpt',''))) for e in evidence)
    raw = json.dumps([kind, references], ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def persist_findings(c, case_id, run_id, candidates):
    previous = c.execute('SELECT * FROM findings WHERE case_id=?', (case_id,)).fetchall()
    for old in previous:
        key = key_for(old['kind'], json.loads(old['evidence']))
        c.execute('INSERT OR IGNORE INTO finding_lifecycle(finding_id,case_id,stable_key,active) VALUES(?,?,?,1)', (old['id'],case_id,key))
    seen = set()
    for f in candidates:
        key = key_for(f['kind'], f['evidence'])
        if key in seen: continue
        seen.add(key)
        row = c.execute('SELECT finding_id FROM finding_lifecycle WHERE case_id=? AND stable_key=?', (case_id,key)).fetchone()
        evidence = json.dumps(f['evidence'], ensure_ascii=False)
        if row:
            fid = row['finding_id']
            old = c.execute('SELECT * FROM findings WHERE id=?', (fid,)).fetchone()
            if (old['title'],old['detail'],old['evidence']) != (f['title'],f['detail'],evidence):
                c.execute('INSERT INTO finding_history(finding_id,case_id,kind,title,detail,evidence,status,event_type) VALUES(?,?,?,?,?,?,?,?)', (fid,case_id,old['kind'],old['title'],old['detail'],old['evidence'],old['status'],'previous_version'))
                c.execute('UPDATE findings SET title=?,detail=?,evidence=?,status=? WHERE id=?', (f['title'],f['detail'],evidence,'待复核',fid))
        else:
            fid=uuid.uuid4().hex[:12]
            c.execute('INSERT INTO findings VALUES(?,?,?,?,?,?,?)', (fid,case_id,f['kind'],f['title'],f['detail'],evidence,'待复核'))
            c.execute('INSERT INTO finding_lifecycle VALUES(?,?,?,1)', (fid,case_id,key))
        c.execute('UPDATE finding_lifecycle SET active=1 WHERE finding_id=?',(fid,))
        c.execute('INSERT INTO finding_versions(finding_id,run_id,title,detail,evidence) VALUES(?,?,?,?,?)',(fid,run_id,f['title'],f['detail'],evidence))
    for old in previous:
        if key_for(old['kind'],json.loads(old['evidence'])) not in seen:
            c.execute('UPDATE finding_lifecycle SET active=0 WHERE finding_id=?',(old['id'],))
