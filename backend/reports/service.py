"""Immutable, case-scoped report snapshots; no model-generated facts."""
import hashlib,html,io,json,uuid,re,threading
from datetime import datetime,timezone
from pathlib import Path
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,KeepTogether
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from backend.db import db
from backend.agent.graph import verify_id
from backend.tools.redaction import redact_identifiers

FONT=Path(__file__).resolve().parents[2]/'third_party/fonts/NotoSansSC-Regular.ttf'
LABELS={'compare_documents':'文本与模板比对','analyze_quote_pattern':'报价规律','extract_and_link_entities':'主体关联','screen_history':'历史投标指标','screen_participation':'陪标业务事实','inspect_company_mentions':'主体名称引用','compare_file_metadata':'文件声明元数据','screen_bid_handlers':'办理人线索','screen_management_members':'项目管理成员线索','inspect_mixed_documents':'疑似文件混装'}
STATES={'ok':'已核查','partial':'部分核查','needs_input':'材料不足','error':'核查失败'}
REPORT_LOCK=threading.Lock()
DECISIONS={'confirmed':'确认线索','excluded':'排除线索','needs_more':'需要补充'}

def snapshot(case_id,synthetic):
 with db() as c:
  c.execute('BEGIN')
  case=c.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone();revision=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  if not case or not revision:raise LookupError('项目不存在')
  rev=revision['revision'];screen=c.execute('SELECT id,result_json FROM screen_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,rev)).fetchone()
  if not screen:raise ValueError('请先对当前材料版本完成确定性初筛')
  result=json.loads(screen['result_json'])
  files=[dict(x) for x in c.execute('SELECT f.id,f.name,f.sha,f.kind,m.role,m.bidder_id FROM files f JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=? ORDER BY f.id',(case_id,))]
  rows=c.execute('''SELECT f.kind,f.id finding_id,v.* FROM case_findings f JOIN case_finding_versions v ON v.id=(SELECT vv.id FROM case_finding_versions vv WHERE vv.finding_id=f.id ORDER BY material_revision DESC LIMIT 1) WHERE f.case_id=? AND v.material_revision=? ORDER BY f.kind,f.id''',(case_id,rev)).fetchall()
  findings=[];ids=set()
  for row in rows:
   v=dict(row);v['evidence_ids']=json.loads(v.pop('evidence_json'));v['detail']=json.loads(v.pop('detail_json'));v['reviews']=[dict(r) for r in c.execute('SELECT id,decision,note,created_at FROM finding_reviews WHERE version_id=? ORDER BY rowid',(v['id'],))]
   ids.update(v['evidence_ids']);ids.update(v['detail'].get('template_evidence_ids',[]));findings.append(v)
  if any(x.get('findings_candidates') for x in result['results']) and not findings:raise ValueError('当前初筛尚未建立线索版本，请重新初筛')
  for group in result['results']:
   ids.update(group.get('evidence_ids',[]))
  if len(ids)>500 or len(findings)>300:raise ValueError('报告证据超过演示上限')
  evidence={};file_hashes={}
  for eid in sorted(ids):
   if eid.startswith(('business:','metadata:','s8platform:')):
    from backend.tools.business_screen import read_business_source
    from backend.tools.file_metadata import read_metadata_source
    from backend.api.s8_platform import read_s8_platform_source
    source=read_business_source(case_id,eid) or read_metadata_source(case_id,eid) or read_s8_platform_source(case_id,eid)
    if not source:raise ValueError('业务来源不存在或不属于本项目')
    evidence[eid]={'id':eid,'name':source.get('name','业务记录'),'source_location':{},'excerpt':json.dumps(source,ensure_ascii=False),'source_type':source['source_type']}
    continue
   e=c.execute('SELECT e.id,e.file_id,e.source_location,e.excerpt,e.content_hash,f.name,f.sha FROM evidence_records e JOIN files f ON f.id=e.file_id WHERE e.id=? AND e.case_id=?',(eid,case_id)).fetchone()
   if not e or not verify_id(case_id,eid,file_hashes):raise ValueError('存在无效或不属于项目的证据，不能生成报告')
   e=dict(e);e['source_location']=json.loads(e['source_location']);evidence[eid]=e
  unresolved=[dict(x) for x in c.execute('''SELECT f.id,f.kind,MAX(v.material_revision) last_revision FROM case_findings f JOIN case_finding_versions v ON v.finding_id=f.id WHERE f.case_id=? GROUP BY f.id HAVING MAX(v.material_revision)<>?''',(case_id,rev))]
  max_review=c.execute('SELECT COALESCE(MAX(r.rowid),0) FROM finding_reviews r JOIN case_finding_versions v ON v.id=r.version_id WHERE v.case_id=?',(case_id,)).fetchone()[0]
  run=c.execute('SELECT id,status,material_revision FROM agent_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,rev)).fetchone()
 return redact_snapshot({'case':dict(case),'material_revision':rev,'screen_id':screen['id'],'review_revision':max_review,'run':dict(run) if run else None,'synthetic':bool(synthetic),'created_at':datetime.now(timezone.utc).isoformat(),'files':files,'screen':result,'findings':findings,'unresolved':unresolved,'evidence':evidence})

def location(e):
 l=e['source_location'];label=f"{e['name']} · "+(f"第{l['page']}页" if l.get('page') else f"{l['sheet']}!{l['address']}" if l.get('sheet') else f"第{l['line']}行" if l.get('line') else '原文')
 if l.get('bbox') and l.get('method')=='ocr':label+=' · OCR区域 '+','.join(f'{v:.4f}' for v in l['bbox'])+'（相对坐标，待核验）'
 return label

def sections(s):
 yield ('title',('【合成演示】' if s['synthetic'] else '')+'围串标线索调查报告')
 yield ('p',f"项目：{s['case']['name']} | 材料版本：{s['material_revision']} | 快照时间：{s['created_at']}")
 yield ('p','本报告供核查线索使用。请结合原件和人工调查复核，报告本身不构成串通或违法认定。')
 yield ('h','一、范围与材料')
 for f in s['files']:yield ('p',f"{f['name']} | {f['role']} | {f['bidder_id'] or '未绑定主体'} | SHA-256 {f['sha']}")
 yield ('h','二、核查范围与材料缺口')
 for group in s['screen']['results']:
  yield ('p',f"{LABELS.get(group['tool'],group['tool'])}：{STATES.get(group['status'],group['status'])}；候选 {len(group.get('findings_candidates',[]))} 条。")
  for w in group.get('warnings',[]):yield ('p','限制 / 缺口：'+str(w))
  if group['tool'] in ('screen_bid_handlers','screen_management_members','inspect_mixed_documents'):
   yield ('p','核查规则版本：'+str(group.get('version','未知'))+'；覆盖范围：'+json.dumps(group.get('coverage',{}),ensure_ascii=False))
  if group['tool']=='screen_participation':
   yield ('p','业务核查规则版本：'+str(group.get('version','未知')))
   yield ('p','业务核查范围与事实：'+json.dumps({'coverage':group.get('coverage'),'metrics':group.get('metrics')},ensure_ascii=False))
  if group['tool']=='analyze_quote_pattern':
   metrics=group.get('metrics',{})
   yield ('p','报价规则版本及参数：'+json.dumps(metrics.get('rule_config',{}),ensure_ascii=False))
   yield ('p','报价核查统计：'+json.dumps({k:metrics.get(k) for k in ('valid_count','ratio_median','ratio_share','difference_median','difference_share','repeat_share','linear')},ensure_ascii=False))
   yield ('p','报价覆盖范围：'+json.dumps(group.get('coverage',{}),ensure_ascii=False))
  if group.get('exclusions'):
   yield ('p',f"反证及排除项：{len(group['exclusions'])} 条。")
   for exclusion in group['exclusions']:
    refs=[exclusion.get(k) for k in ('document','template','evidence_id') if exclusion.get(k) in s['evidence']]
    refs+= [eid for eid in exclusion.get('evidence_ids',[]) if eid in s['evidence']]
    reason=exclusion.get('reason') or exclusion.get('interpretation') or ('模板覆盖：'+str(exclusion.get('text','')))
    yield ('p','排除说明：'+str(reason))
    for eid in refs:
     e=s['evidence'][eid];yield ('e',f"反证 [{eid}] {location(e)}：{e['excerpt']}")
 for w in s['screen'].get('warnings',[]):yield ('p','材料缺口：'+str(w))
 for item in s['unresolved']:yield ('p',f"待重新核查的旧线索：{LABELS.get(item['kind'],item['kind'])}，线索编号 {item['id']}，上次材料版本 {item['last_revision']}。")
 yield ('h','三、线索、证据及复核')
 if not s['findings']:yield ('p','目前没有可列出并附上证据的候选线索，仍不能排除风险。')
 for i,v in enumerate(s['findings'],1):
  yield ('sub',f"{i}. {LABELS.get(v['kind'],v['kind'])} | {'模板已解释' if v['status']=='explained' else '待复核候选'}")
  detail=v['detail'];old=detail.get('prior',detail)
  if old.get('text'):yield ('p','匹配片段：'+old['text'])
  if old.get('patterns'):yield ('p','规律：'+'、'.join(old['patterns'])+'（演示阈值，不代表统计显著性）')
  for item in old.get('items',[]):
   if item.get('a_review_revision') or item.get('b_review_revision'):
    yield ('p',f"人工核验报价 {item.get('key')}：甲 {item.get('a_amount')}（核验版本 {item.get('a_review_revision')}），乙 {item.get('b_amount')}（核验版本 {item.get('b_review_revision')}）；字段来源：{item.get('a_field_sources',{})} / {item.get('b_field_sources',{})}")
  if old.get('value'):yield ('p','关联字段：'+str(old['value']))
  if v['kind'] in ('screen_bid_handlers','screen_management_members','inspect_mixed_documents'):
   if old.get('synthetic'):yield ('p','来源性质：合成演示记录。')
   yield ('p','线索事实：'+str(old.get('interpretation','待人工核验')))
   if old.get('subjects'):yield ('p','投标主体：'+' / '.join(map(str,old['subjects'])))
   if old.get('roles'):yield ('p','双方原角色或动作：'+' / '.join(map(str,old['roles'])))
   if old.get('subject_names'):yield ('p','双方人员或机构名称：'+' / '.join(map(str,old['subject_names'])))
   if old.get('authorization_scopes'):yield ('p','双方授权范围：'+' / '.join(map(str,old['authorization_scopes'])))
   if old.get('owner_bidder_id'):yield ('p',f"材料归属：{old['owner_bidder_id']}；其他主体：{old.get('mentioned_bidder_id','未知')}；字段：{old.get('field','未知')}。")

  for eid in v['evidence_ids']:
   e=s['evidence'][eid];yield ('e',f"支持 [{eid}] {location(e)}：{e['excerpt']}")
  for eid in detail.get('template_evidence_ids',[]):
   e=s['evidence'][eid];yield ('e',f"模板反证 [{eid}] {location(e)}：{e['excerpt']}")
  if v['reviews']:
   for r in v['reviews']:yield ('p',f"人工复核：{DECISIONS.get(r['decision'],r['decision'])}；{r['note'] or '无说明'}；{r['created_at']}")
  else:yield ('p','人工复核：本版本尚未复核。')
 yield ('h','四、快照及局限')
 yield ('p',f"初筛记录：{s['screen_id']}；人工复核序号：{s['review_revision']}；Agent任务：{s['run']['id'] if s['run'] else '未关联'}。")
 yield ('p','证据对应报告生成时的材料版本和原件哈希。模型未参与事实生成。后续材料或复核变化不会改写本报告。')

def redact_snapshot(value):
 if isinstance(value,dict):return {key:redact_snapshot(item) for key,item in value.items()}
 if isinstance(value,list):return [redact_snapshot(item) for item in value]
 return redact_identifiers(value) if isinstance(value,str) else value

def render_html(s,hash_):
 parts=[]
 for typ,text in sections(s):
  tag={'title':'h1','h':'h2','sub':'h3','p':'p','e':'p'}[typ];line=html.escape(redact_identifiers(text))
  if typ=='e':
   match=re.search(r'\[([a-f0-9]{24})\]',text)
   if match:
    eid=match.group(1);e=s['evidence'][eid];page=e['source_location'].get('page');line+=f' <a href="/api/cases/{s["case"]["id"]}/evidence/{eid}">查看证据</a> <a href="/api/files/{e["file_id"]}'+(f'#page={page}' if page else '')+'">打开原件</a>'
  parts.append(f'<{tag}>{line}</{tag}>')
 body='\n'.join(parts);return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>调查报告</title><style>body{{max-width:900px;margin:48px auto;padding:0 24px;font:16px/1.75 sans-serif;color:#253242}}h1{{border-bottom:3px solid #325e85;padding-bottom:18px}}h2{{margin-top:32px;color:#325e85}}p{{overflow-wrap:anywhere}}small{{color:#687686}}</style></head><body>{body}<hr><small>快照 SHA-256：{hash_}</small></body></html>'''.encode()

def render_pdf(s,hash_):
 if not FONT.is_file():raise RuntimeError('缺少随项目提供的中文字体 Noto Sans SC')
 pdfmetrics.registerFont(TTFont('ReportChinese',str(FONT)))
 styles={
  'title':ParagraphStyle('title',fontName='ReportChinese',fontSize=18,leading=26,alignment=TA_CENTER,spaceAfter=18),
  'h':ParagraphStyle('heading',fontName='ReportChinese',fontSize=13,leading=20,spaceBefore=14,spaceAfter=6,textColor=colors.HexColor('#325e85')),
  'sub':ParagraphStyle('sub',fontName='ReportChinese',fontSize=11,leading=18,spaceBefore=8,spaceAfter=4),
  'p':ParagraphStyle('body',fontName='ReportChinese',fontSize=9,leading=15,wordWrap='CJK',spaceAfter=5),
  'e':ParagraphStyle('evidence',fontName='ReportChinese',fontSize=8,leading=13,wordWrap='CJK',leftIndent=10,spaceAfter=5)}
 buf=io.BytesIO();doc=SimpleDocTemplate(buf,pagesize=A4,rightMargin=45,leftMargin=45,topMargin=48,bottomMargin=48,title='线索调查报告')
 story=[Paragraph(html.escape(redact_identifiers(text)).replace('\n','<br/>'),styles[typ]) for typ,text in sections(s)]
 story.append(Spacer(1,10));story.append(Paragraph('快照 SHA-256：'+hash_,styles['e']))
 def footer(canvas,doc):
  canvas.setFont('ReportChinese',8);canvas.setFillColor(colors.HexColor('#77818d'));canvas.drawString(45,27,'线索辅助研判 · 需人工复核');canvas.drawRightString(A4[0]-45,27,str(doc.page))
 doc.build(story,onFirstPage=footer,onLaterPages=footer);return buf.getvalue()

def create(case_id,synthetic=False):
 if not REPORT_LOCK.acquire(blocking=False):raise ValueError('已有报告正在生成，请稍后重试')
 try:return _create(case_id,synthetic)
 finally:REPORT_LOCK.release()

def _create(case_id,synthetic=False):
 s=snapshot(case_id,synthetic);raw=json.dumps(s,ensure_ascii=False,sort_keys=True,separators=(',',':'));hash_=hashlib.sha256(raw.encode()).hexdigest();html_data=render_html(s,hash_);pdf_data=render_pdf(s,hash_);rid=uuid.uuid4().hex
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  now=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(case_id,)).fetchone()
  last=c.execute('SELECT COALESCE(MAX(r.rowid),0) FROM finding_reviews r JOIN case_finding_versions v ON v.id=r.version_id WHERE v.case_id=?',(case_id,)).fetchone()[0]
  latest=c.execute('SELECT id FROM screen_runs WHERE case_id=? AND material_revision=? ORDER BY rowid DESC LIMIT 1',(case_id,s['material_revision'])).fetchone()
  if not now or now['revision']!=s['material_revision'] or last!=s['review_revision'] or not latest or latest['id']!=s['screen_id']:raise ValueError('生成期间材料或复核已变化，请重试')
  c.execute('INSERT INTO report_snapshots(id,case_id,material_revision,review_revision,snapshot_hash,snapshot_json,html_blob,pdf_blob,created_at) VALUES(?,?,?,?,?,?,?,?,?)',(rid,case_id,s['material_revision'],s['review_revision'],hash_,raw,html_data,pdf_data,s['created_at']))
 return {'id':rid,'material_revision':s['material_revision'],'snapshot_hash':hash_,'created_at':s['created_at']}
