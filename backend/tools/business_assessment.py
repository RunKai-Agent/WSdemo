"""Business triage separates reproducible observations from supported issues.

Raw tool candidates are immutable inputs, never interpreted as legal findings.
"""
import hashlib,json
VERSION='business-assessment-v1'
WEAK={'compare_documents','compare_file_metadata','extract_and_link_entities','screen_history','analyze_quote_pattern','inspect_company_mentions'}

def assess(snapshot):
 issues={};observations=[];gaps=[]
 for group in snapshot.get('results',[]):
  tool=group['tool']
  if group.get('status') in ('error','partial'):
   gaps.append({'tool':tool,'reason':group.get('warnings',[])})
  for candidate in group.get('findings_candidates',[]):
   relation=candidate.get('relation')
   supported=tool in ('screen_management_members','screen_bid_handlers') and relation=='identifier_match' and group.get('status')=='ok'
   refs=sorted(set(candidate.get('sources',[])+candidate.get('evidence_ids',[])))
   if not supported or not refs:
    observations.append({'tool':tool,'candidate':candidate,'assessment':'needs_investigation','reason':'原始命中尚不足以升级为业务异常'})
    continue
   subjects=sorted(candidate.get('subjects',[]));roles=sorted(candidate.get('roles',[]))
   key=hashlib.sha256(json.dumps([tool,subjects,roles,candidate.get('subject_names')],ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:24]
   title='不同投标人的项目管理人员身份编号一致' if tool=='screen_management_members' else '不同投标人的投标办理主体身份编号一致'
   issue=issues.setdefault(key,{'id':key,'rule_version':VERSION,'tool':tool,'title':title,'subjects':subjects,'roles':roles,'evidence_ids':[],'assessment':'supported_for_review','reason':'身份编号、岗位及比较范围已通过工具核验；请核对原文和适用规则。'})
   issue['evidence_ids']=sorted(set(issue['evidence_ids']+refs))
 return {'version':VERSION,'issues':list(issues.values()),'observations':observations,'gaps':gaps,'issue_count':len(issues),'notice':'业务初筛线索，非违法认定；尚需调查的观察不计入明确异常。'}
