from unittest.mock import patch
from test_p4_agent import AgentTests
from backend.agent import store
from backend.tools.service import screen_case,load_case
import backend.agent.graph as graph
from backend.agent.assessment_updates import latest

class BusinessInvestigationTests(AgentTests):
 def test_normal_source_explained_and_published(self):
  text='合成指定承诺：必须按本项目招标要求提交验收材料。'
  self.add('招标模板.txt',text,'tender_template');self.add('甲.txt',text,'bid','甲')
  result=screen_case(self.cid);_,docs=load_case(self.cid);refs=[b['source'] for d in docs for b in d['blocks']]
  rid=store.create(self.cid,'核实共同承诺是否招标要求',refs)
  state=graph.load_screen({'run_id':rid});task=state['hypotheses'][0]
  outcome={'hypothesis_id':task['id'],'status':'explained','reason':'指定招标内容解释共同承诺','facts':[],'normal_checks':[{'evidence_id':refs[0],'quote':text}],'remaining':[]}
  with patch.object(graph,'call_json',side_effect=[{'claims':[],'missing':[],'outcomes':[outcome]},{'reviews':[{'hypothesis_id':task['id'],'valid':True,'reason':'原文解释成立'}]}]):
   final=graph.final_node({**state,'run_id':rid,'counter_done':True})
  self.assertEqual(store.run_row(rid)['status'],'completed');self.assertEqual(final['final']['hypotheses'][0]['status'],'explained')
  self.assertEqual(latest(self.cid,result['material_revision'],result['snapshot_key'])['investigation_status'],'completed')
 def test_supported_deposit_hypothesis_and_shared_issue(self):
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single','lot_id':'L'})
  for bidder in ['甲','乙']:
   self.add(bidder+'.txt',f'投标人：{bidder}；标段：L；付款账户：123456789；付款户名：合成付款人；资金方向：支出；款项性质：投标保证金','bid',bidder)
  snapshot=screen_case(self.cid);self.assertEqual(snapshot['assessment']['issue_count'],1)
  rid=store.create(self.cid);state=graph.load_screen({'run_id':rid});task=state['hypotheses'][0]
  sources=snapshot['assessment']['issues'][0]['evidence_ids']
  from backend.agent.claim_validation import source_text
  outcome={'hypothesis_id':task['id'],'status':'supported','reason':'仅支持两份上传记录的付款字段一致；未连接银行验真','facts':[{'evidence_id':e,'quote':source_text(self.cid,e)} for e in sources],'normal_checks':[{'evidence_id':sources[0],'quote':'资金方向：支出；款项性质：投标保证金'}],'remaining':[]}
  with patch.object(graph,'call_json',side_effect=[{'claims':[],'missing':[],'outcomes':[outcome]},{'reviews':[{'hypothesis_id':task['id'],'valid':True}]}]):
   final=graph.final_node({**state,'run_id':rid,'counter_done':True})
  self.assertEqual(final['final']['hypotheses'][0]['status'],'supported')
  updated=latest(self.cid,snapshot['material_revision'],snapshot['snapshot_key']);self.assertEqual(updated['issue_count'],1);self.assertEqual(updated['issues'][0]['id'],snapshot['assessment']['issues'][0]['id'])
 def test_missing_outcome_keeps_all_hypotheses_incomplete(self):
  self.seed();rid=store.create(self.cid);state=graph.load_screen({'run_id':rid})
  with patch.object(graph,'call_json',return_value={'claims':[],'missing':[]}):result=graph.final_node({**state,'run_id':rid,'counter_done':True})
  self.assertEqual(store.run_row(rid)['status'],'partial');self.assertFalse(result['final']['counterchecked']);self.assertTrue(all(h['status']=='incomplete' for h in result['final']['hypotheses']))
 def test_verified_current_assignment_promotes_business_issue(self):
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single','lot_id':'L'})
  for bidder in ['甲','乙']:
   self.add(bidder+'.txt','本次拟派项目经理：张三，证件类型：certificate，证件编号：A-1234，发证机关：机构','bid',bidder)
  before=screen_case(self.cid);self.assertEqual(before['assessment']['issue_count'],0)
  _,docs=load_case(self.cid)
  for d in docs:
   payload={'case_id':self.cid,'lot_id':'L','bidder_id':d['bidder_id'],'source_system':'manual','external_id':d['id'],'kind':'member','role':'project_manager','original_role':'项目经理','effective_range':'本次投标','confirmation_method':'原文人工核对','name':'张三','subject_type':'person','identifier_type':'certificate','identifier_value':'A-1234','issuer':'机构','verification_status':'confirmed','source_type':'document','source_id':d['blocks'][0]['source']}
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json=payload);self.assertEqual(r.status_code,200,r.text)
  after=screen_case(self.cid);self.assertEqual(after['assessment']['issue_count'],1)
  issue=after['assessment']['issues'][0];self.assertEqual(issue['rule_id'],'R02');self.assertEqual(issue['lot_id'],'L');self.assertEqual(set(issue['subjects']),{'甲','乙'})
  findings=self.client.get(f'/api/cases/{self.cid}/findings').json()['findings'];business=next(f for f in findings if f['kind']=='business:R02');self.assertFalse(business['observation_only'])
  review=self.client.post(f"/api/finding-versions/{business['id']}/reviews",json={'decision':'needs_more','note':'合成验证：需人工核对适用制度'});self.assertEqual(review.status_code,201)
  report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text)
 def test_current_authorized_handler_promotes_only_with_identity_and_authorization(self):
  self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single','lot_id':'L'})
  for bidder in ['甲','乙']:
   self.add(bidder+'.txt',f'本次投标授权代理人：张三，证件类型：certificate，证件编号：A-1234，发证机关：机构，委托主体：{bidder}，授权范围：投标文件递交','bid',bidder)
  before=screen_case(self.cid);self.assertEqual(before['assessment']['issue_count'],0);_,docs=load_case(self.cid)
  for d in docs:
   payload={'case_id':self.cid,'lot_id':'L','bidder_id':d['bidder_id'],'source_system':'manual','external_id':d['id'],'kind':'handler','role':'authorization_agent','original_role':'授权代理人','name':'张三','subject_type':'person','identifier_type':'certificate','identifier_value':'A-1234','issuer':'机构','principal':d['bidder_id'],'authorization_scope':'投标文件递交','verification_status':'confirmed','source_type':'document','source_id':d['blocks'][0]['source']}
   r=self.client.post(f'/api/cases/{self.cid}/s8-records',json=payload);self.assertEqual(r.status_code,200,r.text)
  after=screen_case(self.cid);self.assertEqual(after['assessment']['issue_count'],1);self.assertEqual(after['assessment']['issues'][0]['rule_id'],'R01')
 def test_controlled_history_rotation_has_real_sources_and_remains_observation(self):
  from test_history_patterns import HistoryPatternTests
  self.add('合成可比历史.csv',HistoryPatternTests().text(),'history')
  result=screen_case(self.cid);group=next(g for g in result['results'] if g['tool']=='screen_history')
  pattern=next(c for c in group['findings_candidates'] if c.get('pattern')=='repeated_award_rotation')
  self.assertEqual(pattern['subjects'],['A','B']);self.assertEqual(pattern['cycles'],2);self.assertGreaterEqual(len(pattern['evidence_ids']),8)
  from backend.agent.graph import verify_id
  self.assertTrue(all(verify_id(self.cid,e,{}) for e in pattern['evidence_ids']))
  self.assertEqual(result['assessment']['issue_count'],0)
  from backend.agent.hypotheses import build
  task=next(t for t in build(result) if t['comparison_scope'].get('kind')=='historical_projects');self.assertEqual(task['subjects'],['A','B']);self.assertEqual(task['comparison_scope']['region'],'north')
 def test_verified_special_error_can_support_text_issue_after_content_review(self):
  correct='本项目设计依据：桥梁设计荷载50吨，施工方案必须按此设计参数编制。'
  wrong='自主施工组织方案：桥梁设计荷载500吨；本次施工拟采用专门的临时支承方案，按这一错误参数安排设备与工序。'
  self.add('合成项目依据.txt',correct,'tender_template');self.add('甲方案.txt',wrong,'bid','甲');self.add('乙方案.txt',wrong,'bid','乙')
  before=screen_case(self.cid);self.assertEqual(before['assessment']['issue_count'],0);_,docs=load_case(self.cid)
  refs=[b['source'] for d in docs for b in d['blocks']];template=next(b['source'] for d in docs if d['role']=='tender_template' for b in d['blocks']);bidrefs=[b['source'] for d in docs if d['role']=='bid' for b in d['blocks']]
  rid=store.create(self.cid,'核对两份自主方案500吨与项目设计50吨的特殊错误',refs);state=graph.load_screen({'run_id':rid});state['run_id']=rid
  outcomes=[{'hypothesis_id':h['id'],'status':'supported','reason':'合成项目依据明确设计荷载50吨，两份自主方案均写500吨；不是照抄指定50吨参数，仍需人工核对独立来源与业务责任','facts':[{'evidence_id':e,'quote':wrong} for e in bidrefs],'normal_checks':[{'evidence_id':template,'quote':correct}],'remaining':[]} for h in state['hypotheses']]
  with patch.object(graph,'call_json',side_effect=[{'claims':[],'missing':[],'outcomes':outcomes},{'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in state['hypotheses']]}]):
   result=graph.final_node({**state,'counter_done':True,'counter_evidence':bidrefs})
  self.assertTrue(all(h['status']=='supported' for h in result['final']['hypotheses']))
  updated=latest(self.cid,before['material_revision'],before['snapshot_key']);issue=next(i for i in updated['issues'] if i['rule_id']=='R04');self.assertEqual(set(issue['subjects']),{'甲','乙'});self.assertEqual(set(issue['counterevidence_ids']),{template})
