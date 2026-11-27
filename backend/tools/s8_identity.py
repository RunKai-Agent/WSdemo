"""S8 identity comparison: separate candidates, never a legal determination."""
import re
from itertools import combinations
from .contracts import ToolResult

VERSION='s8-identity-v3-linked-authorization'
NATIONAL_ID_TYPES={'身份证','居民身份证','national_id'}

MANAGEMENT_ROLES={'project_manager','project_lead','technical_lead','safety_officer','construction_officer','quality_officer','other_labeled'}
HANDLER_ROLES={'authorization_agent','bid_handler'}

class RecordList(list):
 truncated=False

def normalized_identifier(value):
 return re.sub(r'[\s\-]','',value or '').upper()

def valid_identifier(value,kind):
 if kind in ('统一社会信用代码','social_credit_code'):
  alphabet='0123456789ABCDEFGHJKLMNPQRTUWXY'
  if len(value)!=18 or any(c not in alphabet for c in value):return False
  return alphabet[(31-sum(alphabet.index(c)*w for c,w in zip(value[:17],(1,3,9,27,19,26,16,17,20,29,25,13,8,24,10,30,28)))%31)%31]==value[-1]
 if kind not in ('身份证','居民身份证','national_id'):return bool(value)
 if not re.fullmatch(r'\d{17}[0-9X]',value):return False
 return '10X98765432'[sum(int(v)*w for v,w in zip(value[:17],(7,9,10,5,8,4,2,1,6,3,7,9,10,5,8,4,2)))%11]==value[-1]

def identity_relation(a,b):
 """Return a conservative relation; only explicitly verified comparable IDs match."""
 if (a.get('source_type')=='platform_event' and b.get('source_type')=='platform_event' and a.get('source_system')==b.get('source_system') and a.get('synthetic')==b.get('synthetic') and a.get('subject_id') and a['subject_id']==b.get('subject_id') and a.get('subject_type')==b.get('subject_type')):return 'platform_subject_match'
 if a.get('name','').strip()!=b.get('name','').strip() and not (a.get('identifier_value') and b.get('identifier_value')):return 'unknown'
 national=a.get('identifier_type') in NATIONAL_ID_TYPES and b.get('identifier_type') in NATIONAL_ID_TYPES
 comparable=national or all(a.get(k) and b.get(k) and a[k]==b[k] for k in ('identifier_type','issuer'))
 if national and 'organization' in (a.get('subject_type'),b.get('subject_type')):comparable=False
 verified=a.get('verification_status')=='confirmed' and b.get('verification_status')=='confirmed' and a.get('identifier_fields_verified',True) and b.get('identifier_fields_verified',True)
 x=normalized_identifier(a.get('identifier_value'));y=normalized_identifier(b.get('identifier_value'))
 if comparable and verified and valid_identifier(x,a.get('identifier_type')) and valid_identifier(y,b.get('identifier_type')):
  if x==y:return 'identifier_match'
  if a.get('name','').strip() and a.get('name','').strip()==b.get('name','').strip():return 'identifier_conflict'
  return 'unknown'
 if a.get('name','').strip() and a.get('name','').strip()==b.get('name','').strip():return 'name_match_needs_review'
 return 'unknown'

def comparable_scope(a,b):
 if a['case_id']!=b['case_id'] or a['lot_id']!=b['lot_id'] or a['bidder_id']==b['bidder_id']:return False
 if (a.get('synthetic') is True and b.get('source_type')!='platform_event') or (b.get('synthetic') is True and a.get('source_type')!='platform_event'):return False
 if a.get('source_type')=='platform_event' and b.get('source_type')=='platform_event' and a.get('synthetic')!=b.get('synthetic'):return False
 if a.get('subject_type') and b.get('subject_type') and a['subject_type']!=b['subject_type']:return False
 return True

def screen_people(records,kind,revision=0):
 if kind not in ('handler','management'):raise ValueError('未知核查类别')
 allowed=HANDLER_ROLES if kind=='handler' else MANAGEMENT_ROLES
 tool='screen_bid_handlers' if kind=='handler' else 'screen_management_members'
 total_records=len(records);truncated=total_records>200 or getattr(records,'truncated',False);records=records[:200]
 eligible=[];exclusions=[]
 for record in records:
  if record.get('role') not in allowed:continue
  if not all(record.get(k) for k in ('case_id','lot_id','bidder_id','source_id')):
   exclusions.append({'reason':'缺少案件、标段、主体或来源','sources':[record['source_id']] if record.get('source_id') else []});continue
  if kind=='handler' and (record.get('principal_validated') is False or not all(record.get(k) for k in ('principal','authorization_scope')) or record.get('subject_type') not in ('person','organization')):
   missing=[k for k in ('principal','authorization_scope') if not record.get(k)]
   if record.get('principal_validated') is False and 'principal' not in missing:missing.append('principal')
   if record.get('subject_type') not in ('person','organization'):missing.append('subject_type')
   exclusions.append({'reason':'授权关系不完整或委托主体不明确','sources':[record['source_id']]+record.get('additional_sources',[]),'person':{'name':record.get('name',''),'bidder_id':record.get('bidder_id',''),'role':record.get('original_role') or record['role']},'missing_fields':missing,'known_fields':{k:record[k] for k in ('principal','authorization_scope') if record.get(k)},'field_sources':record.get('field_sources',{}),'record_id':record.get('id')});continue
  eligible.append(record)
 candidates=[]
 for a,b in combinations(eligible,2):
  if not comparable_scope(a,b):continue
  relation=identity_relation(a,b)
  if relation=='unknown':continue
  item={'lot_id':a['lot_id'],'case_id':a['case_id'],'current_assignment_verified':bool(a.get('current_assignment_verified') and b.get('current_assignment_verified')),'identity_key':__import__('hashlib').sha256(repr(('national_id' if a.get('identifier_type') in NATIONAL_ID_TYPES else a.get('identifier_type',''),'' if a.get('identifier_type') in NATIONAL_ID_TYPES else a.get('issuer',''),normalized_identifier(a.get('identifier_value')),normalized_identifier(b.get('identifier_value')))).encode()).hexdigest() if relation=='identifier_match' else '', 'synthetic':bool(a.get('synthetic') or b.get('synthetic')),'subject_type':a.get('subject_type') or 'unknown','subject_names':[a.get('name',''),b.get('name','')],'relation':relation,'subjects':[a['bidder_id'],b['bidder_id']],'roles':[a.get('original_role') or a['role'],b.get('original_role') or b['role']],'sources':list(dict.fromkeys([a['source_id'],b['source_id']]+a.get('additional_sources',[])+b.get('additional_sources',[]))),'interpretation':'同一来源的主体标识一致，待复核' if relation=='platform_subject_match' else '身份编号一致，待复核' if relation=='identifier_match' else ('同名但编号冲突，不合并' if relation=='identifier_conflict' else '姓名一致，身份待核验')}
  if kind=='handler':item['authorization_scopes']=[a.get('authorization_scope',''),b.get('authorization_scope','')]
  if relation=='identifier_conflict':exclusions.append(item)
  else:candidates.append(item)
  if len(candidates)+len(exclusions)>=200:truncated=True;break
 if kind=='handler' and len(candidates)+len(exclusions)<200:
  platform=[r for r in records if r.get('source_type')=='platform_event' and r.get('account_id') and r.get('kind')=='handler']
  for a,b in combinations(platform,2):
   if (a['case_id']==b['case_id'] and a['lot_id']==b['lot_id'] and a['bidder_id']!=b['bidder_id'] and a['source_system']==b['source_system'] and a['synthetic']==b['synthetic'] and a['account_id']==b['account_id']):
    candidates.append({'synthetic':a['synthetic'],'relation':'shared_account_needs_review','subjects':[a['bidder_id'],b['bidder_id']],'roles':[a['action_type'],b['action_type']],'sources':[a['source_id'],b['source_id']],'interpretation':'同一来源的办理账号一致，可能为共享账号，待人工复核'})
    if len(candidates)+len(exclusions)>=200:truncated=True;break
 status='ok' if any(comparable_scope(a,b) for a,b in combinations(eligible,2)) else ('partial' if candidates else 'needs_input')
 if truncated or (status=='ok' and any(r.get('source_quality')=='ocr_unverified' for r in eligible)):status='partial'
 return ToolResult(status=status,tool=tool,material_revision=revision,findings_candidates=candidates,exclusions=exclusions,evidence_ids=sorted({x for candidate in candidates+exclusions for x in candidate.get('sources',[])}),coverage={'eligible':len(eligible),'input_records':total_records,'record_limit':200,'identifier_fields_unverified':sum(r.get('identifier_fields_verified') is False for r in eligible)},warnings=['单条事实仅供人工复核；无数据不代表无风险']+(['证件类型或发证机关缺少原文支持，编号不能作为已核验一致'] if any(r.get('identifier_fields_verified') is False and r.get('identifier_value') for r in eligible) else [])+(['记录或候选超过演示上限，仅部分核查'] if truncated else []))

def records_for_case(case_id):
 """Only use current records whose original document is still authentic and assigned."""
 import json
 from backend.db import db
 from backend.agent.graph import verify_id
 with db() as c:
  rows=c.execute('SELECT s.id,s.record_json FROM s8_records s WHERE s.case_id=? AND NOT EXISTS (SELECT 1 FROM s8_records n WHERE n.case_id=s.case_id AND json_extract(n.record_json,\'$.supersedes_id\')=s.id) LIMIT 201',(case_id,)).fetchall()
 result=RecordList();result.truncated=len(rows)==201;hashes={}
 for row in rows:
  record=json.loads(row['record_json']);record['id']=row['id']
  if record['source_type']!='document' or not verify_id(case_id,record['source_id'],hashes):continue
  with db() as c:
   source=c.execute('SELECT m.bidder_id,m.role,e.source_location FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(record['source_id'],case_id)).fetchone()
  if not source or source['bidder_id']!=record['bidder_id'] or source['role'] not in ('bid','quote'):continue
  record['source_quality']='ocr_unverified' if json.loads(source['source_location']).get('method')=='ocr' and record.get('verification_status')!='confirmed' else 'confirmed_or_text'
  record['additional_sources']=list(record.get('field_sources',{}).values())
  if any(not verify_id(case_id,source,hashes) for source in record['additional_sources']):continue
  with db() as c:
   bindings=[c.execute('SELECT m.bidder_id,m.role FROM evidence_records e JOIN document_metadata m ON m.file_id=e.file_id WHERE e.id=? AND e.case_id=?',(source,case_id)).fetchone() for source in record['additional_sources']]
  if any(not b or b['bidder_id']!=record['bidder_id'] or b['role'] not in ('bid','quote') for b in bindings):continue
  with db() as c:
   lots=[c.execute('SELECT l.lot_id FROM s8_document_lots l JOIN evidence_records e ON e.file_id=l.file_id WHERE l.case_id=? AND e.id=? ORDER BY l.id DESC LIMIT 1',(case_id,eid)).fetchone() for eid in [record['source_id']]+record['additional_sources']]
  if any(lot and lot['lot_id']!=record['lot_id'] for lot in lots):continue
  with db() as c:
   named_rows=c.execute('SELECT name,evidence_id FROM confirmed_bidder_names WHERE case_id=? AND bidder_id=?',(case_id,record['bidder_id'])).fetchall()
  valid_names={r['name'] for r in named_rows if verify_id(case_id,r['evidence_id'],hashes)}
  identity_fields_verified=True
  with db() as c:
   for field in ('identifier_type','issuer'):
    source_id=record.get('field_sources',{}).get(field,record['source_id'])
    field_row=c.execute('SELECT excerpt FROM evidence_records WHERE case_id=? AND id=?',(case_id,source_id)).fetchone()
    if field=='issuer' and record.get('identifier_type') in NATIONAL_ID_TYPES:continue
    aliases=('居民身份证','身份证') if field=='identifier_type' and record.get(field) in NATIONAL_ID_TYPES else (record.get(field),)
    if not field_row or not any(value and value in field_row['excerpt'] for value in aliases):identity_fields_verified=False
  record['identifier_fields_verified']=identity_fields_verified
  role_source=record.get('field_sources',{}).get('role',record['source_id'])
  with db() as c:assignment=c.execute('SELECT excerpt FROM evidence_records WHERE case_id=? AND id=?',(case_id,role_source)).fetchone()
  assignment_text=assignment['excerpt'] if assignment else ''
  explicit_current=bool(re.search(r'本项目|本次投标|拟派',assignment_text))
  human_current=record.get('verification_status')=='confirmed' and record.get('effective_range')=='本次投标' and bool(record.get('confirmation_method'))
  history_only=any(x in assignment_text for x in ('历史业绩','过往项目','曾任'))
  record['current_assignment_verified']=(explicit_current or human_current) and not history_only

  record['principal_validated']=record.get('principal') in (valid_names|{record['bidder_id']}) if record.get('kind')=='handler' else True
  if record.get('kind')=='handler':
   role_source=record.get('field_sources',{}).get('role',record['source_id'])
   with db() as c:role_row=c.execute('SELECT excerpt FROM evidence_records WHERE case_id=? AND id=?',(case_id,role_source)).fetchone()
   if role_row and any(x in role_row['excerpt'] for x in ('招标人委托','采购人委托','招标代理机构')):record['principal_validated']=False
  result.append(record)
 from backend.api.s8_platform import source_id,read_s8_platform_source
 with db() as c:
  platform=c.execute('SELECT * FROM s8_platform_records s WHERE s.case_id=? AND NOT EXISTS (SELECT 1 FROM s8_platform_records n WHERE n.supersedes_id=s.id) ORDER BY revision LIMIT 201',(case_id,)).fetchall()
 result.truncated=result.truncated or len(platform)==201
 for row in platform:
  if not read_s8_platform_source(case_id,source_id(row)):continue
  record=json.loads(row['payload'])
  if record['kind'] not in ('handler','member'):continue
  record['source_id']=source_id(row);record['source_type']='platform_event'
  if record['kind']=='handler':
   record['role']='bid_handler';record['principal_validated']=record.get('principal')==record['bidder_id']
  else:record['subject_type']='person'
  result.append(record)
 return result

# Only explicit, same-line labels are interpreted. Extracted values are unverified.
ROLE_LABELS={'授权代理人':'authorization_agent','委托代理人':'authorization_agent','被授权人':'authorization_agent','项目经理':'project_manager','项目负责人':'project_lead','技术负责人':'technical_lead','安全员':'safety_officer','施工员':'construction_officer','质量员':'quality_officer'}
ROLE_PATTERN=re.compile(r'(授权代理人|委托代理人|被授权人|项目经理|项目负责人|技术负责人|安全员|施工员|质量员)\s*[:：]\s*([\u4e00-\u9fff·•]{2,15})(?=$|[\s，,；;。（(])')
ORGANIZATION_PATTERN=re.compile(r'(受托单位|受托机构|委托代理机构)\s*[:：]\s*([^\n，,；;]{4,80})')
_NAME_RIGHT_BOUNDARY=re.compile(r'(?:签字或盖章|签字并盖章|签名或盖章|签字|签名|签章|盖章|印章|公章|日期|电话|手机|联系|身份|证件|职务|授权|委托|单位|名称|地址|邮箱|性别|年龄|或盖章|（|\(|：|:).*$')
_NAME_PLACEHOLDERS=frozenset(('签字','签名','盖章','印章','公章','待填','待填写','详见','见附表','无','略','同上','本人','法定代表人','授权代表','委托代理人','授权代理人','被授权人','项目经理','项目负责人'))

def clean_person_name(raw:str)->str:
 """Truncate trailing bid-form cue words and validate Chinese / ethnic-minority person name."""
 text=re.sub(r'\s+','',str(raw or '')).replace('•','·')
 text=_NAME_RIGHT_BOUNDARY.sub('',text).strip('·')
 if not text or text in _NAME_PLACEHOLDERS:return ''
 if '·' in text:
  parts=[p for p in text.split('·') if p]
  if len(parts)<2 or not (4<=len(text)<=15) or any(not re.fullmatch(r'[\u4e00-\u9fff]{2,8}',p) for p in parts):return ''
  return '·'.join(parts)
 if not re.fullmatch(r'[\u4e00-\u9fff]{2,4}',text):return ''
 return text

def extract_people(documents):
 result=[]
 for document in documents:
  if not document.get('bidder_id'):continue
  from .labelled_fields import field_blocks
  for block in field_blocks(document.get('blocks',[])):
   for match in ROLE_PATTERN.finditer(block.get('text','')):
    label,raw_name=match.groups()
    name=clean_person_name(raw_name)
    if not name:continue
    result.append({'case_id':document['case_id'],'lot_id':document.get('lot_id') or '','bidder_id':document['bidder_id'],'role':ROLE_LABELS[label],'original_role':label,'name':name,'subject_type':'person','source_id':block['source'],'additional_sources':block.get('_label_sources',[]),'source_quality':'ocr_unverified' if block.get('location',{}).get('method')=='ocr' else 'text_unverified','verification_status':'unverified'})
   for match in ORGANIZATION_PATTERN.finditer(block.get('text','')):
    label,name=match.groups();name=name.strip()
    if not any(name.endswith(x) for x in ('公司','事务所','机构','中心','合伙企业')):continue
    result.append({'case_id':document['case_id'],'lot_id':document.get('lot_id') or '','bidder_id':document['bidder_id'],'role':'authorization_agent','original_role':label,'name':name,'subject_type':'organization','source_id':block['source'],'additional_sources':block.get('_label_sources',[]),'source_quality':'ocr_unverified' if block.get('location',{}).get('method')=='ocr' else 'text_unverified','verification_status':'unverified'})
  cells={(x.get('sheet'),x.get('row'),x.get('column')):x for x in document.get('cells',[])}
  for (sheet,row,column),header in cells.items():
   label=str(header.get('raw','')).strip().rstrip(':：')
   if label not in ROLE_LABELS and label not in ('受托单位','受托机构','委托代理机构'):continue
   if not isinstance(column,int):continue
   value=cells.get((sheet,row,column+1))
   name=str(value.get('raw','')).strip() if value else ''
   organization=label in ('受托单位','受托机构','委托代理机构')
   if organization and not (4<=len(name)<=80 and any(name.endswith(x) for x in ('公司','事务所','机构','中心','合伙企业'))):continue
   if not organization:
    name=clean_person_name(name)
    if not name:continue
   result.append({'case_id':document['case_id'],'lot_id':document.get('lot_id') or '','bidder_id':document['bidder_id'],'role':'authorization_agent' if organization else ROLE_LABELS[label],'original_role':label,'name':name,'subject_type':'organization' if organization else 'person','source_id':value['source'],'additional_sources':[header['source']],'verification_status':'unverified'})
 # Associate separately labelled authorization fields only when the document has
 # one unambiguous handler. Never infer a principal from file ownership alone.
 for document in documents:
  handlers=[r for r in result if r['source_id'] in {b['source'] for b in document.get('blocks',[])} and r['role'] in HANDLER_ROLES]
  if len(handlers)!=1:continue
  record=handlers[0]
  for field,labels in [('principal','委托单位|委托主体|委托人名称|授权委托人'),('authorization_scope','授权事项|授权范围')]:
   matches=[]
   for block in document.get('blocks',[]):
    match=re.fullmatch(r'(?:'+labels+r')\s*[:：]\s*([^\n；;]{1,200})',block.get('text','').strip())
    if match:matches.append((match[1].strip(),block['source']))
   if len({v for v,_ in matches})==1:
    record[field]=matches[0][0];record.setdefault('additional_sources',[]).append(matches[0][1]);record.setdefault('field_sources',{})[field]=matches[0][1]
  if record.get('principal'):record['principal_validated']=record['principal']==document.get('bidder_id')

 return result
