import hashlib,json,random,unittest
from unittest.mock import patch
import test_p3_api as base
from backend.db import db
from backend.s9 import jobs
from backend.s9.results import describe,summary,VERSION
from backend.tools.text_catalog import MatchCatalog
from tests.test_s9_exact import oracle

class ContractUnits(unittest.TestCase):
 def test_six_states_and_partial_unknown_count(self):
  for status,findings,coverage,lifecycle,state,count in [('ok',[],{},'not_executed','not_executed',None),('ok',[],{},'running','running',None),('error',[],{},None,'failed',None),('needs_input',[],{},None,'needs_input',None),('ok',[],{'complete':True},None,'completed_empty',0),('ok',[{}],{'complete':True},None,'completed_candidates',1),('partial',[],{},None,'partial',None),('ok',[],{'complete':False},None,'partial',None)]:
   with self.subTest(state=state):
    c=describe({'tool':'compare_documents','status':status,'findings_candidates':findings,'coverage':coverage},lifecycle=lifecycle);self.assertEqual(c['state'],state);self.assertEqual(c['candidate_count'],count)
  self.assertIsNone(summary({'status':'ok','findings_candidates':[]})['candidate_count'])
 def test_content_nodes_equal_exhaustive_maximal_content(self):
  rng=random.Random(919);samples=[('甲'*60,'甲'*45),('abc'*25,'x'+'abc'*22)]
  for _ in range(30):
   a=''.join(rng.choice('abcde') for _ in range(80));b='x'+a[10:55]+'y';samples.append((a,b))
  for a,b in samples:
   cat=MatchCatalog(a,b);actual={a[p:p+n] for n,lo,hi,p in cat.content_nodes()};self.assertEqual(actual,{a[x:y] for x,y,u,v in oracle(a,b)})

class ContractApi(unittest.TestCase):
 def setUp(self):
  base.P3ApiTests.setUp(self)
  from backend.agent.store import initialize_agent
  initialize_agent()
 tearDown=base.P3ApiTests.tearDown
 add=base.P3ApiTests.add
 text='施工材料中相同的特殊连续表述用于来源与文本核验每一段原始文字都必须能够定位到对应的文件页行位置。'
 def seed(self,n=3,text=None):
  self.add('template.txt','完全无关的模板内容','tender_template')
  return [self.add(f'材料{i}.txt',text or self.text,'bid',f'企业{i}') for i in range(n)]
 def result(self):return self.client.post(f'/api/cases/{self.cid}/screen').json()
 def path(self,r):return f"/api/cases/{self.cid}/screen/snapshots/{r['snapshot_key']}"
 def test_manifest_groups_positions_and_case_boundary(self):
  ids=self.seed();r=self.result();self.assertEqual(r['contract_version'],VERSION);self.assertEqual(len(r['text_content_groups']),1)
  text=next(g for g in r['results'] if g['tool']=='compare_documents');c=text['contract'];self.assertEqual(len(c['parties']),2);self.assertTrue(all(p['file_name'] and p['sha256'] and p['parser_version'] and p['lot_id'] for p in c['parties']));self.assertEqual(c['progress'],{'processed_batches':1,'total_batches':1});self.assertEqual(c['state'],'completed_candidates')
  page=self.client.get(self.path(r)+'/groups?limit=1').json();self.assertEqual(len(page['items']),1);group=page['items'][0];self.assertEqual(len(group['documents']),3)
  cursor='';seen=[]
  while True:
   response=self.client.get(self.path(r)+f"/groups/{group['id']}/occurrences",params={'reference':group['reference'],'cursor':cursor,'limit':2});self.assertEqual(response.status_code,200,response.text);p=response.json()
   for occurrence in p['items']:
    for span in occurrence['sources']:
     e=self.client.get(f"/api/cases/{self.cid}/evidence/{span['source']}");self.assertEqual(e.status_code,200);seen.append(e.json()['file_id'])
   cursor=p['next_cursor']
   if not cursor:break
  self.assertEqual(set(seen),set(ids));self.assertEqual(len(seen),3)
  self.assertEqual(self.client.get(self.path(r)+'/groups?cursor=invalid').status_code,409)
  other=self.client.post('/api/cases',json={'name':'其他'}).json()['id'];self.assertEqual(self.client.get(f"/api/cases/{other}/screen/snapshots/{r['snapshot_key']}/groups").status_code,404)
 def test_periodic_group_pages_and_all_occurrences_no_loss(self):
  self.seed(2,'甲'*42);r=self.result();cursor='';texts=[];refs=[]
  while True:
   response=self.client.get(self.path(r)+'/groups',params={'cursor':cursor,'limit':3});self.assertEqual(response.status_code,200);p=response.json();texts.extend(g['length'] for g in p['items']);refs+=p['items'];cursor=p['next_cursor']
   if not cursor:break
  self.assertEqual(sorted(texts),list(range(30,43)))
  g=next(g for g in refs if g['length']==30);cursor='';positions=[]
  while True:
   p=self.client.get(self.path(r)+f"/groups/{g['id']}/occurrences",params={'cursor':cursor,'reference':g['reference'],'limit':5}).json();positions.extend((o['documents'][0]['file_id'],tuple(o['normalized_span'])) for o in p['items']);cursor=p['next_cursor']
   if not cursor:break
  self.assertEqual(len(positions),26);self.assertEqual(len(set(positions)),26)
 def test_independent_contents_same_block_review_and_report(self):
  a='甲乙丙丁戊己庚辛壬癸'*4;b='子丑寅卯辰巳午未申酉'*4
  self.add('template.txt','无关模板','tender_template');self.add('a.txt',a+'不同分隔甲'+b,'bid','A');self.add('b.txt',a+'不同分隔乙'+b,'bid','B');r=self.result();groups=self.client.get(self.path(r)+'/groups?limit=100').json()['items'];self.assertGreaterEqual(len(groups),2)
  selected=[next(g for g in groups if g['preview'].startswith(a[:15])),next(g for g in groups if g['preview'].startswith(b[:15]))]
  versions=[]
  for g in selected:
   response=self.client.post(self.path(r)+f"/groups/{g['id']}/reviews",params={'reference':g['reference']},json={'decision':'needs_more','note':'独立内容复核'});self.assertEqual(response.status_code,201,response.text);versions.append(response.json()['version_id'])
  self.assertEqual(len(set(versions)),2)
  report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text);snap=self.client.get(f"/api/reports/{report.json()['id']}/snapshot").json();self.assertEqual(snap['screen']['contract_version'],VERSION)
  html=self.client.get(f"/api/reports/{report.json()['id']}/html").text;self.assertIn('相同正文',html);self.assertIn('A投标文件',html);self.assertIn('B投标文件',html);self.assertIn('独立内容复核',html);self.assertNotIn('SHA-256',html)
  pdf=self.client.get(f"/api/reports/{report.json()['id']}/pdf").content;self.assertTrue(pdf.startswith(b'%PDF'))
 def test_reviews_and_history_not_overwritten(self):
  self.seed(2);r=self.result();f=next(v for v in self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'] if v['kind']=='compare_documents');self.client.post(f"/api/finding-versions/{f['id']}/reviews",json={'decision':'confirmed','note':'保留原人工复核'})
  self.result();same=next(v for v in self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'] if v['finding_id']==f['finding_id']);self.assertEqual(same['id'],f['id']);self.assertEqual(len(same['reviews']),1)
  self.add('third.txt',self.text,'bid','新增企业');self.result();history=self.client.get(f"/api/findings/{f['finding_id']}/versions").json()['versions'];self.assertEqual(history[-1]['reviews'][0]['note'],'保留原人工复核')
  stale=self.client.get(self.path(r)+'/groups').json();self.assertTrue(stale['stale']);group=stale['items'][0]
  self.assertEqual(self.client.post(self.path(r)+f"/groups/{group['id']}/reviews",params={'reference':group['reference']},json={'decision':'confirmed'}).status_code,409)
 def test_legacy_read_does_not_rewrite_or_reinterpret(self):
  legacy={'case_id':self.cid,'material_revision':0,'results':[{'tool':'compare_documents','status':'partial','findings_candidates':[],'warnings':[]}]};raw=json.dumps(legacy,ensure_ascii=False)
  with db() as c:c.execute('INSERT INTO screen_runs(id,case_id,material_revision,result_json) VALUES(?,?,?,?)',('legacy',self.cid,0,raw))
  response=self.client.get(f'/api/cases/{self.cid}/screen/latest').json();self.assertEqual(response['result'],legacy);self.assertIsNone(summary(response['result']['results'][0])['candidate_count'])
  self.assertEqual(self.client.get(f'/api/cases/{self.cid}/screen/snapshots/legacy/groups').status_code,409)
  with db() as c:self.assertEqual(c.execute("SELECT result_json FROM screen_runs WHERE id='legacy'").fetchone()[0],raw)
 def test_legacy_manual_review_is_preserved_and_distinguished(self):
  self.seed(2)
  from backend.tools.service import load_case
  from backend.tools.text_compare import compare_documents
  from backend.db.reviews import insert_snapshot
  rev,docs=load_case(self.cid);bids=[d for d in docs if d['role']=='bid'];templates=[b for d in docs if d['role']=='tender_template' for b in d['blocks']]
  group=compare_documents(bids[0]['blocks'],bids[1]['blocks'],templates,rev).model_dump();legacy={'case_id':self.cid,'material_revision':rev,'results':[group],'warnings':[],'notice':'历史测试结果'}
  with db() as c:
   insert_snapshot(c,legacy);c.execute('INSERT INTO screen_runs(id,case_id,material_revision,result_json) VALUES(?,?,?,?)',('legacy-manual',self.cid,rev,json.dumps(legacy,ensure_ascii=False)))
  old=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'][0];self.assertEqual(self.client.post(f"/api/finding-versions/{old['id']}/reviews",json={'decision':'confirmed','note':'历史意见不得覆盖'}).status_code,201)
  old_report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(old_report.status_code,201,old_report.text);rid=old_report.json()['id'];before=self.client.get(f'/api/reports/{rid}/pdf').content
  self.result();items=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];historical=next(f for f in items if f['finding_id']==old['finding_id']);self.assertTrue(historical['schema_outdated']);self.assertTrue(historical['stale']);self.assertEqual(historical['reviews'][0]['note'],'历史意见不得覆盖')
  self.assertEqual(self.client.post(f"/api/finding-versions/{old['id']}/reviews",json={'decision':'confirmed'}).status_code,409)
  new_report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(new_report.status_code,201,new_report.text);snap=self.client.get(f"/api/reports/{new_report.json()['id']}/snapshot").json();self.assertTrue(snap['historical_findings']);self.assertEqual(before,self.client.get(f'/api/reports/{rid}/pdf').content)
 def test_planned_and_completed_group_progress_preserves_unknowns(self):
  self.seed(3);job=jobs.create(self.cid);jobs.work(job,max_batches=1)
  response=self.client.get(f'/api/cases/{self.cid}/screen/jobs/{job}/groups?limit=2');self.assertEqual(response.status_code,200);page=response.json();self.assertEqual(len(page['items']),2);self.assertIsNotNone(page['next_offset'])
  for item in page['items']:
   self.assertEqual(item['contract']['state'],'not_executed');self.assertIsNone(item['contract']['candidate_count']);self.assertEqual(len(item['contract']['parties']),2);self.assertIsNone(item['contract']['evidence_refs'])
  jobs.work(job);page=self.client.get(f'/api/cases/{self.cid}/screen/jobs/{job}/groups').json()
  for item in page['items']:self.assertEqual(item['contract']['state'],'completed_candidates');self.assertEqual(item['contract']['progress']['processed_batches'],1)
 def test_running_and_failed_groups_never_claim_zero(self):
  import threading,time
  from backend.tools import service
  from backend.s9.control import check
  self.seed(2);job=jobs.create(self.cid);entered=threading.Event()
  def wait(*args):
   entered.set()
   while True:check();time.sleep(.01)
  with patch.object(service,'compare_documents',side_effect=wait):
   thread=threading.Thread(target=jobs.work,args=(job,));thread.start();self.assertTrue(entered.wait(3))
   page=self.client.get(f'/api/cases/{self.cid}/screen/jobs/{job}/groups').json();self.assertEqual(page['items'][0]['contract']['state'],'running');self.assertIsNone(page['items'][0]['contract']['candidate_count']);jobs.cancel(self.cid,job);thread.join(2)
  jobs.resume(self.cid,job)
  with patch.object(service,'compare_documents',side_effect=RuntimeError('test failure')):jobs.work(job)
  page=self.client.get(f'/api/cases/{self.cid}/screen/jobs/{job}/groups').json();self.assertEqual(page['items'][0]['contract']['state'],'failed');self.assertIsNone(page['items'][0]['contract']['candidate_count'])
