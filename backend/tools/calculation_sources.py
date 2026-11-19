"""Addressable immutable screening calculations, not free-form model citations."""
import re
from backend.db import db
from backend.s9.payloads import loads_snapshot

def source_id(snapshot_key,index):return f'screen:{snapshot_key}:{index}'
def _verified_group(case_id,eid):
 match=re.fullmatch(r'screen:([a-f0-9]{64}):(\d+)',eid)
 if not match:return None
 with db() as c:
  r=c.execute('SELECT result_json FROM screen_runs WHERE case_id=? AND snapshot_key=? ORDER BY rowid DESC LIMIT 1',(case_id,match[1])).fetchone()
  revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
 if not r:return None
 snapshot=loads_snapshot(r['result_json']);index=int(match[2]);groups=snapshot.get('results',[])
 if index>=len(groups):return None
 group=groups[index]
 from backend.agent.graph import verify_id
 hashes={}
 if any(not verify_id(case_id,ref,hashes) for ref in group.get('evidence_ids',[])):return None
 return snapshot,group,index,revision

def verify(case_id,eid):
 return _verified_group(case_id,eid) is not None

def read(case_id,eid):
 verified=_verified_group(case_id,eid)
 if verified is None:return None
 snapshot,group,index,revision=verified
 metrics={k:v for k,v in group.get('metrics',{}).items() if k in ('matched_count','valid_count','excluded_entries','exclusion_counts','reason_counts','ratio_median','ratio_share','difference_median','difference_share','repeat_share')}
 from backend.tools.operator_details import present
 p=present(snapshot);records=[x for x in p.get('candidate_records',[]) if x['group_index']==index]
 from backend.s9.jobs import rules_key
 return {'id':eid,'source_type':'screen_calculation','name':group['tool']+'计算记录','data':{'tool':group['tool'],'status':group['status'],'inputs':group.get('inputs',{}),'metrics':metrics,'active_clue_count':sum(x['category'] in ('clue','issue') for x in records),'general_count':sum(x['category']=='general' for x in records),'material_revision':snapshot['material_revision'],'is_current':bool(revision and revision[0]==snapshot['material_revision'] and snapshot.get('input_rules_key')==rules_key()),'snapshot_key':snapshot.get('snapshot_key'),'group_index':index}}
