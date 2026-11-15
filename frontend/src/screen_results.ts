import {readRoute,investigationHash} from './workspace_route';
import {candidateSentence,nextCheck} from './investigation_copy';
import {matchingFinding,inlineReview} from './inline_review';
import {cardSummary} from './screen_card_summary';
import {quoteDiagnostic} from './quote_diagnostic';
import {pager,readable,toolNames} from './display_values';
type Escape=(value:any)=>string;
type Entry={key:string,section:string,title:string,item:any,gi?:number,ci?:number,links?:{gi:number,ci:number}[]};
export class ScreenResults {
 private findings:any[]=[];private agent:any=null;
 setAgent(run:any){this.agent=run}
 setFindings(items:any[]){this.findings=items}
 private result:any=null;private job:any=null;private files:any[]=[];private caseId='';
 private pages:Record<string,number>={};private opened=new Set<string>();private filter='';
 private anchor:{key:string,top:number}|null=null;
 private detailLanding=false;private renderedHash='';private selected='';private snapshot='';private detailActive=false;private listScroll=0;private detailScroll=0;private entries:Entry[]=[];
 constructor(private esc:Escape,private evidence:(id:string)=>void,private annotate:(id:string)=>void,private rerun:()=>void,private after:()=>void,private materials?:(id?:string)=>void,private actions?:{review:(id:string)=>void,history:(id:string)=>void,personnel:(task:any)=>void,personnelManage?:()=>void,archive?:()=>void}){}
 reset(caseId:string){if(this.caseId!==caseId){this.caseId=caseId;this.pages={};this.opened.clear();this.filter='';this.anchor=null;this.selected='';this.snapshot='';this.detailActive=false;this.listScroll=0;this.detailScroll=0}}
 private key(g:any){return [g.tool,(this.result?.results||[]).indexOf(g),g.inputs?.a,g.inputs?.b,g.inputs?.file_id].filter(Boolean).join(':')}
 private page(key:string,total:number,size=10){return this.pages[key]=Math.max(0,Math.min(this.pages[key]||0,Math.ceil(total/size)-1))}
 private sources(ids:string[],key:string,summaries:any[]=[]){
  const p=this.page(key,ids.length),labels=new Map(summaries.map(e=>[e.id,e.label]));
  return ids.length?`<details class="mt-3" data-open-key="${this.esc(key)}" ${this.opened.has(key)?'open':''}><summary>原文来源 · ${ids.length} 处</summary><div class="result-source-list">${ids.slice(p*10,(p+1)*10).map((id,i)=>`<button type="button" class="btn btn-sm btn-outline-primary" data-evidence="${this.esc(id)}">${this.esc(labels.get(id)||'原文来源 '+(p*10+i+1))}</button>`).join('')}</div>${pager(p,ids.length,10,key,this.esc)}</details>`:'';
 }
 private group(g:any,hideFacts=false){
  const key=this.key(g),v=cardSummary(g),c=g.contract,gi=(this.result?.results||[]).indexOf(g);
  const classified=(this.result?.presentation?.candidate_records||this.result?.presentation?.text_records||[]).filter((r:any)=>r.group_index===gi);
  const personnel=(this.result?.presentation?.person_tasks||[]).filter((r:any)=>(g.exclusions||[]).some((x:any)=>x.sources?.includes(r.source_id)));
  if(personnel.length)v.gaps=[];
  if(classified.length&&!v.failed)v.label=classified.some((r:any)=>r.category==='clue')?'待核查线索':classified.some((r:any)=>r.category==='general')?'一般重复内容':classified.some((r:any)=>r.category==='issue')?'发现问题':'已解释或排除';
  const parties=c?.parties?.length?c.parties:(['a','b','file_id'].flatMap(side=>{const f=this.files.find(f=>f.id===g.inputs?.[side]);return f?[{file_name:f.name,bidder:f.bidder_id}]:[]}));
  const e=this.esc,p=this.page(key+':facts',v.facts.length),gp=this.page(key+':gaps',v.gaps.length);
  const comparison=parties.map((p:any,i:number)=>`<div class="comparison-party"><span class="comparison-side">${parties.length===2?'材料'+(i===0?'一':'二'):'核查材料'}</span><div><strong>${e(p.bidder||'主体未确认')}</strong><div class="text-secondary">${e(p.file_name||'材料未确认')}</div></div></div>`).join('');
  const facts=(hideFacts?[]:v.facts).slice(p*10,(p+1)*10).map((f,fi)=>{const item=g.findings_candidates[p*10+fi],r=classified.find((r:any)=>r.candidate_index===p*10+fi),finding=matchingFinding(this.findings,g.tool,item);return `<div class="candidate-record" data-card-fact data-category="${e(r?.category||'clue')}"><strong>${e(f.text)}</strong>${r?`<p class="text-secondary candidate-context">${e(r.reason)}</p>`:''}${f.excerpt?`<p class="candidate-text">「${e(f.excerpt.slice(0,140))}${f.excerpt.length>140?'…':''}」</p>`:''}<div class="result-actions">${f.sources.slice(0,2).map((id,i)=>`<button type="button" class="btn btn-sm btn-link" data-evidence="${e(id)}">${g.tool==='compare_documents'?'查看材料'+(i?'二':'一')+'原文':'查看'+e((item?.subjects||parties.map((p:any)=>p.bidder))[i]||'线索')+'原文'}</button>`).join('')}</div>${inlineReview(finding,e)}</div>`}).join('');
  const gaps=v.gaps.slice(gp*10,(gp+1)*10).map(t=>`<p class="screen-conclusion" data-card-gap>${e(t)}</p>`).join('');
  const controls=v.annotations.map(id=>`<button type="button" class="btn btn-sm btn-outline-primary" data-screen-role="${e(id)}">确认${id===g.inputs?.a?'材料一':id===g.inputs?.b?'材料二':e(this.files.find(f=>f.id===id)?.name||'材料')}报价口径</button>`).join('');
  const qp=this.page(key+':quote',(g.metrics?.items?.length||0)+(g.exclusions?.length||0));
  return `<article class="evidence result-group investigation-record" data-group-key="${e(key)}"><div class="result-group-heading"><strong>${e(g.tool==='compare_documents'?'投标文件文本比对':toolNames[g.tool]||'核查结果')}</strong><span class="badge ${v.failed?'bg-red-lt':v.label==='未发现待核查线索'?'bg-green-lt':'bg-yellow-lt'}">${e(v.label)}</span></div>${comparison?`<div class="comparison-parties">${comparison}</div>`:''}<div class="investigation-record-columns"><div class="investigation-observation">${facts}${!hideFacts&&v.facts.length>10?pager(p,v.facts.length,10,key+':facts',e):''}${gaps}${personnel.map((t:any)=>this.task(t)).join('')}${v.gaps.length>10?pager(gp,v.gaps.length,10,key+':gaps',e):''}${v.limits.map(t=>`<p class="text-secondary" data-card-limit>${e(t)}</p>`).join('')}${!v.facts.length&&!v.gaps.length&&!v.limits.length&&!personnel.length?`<p class="screen-conclusion">${e(v.empty)}</p>`:''}${controls?`<div class="result-actions">${controls}</div>`:''}${v.failed?'<button class="btn btn-sm btn-primary" data-screen-rerun>重新检查</button>':''}</div><aside class="investigation-evidence"><h4>核对依据</h4><p>${e(nextCheck(g))}</p>${Object.keys(v.metrics).length?`<details class="mt-2" data-card-metrics data-open-key="${e(key)}" ${this.opened.has(key)?'open':''}><summary>计算指标</summary>${readable(v.metrics,e,this.files)}</details>`:''}${g.tool==='analyze_quote_pattern'&&(g.metrics?.items?.length||g.exclusions?.length)?`<details class="mt-2" data-open-key="${e(key+':rows')}" ${this.opened.has(key+':rows')?'open':''}><summary>报价明细</summary>${quoteDiagnostic(g,e,qp,key+':quote',true)}</details>`:''}${this.sources(g.evidence_ids||[],key+':sources',g.evidence_summaries)}</aside></div></article>`;
 }
 private task(t:any,hideSummary=false){
  const e=this.esc,files=t.files||[],controls=t.action==='retry'?'<button class="btn btn-sm btn-primary" data-screen-rerun>重新检查</button>':t.source_id?`<button class="btn btn-sm btn-outline-primary" data-person-task="${e(t.id)}">核对${e(t.person?.name||'此人')}的资料</button><button class="btn btn-sm btn-link" data-evidence="${e(t.source_id)}">查看姓名原文</button>`:files.length&&t.action!=='retry'&&t.action!=='personnel'?t.file_ids.map((id:string)=>`<button class="btn btn-sm btn-outline-primary" ${t.action==='annotate'?`data-screen-role="${e(id)}"`:`data-screen-materials data-material-file="${e(id)}"`}>${e(files.find((f:any)=>f.id===id)?.name||'查看材料')}</button>`).join(''):`<button class="btn btn-sm btn-outline-primary" ${t.action==='retry'?'data-screen-rerun':t.action==='personnel'?'data-screen-personnel':'data-screen-materials'}>${t.action==='retry'?'重新检查':t.action==='personnel'?'补充人员资料':'查看材料'}</button>`;
  return `<div class="mb-3" data-task="${e(t.id)}">${hideSummary?'':`<p>${e(t.summary)}</p>`}<div class="result-actions">${controls}</div></div>`;
 }
 private buildEntries(){
  const p=this.result.presentation,groups=this.result.results||[],entries:Entry[]=[],bound=new Set<string>();
  const add=(section:string,item:any,index:number)=>{
   const issue=section==='issues'?this.result.assessment?.issues?.find((i:any)=>i.id===item.id):null;
   const links=(p?.candidate_records||p?.text_records||[])
    .filter((r:any)=>issue?.observation_ids?.includes(r.id))
    .map((r:any)=>({gi:r.group_index,ci:r.candidate_index}));
   const gi=links[0]?.gi??item.group_index,ci=section==='issues'?undefined:item.candidate_index;
   const g=groups[gi],c=g?.findings_candidates?.[ci];
   entries.push({key:section+':'+(item.id??index),section,title:(c?candidateSentence(g,c):'')||item.summary||item.title||'检查记录',item,gi,ci,links});
   // An issue promotes its own observations only; other candidates remain selectable.
   for(const link of links)bound.add(link.gi+':'+link.ci);
   if(gi!=null&&ci!=null)bound.add(gi+':'+ci);
  };
  (p?.issues||this.result.assessment?.issues?.filter((i:any)=>i.investigation_status!=='explained')||[]).forEach((i:any,n:number)=>add('issues',i,n));(p?.clues||[]).forEach((i:any,n:number)=>add('clues',i,n));(p?.tasks||[]).forEach((i:any,n:number)=>add('tasks',i,n));
  const records=p?.candidate_records||p?.text_records||[];
  groups.forEach((g:any,gi:number)=>{(g.findings_candidates||[]).forEach((c:any,ci:number)=>{if(bound.has(gi+':'+ci))return;const r=records.find((r:any)=>r.group_index===gi&&r.candidate_index===ci),section=r?.category==='issue'?'issues':r?.category==='clue'||!r?'clues':'records';entries.push({key:'candidate:'+gi+':'+ci,section,title:candidateSentence(g,c)||r?.summary||cardSummary({...g,findings_candidates:[c]}).facts[0]?.text||'检查记录',item:r||c,gi,ci})});if(!g.findings_candidates?.length)entries.push({key:'group:'+gi,section:'records',title:toolNames[g.tool]||'检查记录',item:{summary:cardSummary(g).label},gi})});return entries;
 }
 private entrySources(ids:string[],key:string,summaries:any[]=[],fold=false){
  const e=this.esc,unique=Array.from(new Set(ids)),p=this.page(key,unique.length);
  const content=unique.length?`<div class="result-source-list">${unique.slice(p*10,(p+1)*10).map((id:string,i:number)=>`<button type="button" class="btn btn-sm btn-outline-primary" data-evidence="${e(id)}">${e(summaries.find((s:any)=>s.id===id)?.label||'查看原文 '+(p*10+i+1))}</button>`).join('')}</div>${unique.length>10?pager(p,unique.length,10,key,e):''}`:'';
  return fold&&unique.length?`<details data-open-key="${e(key+':all')}" ${this.opened.has(key+':all')?'open':''}><summary>全部原文位置 · ${unique.length} 处</summary>${content}</details>`:content;
 }
 private evidenceDetail(g:any,c:any,key:string){
  const e=this.esc;
  if(g.tool!=='analyze_quote_pattern')return '';
  // Candidate rows carry their own alignment and source bindings. Group metrics
  // can contain other candidates and must not supply a selected entry's evidence.
  const rows=c.items||[],p=this.page(key+':amounts',rows.length),parties=g.contract?.parties||[];
  const name=(side:string)=>parties.find((party:any)=>party.side===side)?.bidder||(side==='a'?'材料一':'材料二');
  const basis=rows.length&&rows.every((row:any)=>row.price_basis==='unit_price')?'单价':rows.length&&rows.every((row:any)=>row.price_basis==='line_total')?'合价':'金额';
  const amount=(row:any,side:string)=>row[side+'_rows']?.[0]?.amount??row[side+'_amount']??'未保存';
  const source=(row:any,side:string)=>{
   const original=row[side+'_rows']||[],ids=Array.from(new Set<string>([row[side+'_source'],...original.map((r:any)=>r.source)].filter(Boolean))),value=amount(row,side);
   if(!ids.length)return e(value);
   const button=(id:string,text:any)=>{const saved=original.find((r:any)=>r.source===id),label=g.evidence_summaries?.find((s:any)=>s.id===id)?.label,loc=saved?.location;
    const location=label||[name(side),saved?.file?.file_name,loc?.sheet,loc?.row?'第'+loc.row+'行':'原文'].filter(Boolean).join(' · '),description=location+' · '+basis+' '+value+' · 查看原文';
    return `<button type="button" class="btn btn-sm btn-link quote-amount-source" data-evidence="${e(id)}" aria-label="${e(description)}" title="${e(description)}">${e(text)}</button>`;
   };
   return ids.length===1?button(ids[0],value):`${e(value)}<div>${ids.map((id,i)=>button(id,'原文 '+(i+1))).join('')}</div>`;
  };
  return `<section class="investigation-detail-sources" data-entry-quotes><h4>逐项报价依据</h4>${rows.length?`<p class="text-secondary">点击${basis}可查看原文。</p><div class="table-responsive"><table class="table table-sm result-table"><thead><tr><th>清单项目</th><th>${e(name('a'))}${basis}</th><th>${e(name('b'))}${basis}</th><th>差额（${e(name('b'))}减${e(name('a'))}）</th></tr></thead><tbody>${rows.slice(p*10,(p+1)*10).map((row:any)=>`<tr data-quote-evidence-row><td data-label="清单项目"><strong>${e(row.code||row.key?.[0]||'项目编码未保存')}</strong>${row.a_name||row.b_name?`<span> · ${e(row.a_name||row.b_name)}</span>`:''}<small>${e([row.spec||row.key?.[1],row.unit||row.key?.[2],row.currency,row.tax_basis,row.price_basis==='unit_price'?'单价':row.price_basis==='line_total'?'合价':''].filter(Boolean).join(' · '))}</small></td><td data-label="${e(name('a'))}${basis}">${source(row,'a')}</td><td data-label="${e(name('b'))}${basis}">${source(row,'b')}</td><td data-label="差额（${e(name('b'))}减${e(name('a'))}）">${e(row.difference??'未保存')}</td></tr>`).join('')}</tbody></table></div>${rows.length>10?pager(p,rows.length,10,key+':amounts',e):''}`:'<p class="text-secondary">此条历史线索未保存逐项金额，请查看对应原文。</p>'}</section>`;
 }
 private detail(entry:Entry){
  const e=this.esc,g=entry.gi!=null?this.result.results[entry.gi]:null,item=entry.item,c=entry.ci!=null?g?.findings_candidates?.[entry.ci]:null;
  if(entry.section==='tasks')return `<div data-actionable-tasks>${this.task(item,true)}${item.field_sources?`<section class="investigation-detail-sources"><h4>已关联的原文</h4>${this.entrySources(Object.values(item.field_sources).filter(Boolean) as string[],entry.key+':fields')}</section>`:''}</div>`;
  const fact=c?cardSummary({...g,findings_candidates:[c]}).facts[0]:null;
  const ids=Array.from(new Set<string>(c?[...(fact?.sources||[]),...(c.evidence_ids||[]),...(c.sources||[]),...['left','right','source'].map(k=>c[k]).filter(Boolean),...(c.items||[]).flatMap((r:any)=>[r.a_source,r.b_source,...Object.values(r.a_field_sources||{}),...Object.values(r.b_field_sources||{})].filter(Boolean))]:[...(item.evidence_ids||[]),...(item.sources||[])]));
  const finding=c?matchingFinding(this.findings,g.tool,c):matchingFinding(this.findings,item.rule_id?'business:'+item.rule_id:'',item);
  const linkedRecords=(entry.links||[]).map(link=>{
   const group=this.result.results[link.gi],candidate=group.findings_candidates[link.ci];
   const summary=cardSummary({...group,findings_candidates:[candidate]}).facts[0],key=entry.key+':linked:'+link.gi+':'+link.ci;
   return `<div class="candidate-record"><strong>${e(summary?.text||candidateSentence(group,candidate))}</strong>${summary?.excerpt?`<p class="candidate-text">「${e(summary.excerpt)}」</p>`:''}${this.evidenceDetail(group,candidate,key)}${this.entrySources(Array.from(new Set<string>([...(summary?.sources||[]),...(candidate.evidence_ids||[]),...(candidate.sources||[])])),key,group.evidence_summaries,group.tool==='analyze_quote_pattern'&&candidate.items?.length)}${inlineReview(matchingFinding(this.findings,group.tool,candidate),e)}</div>`;
  }).join('');
  const context=`${fact?.text&&fact.text!==entry.title?`<strong>${e(fact.text)}</strong>`:''}${item.reason?`<p class="candidate-context">${e(item.reason)}</p>`:''}${fact?.excerpt||item.excerpt?`<p class="candidate-text">「${e(fact?.excerpt||item.excerpt)}」</p>`:''}`;
  return `<article class="investigation-summary" data-business-assessment>${context?`<div class="candidate-record" data-card-fact>${context}</div>`:''}${item.lot_id&&item.lot_id!=='__whole_project__'?`<p>标段 ${e(item.lot_id)}</p>`:''}${c?this.evidenceDetail(g,c,entry.key):''}${linkedRecords?`<section class="investigation-detail-sources" data-linked-evidence><h4>关联的核查依据</h4>${linkedRecords}</section>`:''}<section class="investigation-detail-sources"><h4>对应来源</h4>${ids.length?c&&g.tool==='analyze_quote_pattern'&&c.items?.length?`<details data-open-key="${e(entry.key+':all-sources')}" ${this.opened.has(entry.key+':all-sources')?'open':''}><summary>全部原文位置 · ${ids.length} 处</summary>${this.entrySources(ids,'entry:'+entry.key+':sources',g.evidence_summaries)}</details>`:this.entrySources(ids,'entry:'+entry.key+':sources',g?.evidence_summaries):'<p class="text-secondary">此项未保存原文位置。</p>'}</section>
   <section class="investigation-next-check"><h4>检查与下一步</h4><p>${e(c&&(c.kind==='phone'||c.field==='phone'||c.kind==='联系电话'||c.field==='联系电话')?'对照两份材料，核对这个号码分别登记给谁。':g?nextCheck(g):'对照对应来源核实该项问题。')}</p>${inlineReview(finding,e)}</section>
   ${g?`<details class="investigation-audit" data-check-records data-open-key="${e('record:'+entry.key)}" ${this.opened.has('record:'+entry.key)?'open':''}><summary>所属材料组的检查记录 · ${e(toolNames[g.tool]||g.tool)}</summary>${this.group(g,true)}</details>`:''}</article>`;
 }
 private entryFinding(entry:Entry){const g=entry.gi!=null?this.result.results[entry.gi]:null,c=entry.ci!=null?g?.findings_candidates?.[entry.ci]:null;return c?matchingFinding(this.findings,g.tool,c):matchingFinding(this.findings,entry.item.rule_id?'business:'+entry.item.rule_id:'',entry.item)}
 private reviewStatus(entry:Entry){const finding=this.entryFinding(entry),review=finding?.reviews?.at(-1);if(!finding)return entry.section==='tasks'?'待处理':entry.section==='records'?'检查记录':'自动检查线索';return review?`${finding.stale?'旧版本复核：':'人工复核：'}${({confirmed:'确认线索',excluded:'排除线索',needs_more:'需补充'} as Record<string,string>)[review.decision]||review.decision}`:'待人工复核'}
 private link(entry?:Entry){const pages={...this.pages},target=entry||(this.detailActive?this.entries.find(item=>item.key===this.selected):undefined);if(target){const section=this.entries.filter(item=>item.section===target.section&&(!this.filter||(item.gi!=null&&this.result.results[item.gi]?.tool===this.filter)));pages['list-page:'+target.section]=Math.floor(section.indexOf(target)/10)}return investigationHash(this.caseId,entry?this.snapshot:undefined,entry?.key,this.filter,pages)}
 private saveState(){if(this.renderedHash!==location.hash)return;history.replaceState({...history.state,investigation:{caseId:this.caseId,snapshot:this.snapshot,selected:this.selected,filter:this.filter,listScroll:this.listScroll,detailScroll:this.detailScroll,opened:[...this.opened],pages:this.pages}},'')}
 html(result:any,files:any[],job?:any){
  this.result=result;this.files=files;this.job=job;
  let snapshot=result?.snapshot_key||'';if(result&&!snapshot){const encoded=JSON.stringify({...result,stale:undefined});let fingerprint=2166136261;for(let i=0;i<encoded.length;i++)fingerprint=Math.imul(fingerprint^encoded.charCodeAt(i),16777619);snapshot='legacy:'+result.material_revision+':'+(fingerprint>>>0).toString(16)}
  const changed=snapshot!==this.snapshot,routeChanged=this.renderedHash!==location.hash;
  if(changed||routeChanged){this.snapshot=snapshot;const saved=history.state?.investigation;
   if(changed){this.selected='';this.pages={};this.opened.clear();this.filter='';this.listScroll=0;this.detailScroll=0}
   if(saved?.caseId===this.caseId&&saved?.snapshot===snapshot){this.selected=saved.selected;this.filter=saved.filter;this.listScroll=saved.listScroll;this.detailScroll=saved.detailScroll;this.opened=new Set(saved.opened);this.pages={...saved.pages}}
   const route=readRoute(location.hash);if(route.caseId===this.caseId&&route.page==='investigation'){this.filter=route.filter||'';this.pages={...this.pages,...route.listPages};this.detailActive=!!route.entryKey;this.detailLanding=this.detailActive;if(route.entryKey)this.selected=route.entryKey;else this.detailScroll=0}
   this.renderedHash=location.hash;
  }
  if(!result)return `<section class="card screen-workbench" data-screen-root><div class="card-body"><h3>${this.esc(job?.contract?.label||'尚未执行检查')}</h3><p>${job?'检查尚未完成，请查看进度。':'确认材料的用途和投标人后，即可开始检查。'}</p></div></section>`;
  const groups=result.results||[];this.entries=this.buildEntries();const filtered=this.entries.filter(entry=>!this.filter||(entry.gi!=null&&groups[entry.gi]?.tool===this.filter));
  const route=readRoute(location.hash),detailRoute=route.caseId===this.caseId&&route.page==='investigation'&&!!route.entryKey;
  const selected=detailRoute&&route.snapshotKey===this.snapshot?filtered.find(entry=>entry.key===route.entryKey):undefined,labels:Record<string,string>={issues:'自动检查提示',clues:'待核查线索',tasks:'待处理事项',records:'其他检查记录'},e=this.esc;this.saveState();
  if(detailRoute){const index=selected?filtered.indexOf(selected):-1;return `<section class="card screen-workbench" data-screen-root><div class="investigation-workbench" data-investigation-view="detail"><section class="investigation-detail" id="investigation-detail"><nav class="investigation-detail-toolbar" aria-label="线索导航"><a class="btn btn-sm btn-link" href="${e(this.link())}" data-investigation-back>返回清单</a>${index>0?`<a class="btn btn-sm btn-link" href="${e(this.link(filtered[index-1]))}" data-investigation-prev>上一条</a>`:''}${index>=0&&index<filtered.length-1?`<a class="btn btn-sm btn-link" href="${e(this.link(filtered[index+1]))}" data-investigation-next>下一条</a>`:''}</nav>${selected?`<header class="investigation-entry-header"><h1 data-investigation-heading tabindex="-1">${e(selected.title)}</h1><p>${e(this.reviewStatus(selected))}</p></header>${result.stale?'<p class="alert alert-warning">材料或规则已变化，此项为上次检查记录。</p>':''}${this.detail(selected)}`:'<div class="investigation-empty" role="alert"><h1 data-investigation-heading tabindex="-1">无法打开这条记录</h1><p>记录不存在或检查结果已更新，请返回清单查看当前结果。</p></div>'}</section></div></section>`}
  return `<section class="card screen-workbench" data-screen-root>${result.stale?'<div class="alert alert-warning" data-rerun-notice>以下为上次结果，材料或规则已变化。请重新检查。<button type="button" class="btn btn-sm btn-primary ms-2" data-screen-rerun>重新检查</button></div>':''}
   <div class="investigation-workbench " data-investigation-view="list"><aside class="investigation-master" data-investigation-list><div class="investigation-list-toolbar"><h3>调查清单</h3>${this.findings.some(f=>f.stale||f.reviews?.length)?'<button class="btn btn-sm btn-link" data-review-archive>历史复核记录</button>':''}</div>
   <p data-result-counts>自动检查提示 ${this.entries.filter(x=>x.section==='issues').length} 项 · 待核查线索 ${this.entries.filter(x=>x.section==='clues').length} 项 · 待处理 ${this.entries.filter(x=>x.section==='tasks').length} 项</p>
   <label class="result-toolbar">检查项目<select class="form-select" data-group-filter><option value="">全部检查</option>${Array.from(new Set<string>(groups.map((g:any)=>g.tool))).map(t=>`<option value="${e(t)}" ${this.filter===t?'selected':''}>${e(toolNames[t]||t)}</option>`).join('')}</select></label>${this.filter?'<button type="button" class="btn btn-sm btn-link" data-investigation-clear-filter>清除筛选</button>':''}${Object.entries(labels).map(([section,label])=>{const entries=filtered.filter(entry=>entry.section===section),listKey='list-page:'+section,listPage=this.page(listKey,entries.length);return entries.length?`<details class="investigation-list-group" data-open-key="list:${section}" ${this.opened.has('closed-list:'+section)?'':'open'}><summary>${label}<span>${entries.length}</span></summary>${entries.slice(listPage*10,(listPage+1)*10).map(entry=>`<a class="investigation-list-item" href="${e(this.link(entry))}" data-investigation-select="${e(entry.key)}" ${entry.key===this.selected?'aria-current="true"':''}><strong>${e(entry.title)}</strong>${entry.gi!=null&&entry.title!==(toolNames[groups[entry.gi].tool]||groups[entry.gi].tool)?`<span>${e(toolNames[groups[entry.gi].tool]||groups[entry.gi].tool)}</span>`:''}<span class="investigation-review-state">${e(this.reviewStatus(entry))}</span></a>`).join('')}${pager(listPage,entries.length,10,listKey,e)}</details>`:''}).join('')}${!filtered.length?'<p class="investigation-empty">当前筛选没有调查记录。</p>':''}<details class="investigation-audit investigation-list-tools" data-open-key="list-tools" ${this.opened.has('list-tools')?'open':''}><summary>检查工具</summary>${result.notice||result.warnings?.length?`<details class="investigation-audit" data-open-key="scope" ${this.opened.has('scope')?'open':''}><summary>检查范围与执行说明</summary>${result.notice?`<p>${e(result.notice)}</p>`:''}${(result.warnings||[]).map((w:string)=>`<p>${e(w)}</p>`).join('')}</details>`:''}${result.snapshot_key?`<button type="button" class="btn btn-sm btn-outline-primary" data-content-snapshot="${e(result.snapshot_key)}">浏览重复内容与全部位置</button>`:''}</details></aside>
   </div></section>`;
 }

 capture(element?:Element|null){const list=document.querySelector<HTMLElement>('[data-investigation-list]'),detail=document.querySelector<HTMLElement>('.investigation-detail');if(list?.getClientRects().length)this.listScroll=window.scrollY;if(detail?.getClientRects().length)this.detailScroll=window.scrollY;this.saveState();const group=element?.closest<HTMLElement>('[data-group-key]')||Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).sort((a,b)=>Math.abs(a.getBoundingClientRect().top)-Math.abs(b.getBoundingClientRect().top))[0];if(group)this.anchor={key:group.dataset.groupKey!,top:group.getBoundingClientRect().top}}
 restore(){const list=document.querySelector<HTMLElement>('[data-investigation-list]'),detail=document.querySelector<HTMLElement>('.investigation-detail');if(list||detail){const top=this.detailActive?this.detailScroll:this.listScroll;if(this.detailLanding&&detail){detail.scrollIntoView({block:'start',behavior:'instant'});detail.querySelector<HTMLElement>('[data-investigation-heading]')?.focus({preventScroll:true});this.detailLanding=false}else window.scrollTo({top,behavior:'instant'});if(!this.detailActive&&this.selected)Array.from(document.querySelectorAll<HTMLElement>('[data-investigation-select]')).find(el=>el.dataset.investigationSelect===this.selected)?.focus({preventScroll:true})}if(!this.anchor)return;const a=this.anchor;requestAnimationFrame(()=>{const group=Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).find(g=>g.dataset.groupKey===a.key);if(group)window.scrollBy(0,group.getBoundingClientRect().top-a.top)})}
 private redraw(){const root=document.querySelector('[data-screen-root]');if(root){root.outerHTML=this.html(this.result,this.files,this.job);this.bind();this.after();this.restore()}}
 bind(){
  const root=document.querySelector<HTMLElement>('[data-screen-root]');if(!root)return;
  window.onpagehide=()=>this.capture();
  root.querySelectorAll<HTMLDetailsElement>('[data-open-key]').forEach(el=>el.ontoggle=()=>{const key=el.dataset.openKey!;if(key.startsWith('list:')){if(el.open)this.opened.delete('closed-'+key);else this.opened.add('closed-'+key)}else if(el.open)this.opened.add(key);else this.opened.delete(key);this.saveState()});
  root.querySelector<HTMLSelectElement>('[data-group-filter]')?.addEventListener('change',e=>{this.capture();this.filter=(e.target as HTMLSelectElement).value;history.replaceState(history.state,'',this.link());this.renderedHash=location.hash;this.detailActive=false;this.detailScroll=0;this.redraw();document.querySelector<HTMLSelectElement>('[data-group-filter]')?.focus({preventScroll:true})});
  root.addEventListener('click',event=>{const link=(event.target as Element).closest<HTMLAnchorElement>('a[data-investigation-select],a[data-investigation-back],a[data-investigation-prev],a[data-investigation-next]');if(!link||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;this.capture();if(link.dataset.investigationSelect)this.selected=link.dataset.investigationSelect;this.detailScroll=0;this.anchor=null;this.saveState()});
  root.onclick=e=>{
   const button=(e.target as Element).closest<HTMLElement>('button');if(!button)return;
   if(button.hasAttribute('data-investigation-clear-filter')){this.capture();this.filter='';history.replaceState(history.state,'',this.link());this.renderedHash=location.hash;this.redraw();document.querySelector<HTMLSelectElement>('[data-group-filter]')?.focus({preventScroll:true});return}
   if(button.hasAttribute('data-review-archive'))this.actions?.archive?.();
   if(button.dataset.versionReview&&!button.onclick)this.actions?.review(button.dataset.versionReview);
   if(button.dataset.versionHistory&&!button.onclick)this.actions?.history(button.dataset.versionHistory);
   if(button.dataset.personTask){const t=this.result?.presentation?.person_tasks?.find((t:any)=>t.id===button.dataset.personTask);if(t)this.actions?.personnel(t)}
   if(button.dataset.page){const key=button.dataset.page;this.capture(button);this.pages[key]=Number(button.dataset.to);if(key.startsWith('list-page:')){history.replaceState(history.state,'',this.link());this.renderedHash=location.hash}this.redraw();if(key.startsWith('list-page:'))document.querySelector<HTMLElement>('[data-open-key="list:'+key.slice(10)+'"]')?.scrollIntoView({block:'start',behavior:'instant'});else this.restore()}
   if(button.dataset.evidence&&!button.onclick)this.evidence(button.dataset.evidence);
   if(button.dataset.screenRole){this.capture(button);this.annotate(button.dataset.screenRole)}
   if(button.hasAttribute('data-screen-materials'))this.materials?.(button.dataset.materialFile);
   if(button.hasAttribute('data-screen-personnel'))this.actions?.personnelManage?.()
   if(button.hasAttribute('data-screen-rerun')){this.capture(button);this.rerun()}
  };
 }
}
