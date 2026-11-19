"""Append-only investigation overlays keep screening snapshots and reviews intact."""
import copy,json
from backend.db import db
from backend.tools.assessment_contract import digest
from backend.tools.business_assessment import TITLES

def publish(run,screen,hypotheses,status):
 assessment=copy.deepcopy(screen.get('assessment'))
 if not assessment:return
 assessment['input_rules_key']=screen.get('input_rules_key');assessment['base_snapshot_key']=screen.get('snapshot_key')
 assessment['investigation_status']=status;assessment['run_id']=run['id'];assessment['hypotheses']=hypotheses
 by_observation={h['observation_id']:h for h in hypotheses}
 for obs in assessment['observations']:
  h=by_observation.get(obs['id'])
  if not h:continue
  obs['investigation_status']=h['status'];obs['investigation_reason']=h['stop_reason']
  issue=next((i for i in assessment['issues'] if obs['id'] in i['observation_ids']),None)
  if issue:
   issue['investigation_status']=h['status'];issue['counterevidence_ids']=h['counterevidence']
  elif h['status']=='supported' and obs.get('rule_id') and not (h.get('tool')=='analyze_quote_pattern' and h.get('scope')=='uploaded_record_fact') and (not __import__('backend.material_analysis.jobs',fromlist=['enabled']).enabled() or h.get('risk',{}).get('decision')=='risk'):
   c=obs['candidate'];iid=digest(['investigated',run['case_id'],obs['id']])
   assessment['issues'].append({'id':iid,'case_id':run['case_id'],'lot_id':h['lot_id'],'comparison_scope':h.get('comparison_scope',{}),'rule_id':obs['rule_id'],'rule_version':assessment['version'],'title':TITLES[obs['rule_id']],'subjects':h['subjects'],'roles':c.get('roles',[]),'evidence_ids':h['support'],'counterevidence_ids':h['counterevidence'],'observation_ids':[obs['id']],'status':'supported_for_review','investigation_status':'supported','reason':h['stop_reason'],'material_revision':run['material_revision']})
 assessment['issue_count']=sum(i.get('investigation_status')!='explained' for i in assessment['issues'])
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(run['case_id'],)).fetchone()
  if not rev or rev[0]!=run['material_revision']:raise InterruptedError('materials_changed')
  from backend.db.reviews import insert_snapshot
  insert_snapshot(c,{'case_id':run['case_id'],'material_revision':run['material_revision'],'results':[],'assessment':assessment})
  c.execute('INSERT INTO investigation_assessment_history(run_id,case_id,material_revision,assessment_json) VALUES(?,?,?,?)',(run['id'],run['case_id'],run['material_revision'],json.dumps(assessment,ensure_ascii=False)))
  c.execute('INSERT OR IGNORE INTO investigation_assessments(run_id,case_id,material_revision,assessment_json) VALUES(?,?,?,?)',(run['id'],run['case_id'],run['material_revision'],json.dumps(assessment,ensure_ascii=False)))

def latest(case_id,revision,snapshot_key=None):
 with db() as c:
  r=c.execute('SELECT assessment_json FROM investigation_assessment_history WHERE case_id=? AND material_revision=? ORDER BY id DESC LIMIT 1',(case_id,revision)).fetchone()
  if not r:r=c.execute('SELECT assessment_json FROM investigation_assessments WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,revision)).fetchone()
 value=json.loads(r[0]) if r else None
 if value and snapshot_key and value.get('base_snapshot_key')!=snapshot_key:return None
 return value
