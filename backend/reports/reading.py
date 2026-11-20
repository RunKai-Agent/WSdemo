"""Readable HTML and PDF derived solely from an already stored report record."""
import html
import io
import json
import re
from collections import Counter,defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4
from backend.tools.redaction import redact_identifiers

# Inline the shared local stylesheet so exported HTML remains self-contained.
DESIGN_TOKENS=(Path(__file__).resolve().parents[2]/'static/design-tokens.css').read_text()
PRINT_COLORS=dict(re.findall(r'--ws-(primary|text|muted):\s*(#[0-9a-fA-F]{6})',DESIGN_TOKENS))
REPORT_CSS='''
*{box-sizing:border-box}html{background:var(--ws-bg);color:var(--ws-text)}
body{max-width:880px;margin:40px auto;padding:48px 56px;background:var(--ws-surface);border:1px solid var(--ws-border);border-radius:var(--ws-radius);font:15px/1.9 var(--ws-font);overflow-wrap:anywhere}
h1{font-size:28px;line-height:1.45;letter-spacing:-.03em;margin:0;padding:0 0 24px;border-bottom:3px solid var(--ws-primary)}
h2{margin:40px 0 18px;font-size:21px;line-height:1.5;color:var(--ws-primary)}
h3{margin:26px 0 12px;font-size:17px;line-height:1.7;break-after:avoid}
p{margin:10px 0}.meta{margin:20px 0 32px;color:var(--ws-muted);font-size:13px}
details{margin:18px 0;padding:12px 16px;background:var(--ws-subtle);border:1px solid var(--ws-border);border-radius:var(--ws-radius-sm)}
summary{cursor:pointer;color:var(--ws-primary);font-weight:600;min-height:28px}details[open] summary{margin-bottom:12px}
a{color:var(--ws-primary);text-underline-offset:3px}.links{display:inline-block;font-size:13px;margin-left:8px}
a:focus-visible,summary:focus-visible{outline:3px solid var(--ws-primary);outline-offset:4px;border-radius:2px}
nav{display:flex;flex-wrap:wrap;gap:12px;margin-top:40px;padding-top:24px;border-top:1px solid var(--ws-border);font-size:13px}
nav a{padding:8px 12px;min-height:40px;border:1px solid var(--ws-border);border-radius:var(--ws-radius-sm);text-decoration:none}
nav a:hover{background:var(--ws-primary-soft);border-color:var(--ws-primary)}
@media(max-width:600px){html{background:var(--ws-surface)}body{margin:0;padding:28px 20px;border:0;border-radius:0}h1{font-size:24px}h2{font-size:20px;margin-top:32px}nav a{flex:1 1 auto;text-align:center}}
@media print{@page{size:A4;margin:18mm}html,body{background:#fff}body{max-width:none;margin:0;padding:0;border:0;font-size:10pt;color:#23384b}h1{font-size:20pt}h2{font-size:15pt}h3{font-size:12pt}nav,.links{display:none}details{background:transparent;border:0;border-left:2px solid #dce5ed;border-radius:0;break-inside:auto}details::details-content{display:block;content-visibility:visible}details>summary{display:none}details>*{display:block}p{orphans:3;widows:3}}
'''

ROLES={'bid':'投标文件','quote':'报价材料','tender_template':'招标模板','history':'历史投标记录','supplement':'补充材料','unconfirmed':'用途未确认的材料'}
DECISIONS={'confirmed':'确认线索','excluded':'排除线索','needs_more':'需要补充核实'}
LABELS={'compare_documents':'相同正文','analyze_quote_pattern':'报价比较','extract_and_link_entities':'人员与联系方式','screen_history':'历史投标记录','screen_participation':'陪标业务事实','inspect_company_mentions':'主体名称引用','compare_file_metadata':'文件声明信息','screen_bid_handlers':'投标办理人','screen_management_members':'拟派管理人员','inspect_mixed_documents':'材料中的主体字段'}

def aliases(s):
 bases={f['id']:((f.get('bidder_id') or '')+ROLES.get(f['role'],'材料')) for f in s['files']}
 counts=Counter(bases.values());seen=Counter();result={}
 for f in s['files']:
  base=bases[f['id']];seen[base]+=1
  result[f['id']]=base+(f'（{seen[base]}）' if counts[base]>1 else '')
 return result

def reader_text(s):
 names=aliases(s);replacements={f['name']:names[f['id']] for f in s['files']}
 ids={s.get('screen_id',''),s['screen'].get('snapshot_key',''),s['screen'].get('input_rules_key','')}
 for record in [*s['files'],*s['evidence'].values()]:ids.update(str(record.get(k) or '') for k in ('id','sha','content_hash'))
 replacements.update({value:'' for value in ids if value})
 pattern=re.compile('|'.join(re.escape(value) for value in sorted(replacements,key=len,reverse=True))) if replacements else None
 def clean(text):
  text=str(text)
  if pattern:text=pattern.sub(lambda match:replacements[match[0]],text)
  from backend.material_analysis.presentation import prose
  return prose(text)
 return clean

def location(e,names):
 l=e['source_location'];label=names.get(e.get('file_id'),e.get('name') or '业务记录')
 if l.get('page'):label+=f" · 第{l['page']}页"
 elif l.get('sheet'):
  label+=' · '+str(l['sheet'])
  if l.get('row'):label+=f" 第{l['row']}行"
  elif l.get('address'):label+='!'+str(l['address'])
 elif l.get('line'):label+=f" · 第{l['line']}行"
 if l.get('method')=='ocr':label+='（OCR识别，需对照原件）'
 return label

def quote_parties(d):
 items=d.get('items',[])
 files=items[0].get('files',{}) if items else {}
 return files.get('a',{}).get('bidder') or '第一份报价',files.get('b',{}).get('bidder') or '第二份报价'

def finding_text(v):
 d=v['detail'].get('prior',v['detail']);kind=v['kind'];subjects='、'.join(dict.fromkeys(d.get('subjects',[])))
 if kind=='analyze_quote_pattern':
  items=d.get('items',[]);amounts=[(Decimal(str(x['a_amount'])),Decimal(str(x['b_amount']))) for x in items if x.get('a_amount') is not None and x.get('b_amount') is not None]
  a,b=quote_parties(d)
  if amounts and len(amounts)==len(items) and all(x>0 for x,y in amounts):
   x0,y0=amounts[0]
   if all(y*x0==y0*x for x,y in amounts):
    if x0==y0:return f"{len(items)}个可比清单项中，{a}与{b}报价均相同"
    pct=(y0-x0)*100/x0
    if pct*x0==(y0-x0)*100:
     number=format(abs(pct),'.4f').rstrip('0').rstrip('.')
     if Decimal(number)==0:number=format(abs(pct),'.3E')
     approximate='约' if Decimal(number)!=abs(pct) else ''
     return f"{len(items)}个可比清单项中，{b}报价均比{a}{'高' if pct>0 else '低'}{approximate}{number}%"
    return f"{len(items)}个可比清单项中，{a}与{b}报价呈固定比例"
  return '报价呈'+'、'.join(d.get('patterns',[])) if d.get('patterns') else '报价规律待核实'
 if kind=='compare_documents':return f"两份材料存在{d.get('length',len(d.get('text','')))}字相同正文"
 if kind=='screen_history':
  labels={'R028':'相同报价','R024':'接近中标价的报价'}
  return '历史项目 '+str(d.get('project_id','未标明'))+'出现'+'、'.join(labels.get(x,x) for x in d.get('indicators',[]))
 if kind=='extract_and_link_entities' and d.get('value'):
  if d.get('kind') in ('phone','联系电话','电话'):return subjects+'登记的联系电话相同：'+str(d['value'])
  return subjects+'均登记'+str(d.get('kind') or '人员')+'为'+str(d['value'])
 if d.get('subject_names'):
  roles={'bid_handler':'办理人','project_manager':'项目经理','project_lead':'项目负责人'}
  return subjects+'均登记'+ '、'.join(dict.fromkeys(roles.get(v,v) for v in d.get('roles',[])))+'为'+ '、'.join(dict.fromkeys(d['subject_names']))
 return d.get('interpretation') or d.get('title') or LABELS.get(kind,'待核查记录')

def business_excerpt(e):
 record=json.loads(e['excerpt']);data=record.get('data',{})
 fields={'bidder_id':'投标人','lot_id':'标段','event_type':'事件','occurred_at':'发生时间','amount':'金额','currency':'币种','source_ref':'记录出处','name':'姓名','role':'岗位','status':'状态','kind':'记录类型','start_at':'开始时间','end_at':'结束时间','note':'说明','reason':'说明','value':'内容','principal':'委托单位','authorization_scope':'授权事项','price_basis_label':'报价口径','confirmation_method':'确认方式'}
 values=[]
 for group in (record,data,data.get('event',{}),data.get('event',{}).get('payload',{})):
  for key,label in fields.items():
   value=group.get(key)
   if value is not None and value!='' and not isinstance(value,(dict,list)):values.append(label+'：'+str(value))
 return '；'.join(dict.fromkeys(values))

def sources(s,ids):
 names=aliases(s);groups=defaultdict(list)
 for eid in dict.fromkeys(ids):
  if eid not in s['evidence']:continue
  e=s['evidence'][eid];l=e['source_location'];key=(e.get('file_id',eid),l.get('page'),l.get('sheet'),l.get('row'),l.get('line'))
  groups[key].append(eid)
 for key in sorted(groups,key=lambda k:(k[0],k[1] or 0,k[2] or '',k[3] or 0,k[4] or 0)):
  values=groups[key]
  records=[s['evidence'][eid] for eid in values];first=records[0]
  if first.get('source_type'):
   # Keep typed business records reachable without printing their internal JSON.
   yield ('source',location(first,names)+'：'+business_excerpt(first),values)
  else:
   records.sort(key=lambda e:(e['source_location'].get('column',0),e['source_location'].get('address','')))
   text='；'.join(dict.fromkeys(e['excerpt'] for e in records))
   yield ('source',location(first,names)+'：'+text,values)

def sections(s):
 yield ('title',('【合成演示】' if s['synthetic'] else '')+'围串标线索调查报告',[])
 time=datetime.fromisoformat(s['created_at']).astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M')
 yield ('meta',f"{s['case']['name']} · 材料版本 {s['material_revision']} · {time}（北京时间）",[])
 if s.get('risk_summary'):
  view=s['risk_summary'];yield ('h','调查结论',[]);yield ('p',view['summary'],[])
  for item in view['items']:
   yield ('sub',item['title']+'：'+item['label'],[]);yield ('p',item['reason'],[])
   for gap in item.get('remaining',[]):yield ('p','需补充：'+gap,[])
   for review in item.get('reviews',[]):yield ('p',DECISIONS.get(review['decision'],'人工复核')+'：'+review['note'],[])
   yield from sources(s,item['evidence_ids'])
  for item in view.get('pending_items',[]):
   yield ('sub',item['title']+'：'+('待人工复核' if item.get('manual_review_required') else '待调查'),[])
   yield ('p',item.get('reason',''),[])
   if item.get('next_check'):yield ('p',item['next_check'],[])
   yield from sources(s,item.get('evidence_ids',[]))
  for item in view['material_requests']:yield ('p','需要补充或确认材料：'+item['title'],[])
  investigation=view.get('investigation')
  if investigation and investigation.get('run_id'):
   yield ('h','上次深度调查结论' if investigation.get('historical') else '深度调查结论',[]);yield ('p',investigation['summary'],[])
   for item in investigation.get('conclusions',[]):
    yield ('sub',item['title']+'：'+item['label'],[]);yield ('p',item['reason'],[]);yield from sources(s,item['evidence_ids'])
  for item in ([] if investigation else view.get('specified_results',[])):
   yield ('sub','指定问题核对：'+item['title'],[]);yield ('p',item['reason'],[]);yield from sources(s,item['evidence_ids'])
  for review in view.get('reviewed_exclusions',[]):yield ('p','人工复核已排除：'+review['title']+'；'+review['note'],[])
  yield ('p',view['scope_notice'],[])
  return
 screen=s['screen'];assessment=screen.get('assessment') or {};view=screen.get('presentation')
 if not view and assessment:
  from backend.tools.screen_presentation import summarize
  view=summarize(screen,lambda eid:s['evidence'].get(eid))
 # Deterministic exclusions remain readable without exposing engine thresholds.
 for group in screen.get('results',[]):
  if group.get('tool')=='analyze_quote_pattern' and group.get('exclusions'):
   metrics=group.get('metrics',{});parties=(group.get('contract') or {}).get('parties',[])
   names='、'.join(str(p.get('file_name') or p.get('bidder') or '报价材料') for p in parties)
   yield ('p','对应材料：'+names+f"；匹配 {metrics.get('matched_count',0)} 条；有效 {metrics.get('valid_count',0)} 条；排除诊断明细 {metrics.get('excluded_entries',0)} 条。排除条目不作为异常判断依据。",[])
 # Findings carry the original candidate values and the review version, unlike
 # historical presentation summaries such as “记录存在关联”.
 merged=[]
 for original in s['findings']:
  same=next((v for v in merged if v['evidence_ids'] and set(v['evidence_ids'])==set(original['evidence_ids']) and set(v['detail'].get('subjects',[]))==set(original['detail'].get('subjects',[])) and (v['detail'].get('value') in original['detail'].get('subject_names',[]) or original['detail'].get('value') in v['detail'].get('subject_names',[])) and {v['kind'],original['kind']}=={'extract_and_link_entities','screen_management_members'}),None)
  if same is not None:
   same['reviews']+=original['reviews']
   if original['kind']=='screen_management_members':same.update(kind=original['kind'],detail=original['detail'])
  else:merged.append({**original,'reviews':list(original['reviews'])})
 def category(v):
  if v['reviews'] and v['reviews'][-1]['decision']=='excluded':return 'excluded'
  if v['status']=='explained':return 'explained'
  records=[r for r in (view or {}).get('candidate_records',[]) if r['tool']==v['kind'] and r['evidence_ids'] and set(r['evidence_ids'])==set(v['evidence_ids'])]
  if records and all(r['category'] in ('excluded','explained','general') for r in records):return records[0]['category']
  issue=next((i for i in assessment.get('issues',[]) if i['id']==v['detail'].get('id')),None)
  if issue and issue.get('investigation_status')=='explained':return 'explained'
  return 'pending'
 merged.sort(key=lambda v:category(v)!='pending');heading=None
 for index,v in enumerate(merged,1):
  status=category(v);section='调查发现与待核实事项' if status=='pending' else '已核实的事项'
  if section!=heading:yield ('h',section,[]);heading=section
  if status!='pending':yield ('p',{'excluded':'该项已被人工排除。','explained':'该项已有正常解释。','general':'该项为一般材料内容重复。'}[status],[])
  d=v['detail'].get('prior',v['detail']);yield ('sub',f"{index}. {finding_text(v)}",[])
  if d.get('text'):yield ('p',d['text'],[])
  if v['kind'] in ('screen_management_members','screen_bid_handlers') and d.get('relation')=='name_match_needs_review':yield ('p','需核对是否为同一人。',[])
  elif v['kind'] not in ('extract_and_link_entities','screen_management_members') and d.get('interpretation') and d['interpretation']!=finding_text(v):yield ('p',d['interpretation'],[])
  if d.get('items'):yield ('sources_begin',f"查看{len(d['items'])}项报价",[])
  for item in d.get('items',[]):
   key=' / '.join(map(str,item.get('key',[])))
   a=item.get('a_amount');b=item.get('b_amount')
   if a is not None and b is not None:
    labels={'unit_price':'单价','total_price':'合价'}
    parties=quote_parties(d);currency={'CNY':'人民币'}.get(item.get('currency'),item.get('currency',''))
    yield ('p',f"清单 {key}：{parties[0]} {a}，{parties[1]} {b}；{currency}，{item.get('tax_basis','')}，{labels.get(item.get('price_basis'),'报价口径待核对')}。",[])
   if item.get('a_review_revision') or item.get('b_review_revision'):yield ('p',f"人工核验报价：{quote_parties(d)[0]} {a}，{quote_parties(d)[1]} {b}。",[])
  if d.get('items'):yield ('sources_end','',[])
  for review in v['reviews']:yield ('p',f"人工复核：{DECISIONS.get(review['decision'],review['decision'])}。{review['note']}",[])
  yield ('sources_begin','核对依据',[])
  yield from sources(s,v['evidence_ids']+v['detail'].get('template_evidence_ids',[]))
  yield ('sources_end','',[])
 if not s['findings']:yield ('p','本次记录未列出待复核候选。',[])
 for issue in (view or {}).get('issues',[]):
  if any(v['detail'].get('id')==issue['id'] for v in s['findings']):continue
  yield ('sub',issue['summary'],[])
  yield from sources(s,issue['evidence_ids'])
 hypotheses=[h for h in assessment.get('hypotheses',[]) if h.get('task_kind') not in ('material_analysis','discovery')]
 if hypotheses:
  yield ('h','逐项调查结果',[])
  statuses={'supported':'事实得到支持','explained':'已有正常解释','needs_materials':'等待材料','incomplete':'调查未完成','pending':'待调查','superseded':'已由后续调查替代'}
  for h in hypotheses:
   yield ('sub',h['statement'],[]);yield ('p',statuses[h['status']]+'。'+h.get('stop_reason',''),[])
   for gap in h.get('unresolved',[]):yield ('p','待核实：'+gap,[])
   yield from sources(s,h.get('support',[])+h.get('counterevidence',[]))
 elif s.get('run'):
  run_labels={'completed':'已完成，未保存逐项结论','failed':'未完成','waiting_input':'等待补充材料','running':'进行中','queued':'等待执行','cancelled':'已取消','recoverable':'待继续','partial':'未完成'}
  yield ('p','深度调查'+run_labels[s['run']['status']]+'。',[])
 else:yield ('p','尚未开展深度调查。',[])
 tasks=(view or {}).get('tasks',[])
 if tasks:
  yield ('h','待核实事项',[])
  for task in tasks:yield ('p',task['summary'],[])
 # Failed/absent inputs affect interpretation. Retain the concrete condition
 # next to its check; do not repeat generic cautions about risk or snapshots.
 for group in screen['results']:
  if group.get('status') in ('needs_input','error','partial'):
   for warning in group.get('warnings',[]):
    if any(word in warning for word in ('缺少','尚未','失败','无法','未接入','未确认')):yield ('p',LABELS.get(group['tool'],'材料检查')+'：'+warning,[])
 if s.get('unresolved'):
  yield ('h','需重新核查的事项',[])
  for item in s['unresolved']:yield ('p',LABELS.get(item['kind'],'历史线索')+f"仍为材料版本 {item['last_revision']} 的记录，需按本报告材料核对。",[])
 if s.get('material_analysis'):
  yield ('h','多维核查与补充调查',[])
  for item in s['material_analysis']:
   p=item['payload'];decision=item['reviews'][-1]['decision'] if item.get('reviews') else ''
   state=DECISIONS.get(decision,{'clue':'待核查','supported':'有依据的判断','explained':'已有合理解释','incomplete':'未完成','needs_materials':'待补材料'}.get(item['state'],'待核查'))
   yield ('p',p.get('title','材料核查')+'：'+state+'。'+p.get('reason',''),[])
   for gap in p.get('remaining',[]):yield ('p','需补充或核实：'+str(gap),[])
   for limitation in p.get('limitations',[]):yield ('p',str(limitation),[])
   for review in item.get('reviews',[]):yield ('p',DECISIONS.get(review['decision'],'人工复核')+'：'+review['note'],[])
   yield from sources(s,item['evidence_ids'])
 if s.get('historical_findings'):
  yield ('h','既往人工复核',[])
  for finding in s['historical_findings']:
   for review in finding['reviews']:yield ('p',DECISIONS.get(review['decision'],review['decision'])+'。'+review['note'],[])

def render_html(s,hash_,report_id=None):
 parts=[];clean=reader_text(s)
 for typ,text,refs in sections(s):
  if typ=='sources_begin':parts.append('<details><summary>'+html.escape(text)+'</summary>');continue
  if typ=='sources_end':parts.append('</details>');continue
  tag={'title':'h1','h':'h2','sub':'h3'}.get(typ,'p');line=html.escape(clean(text))
  if refs:
   e=s['evidence'][refs[0]]
   if e.get('file_id'):
    href='/#/projects/'+quote(s['case']['id'],safe='')+'/documents?file='+quote(e['file_id'],safe='')
    line+=f' <span class="links"><a href="{href}">查看材料</a></span>'
  binding=' data-evidence-ids="'+html.escape(' '.join(refs),quote=True)+'"' if refs else ''
  parts.append(f'<{tag}'+(' class="meta"' if typ=='meta' else '')+binding+'>'+line+f'</{tag}>')
 if report_id:
  rid=quote(report_id,safe='');parts.append(f'<nav><a href="/api/reports/{rid}/pdf">打开 PDF</a><a href="/api/reports/{rid}/html?view=original">查看生成时原版</a><a href="/api/reports/{rid}/pdf?view=original">原版 PDF</a></nav>')
 return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>调查报告</title><style>'+DESIGN_TOKENS+REPORT_CSS+'</style></head><body><main aria-label="调查报告">'+ '\n'.join(parts)+'</main></body></html>').encode()

def render_pdf(s,hash_):
 from backend.reports.service import FONT
 if not FONT.is_file():raise RuntimeError('缺少随项目提供的中文字体 Noto Sans SC')
 pdfmetrics.registerFont(TTFont('ReportChinese',str(FONT)))
 styles={kind:ParagraphStyle(kind,fontName='ReportChinese',fontSize=size,leading=leading,spaceAfter=8,spaceBefore=18 if kind=='h' else 12 if kind=='sub' else 0,keepWithNext=kind in ('title','h','sub'),wordWrap='CJK',textColor=colors.HexColor(PRINT_COLORS['primary' if kind in ('title','h') else 'muted' if kind in ('meta','source') else 'text'])) for kind,size,leading in [('title',19,28),('h',13,21),('sub',11,18),('p',9,15),('meta',8,14),('source',8,13)]}
 buf=io.BytesIO();doc=SimpleDocTemplate(buf,pagesize=A4,rightMargin=45,leftMargin=45,topMargin=48,bottomMargin=48,title='线索调查报告',invariant=1)
 story=[];clean=reader_text(s)
 for kind,text,refs in sections(s):
  if kind in ('sources_begin','sources_end'):continue
  story.append(Paragraph(html.escape(clean(text)).replace('\n','<br/>'),styles[kind]))
 def footer(canvas,doc):
  canvas.setFont('ReportChinese',8);canvas.setFillColor(colors.HexColor(PRINT_COLORS['muted']));canvas.drawRightString(A4[0]-45,27,str(doc.page))
 doc.build(story,onFirstPage=footer,onLaterPages=footer);return buf.getvalue()
