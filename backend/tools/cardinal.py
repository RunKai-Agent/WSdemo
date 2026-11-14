"""Validate mapped bids, execute the upstream Cardinal binary, return its output."""
import csv,io,json,subprocess,math
from decimal import Decimal,InvalidOperation
from pathlib import Path
from .contracts import ToolResult

ROOT=Path(__file__).resolve().parents[2]
BINARY=ROOT/'third_party/cardinal/ocdscardinal-0.0.9-macos-arm/ocdscardinal'
SETTINGS=ROOT/'fixtures/demo/p3/cardinal.ini'
REQUIRED={'project_id','bidder_id','amount','currency','bid_status','winner','price_only'}

def screen_history(text,revision=0):
 if not text.strip():return ToolResult(status='needs_input',tool='screen_history',warnings=['未提供历史投标数据'])
 reader=csv.DictReader(io.StringIO(text))
 missing=REQUIRED-set(reader.fieldnames or [])
 if missing:return ToolResult(status='needs_input',tool='screen_history',warnings=['缺少字段: '+', '.join(sorted(missing))])
 groups={};invalid={}
 for n,r in enumerate(reader,2):
  if n>5001:return ToolResult(status='partial',tool='screen_history',warnings=['超过5000行，未执行历史分析'])
  project=(r.get('project_id') or '').strip()
  if not project:return ToolResult(status='needs_input',tool='screen_history',warnings=[f'第{n}行缺少项目ID'])
  try:
   amount=Decimal((r.get('amount') or '').strip());winner=(r.get('winner') or '').strip().lower();price_only=(r.get('price_only') or '').strip().lower()
   if not amount.is_finite() or amount<=0 or not math.isfinite(float(amount)) or Decimal(str(float(amount)))!=amount or not (r.get('bidder_id') or '').strip() or not (r.get('currency') or '').strip() or r.get('bid_status') not in ('valid','disqualified','withdrawn') or winner not in ('true','false') or price_only not in ('true','false'):raise ValueError()
   groups.setdefault(project,[]).append((r,amount,n))
  except (ValueError,InvalidOperation):invalid.setdefault(project,[]).append(n)
 releases=[];skipped=[]
 for project,rows in groups.items():
  if project in invalid:skipped.append({'project':project,'reason':'存在不完整或无效的记录','rows':invalid[project]});continue
  currencies={r['currency'].strip() for r,_,_ in rows};winners=[r for r,_,_ in rows if r['winner'].strip().lower()=='true']; price_flags={r['price_only'].strip().lower() for r,_,_ in rows}
  if len(currencies)!=1 or len(winners)!=1 or len(price_flags)!=1 or len(rows)<2 or len({r['bidder_id'].strip() for r,_,_ in rows})!=len(rows):
   skipped.append({'project':project,'reason':'币种、唯一中标人、评标方式或投标数量不满足条件'});continue
  bids=[{'status':r['bid_status'],'tenderers':[{'id':r['bidder_id'].strip()}],'value':{'amount':float(amount),'currency':r['currency'].strip()}} for r,amount,_ in rows]
  release={'ocid':project,'bids':{'details':bids}}
  if price_flags=={'true'}:release['awards']=[{'status':'active','suppliers':[{'id':winners[0]['bidder_id'].strip()}]}]
  else:skipped.append({'project':project,'indicator':'R024','reason':'评标方法不是最低价法'})
  releases.append(release)
 for project,ids in invalid.items():
  if project not in groups:skipped.append({'project':project,'reason':'记录无效','rows':ids})
 if not releases:return ToolResult(status='needs_input',tool='screen_history',material_revision=revision,exclusions=skipped,warnings=['无可计算的历史项目'])
 if not BINARY.is_file():return ToolResult(status='error',tool='screen_history',warnings=['Cardinal 程序不可用'])
 try:
  proc=subprocess.run([str(BINARY),'indicators','--settings',str(SETTINGS),'--map','-'],input=''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in releases),text=True,capture_output=True,timeout=30,check=True)
  output=json.loads(proc.stdout)
 except (subprocess.SubprocessError,OSError,json.JSONDecodeError):return ToolResult(status='error',tool='screen_history',warnings=['Cardinal 执行失败'])
 from backend.tools.history_patterns import analyze
 temporal=analyze(text)
 candidates=[{'project_id':ocid,'indicators':indicators} for ocid,indicators in output.get('OCID',{}).items() if any(k in indicators for k in ('R024','R028'))]
 candidates.extend({'project_id':'history:'+str(i),**p} for i,p in enumerate(temporal['patterns']))
 return ToolResult(status='partial' if skipped else 'ok',tool='screen_history',material_revision=revision,findings_candidates=candidates,metrics={'temporal_review':temporal,'engine':'OCDS Cardinal 0.0.9','indicators':['R024','R028'],'r024_threshold':0.05,'output':output,'input_projects':len(releases)},exclusions=skipped,coverage={'projects':len(groups),'processed':len(releases)},warnings=['R024使用演示阈值0.05；历史线索不能作为串通认定'])
