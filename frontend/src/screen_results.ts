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
 private pages:Record<string,number>={};private opened=new Set<string>();private filter='';private groupPage=0;
 private anchor:{key:string,top:number}|null=null;
 private selected='';private snapshot='';private legacyResult:any=null;private legacyVersion=0;private mobileDetail=false;private collapsed=false;private listScroll=0;private detailScroll=0;private entries:Entry[]=[];
 constructor(private esc:Escape,private evidence:(id:string)=>void,private annotate:(id:string)=>void,private rerun:()=>void,private after:()=>void,private materials?:(id?:string)=>void,private actions?:{review:(id:string)=>void,history:(id:string)=>void,personnel:(task:any)=>void,archive?:()=>void}){}
 reset(caseId:string){if(this.caseId!==caseId){this.caseId=caseId;this.pages={};this.opened.clear();this.filter='';this.groupPage=0;this.anchor=null;this.selected='';this.snapshot='';this.mobileDetail=false;this.collapsed=false;this.listScroll=0;this.detailScroll=0}}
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
 private task(t:any){
  const e=this.esc,files=t.files||[],controls=t.action==='retry'?'<button class="btn btn-sm btn-primary" data-screen-rerun>重新检查</button>':t.source_id?`<button class="btn btn-sm btn-outline-primary" data-person-task="${e(t.id)}">核对${e(t.person?.name||'此人')}的资料</button><button class="btn btn-sm btn-link" data-evidence="${e(t.source_id)}">查看姓名原文</button>`:files.length&&t.action!=='retry'&&t.action!=='personnel'?t.file_ids.map((id:string)=>`<button class="btn btn-sm btn-outline-primary" ${t.action==='annotate'?`data-screen-role="${e(id)}"`:`data-screen-materials data-material-file="${e(id)}"`}>${e(files.find((f:any)=>f.id===id)?.name||'查看材料')}</button>`).join(''):`<button class="btn btn-sm btn-outline-primary" ${t.action==='retry'?'data-screen-rerun':t.action==='personnel'?'data-screen-personnel':'data-screen-materials'}>${t.action==='retry'?'重新检查':t.action==='personnel'?'补充人员资料':'查看材料'}</button>`;
  return `<div class="mb-3" data-task="${e(t.id)}"><p>${e(t.summary)}</p><div class="result-actions">${controls}</div></div>`;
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
 private detail(entry:Entry){
  const e=this.esc,g=entry.gi!=null?this.result.results[entry.gi]:null,item=entry.item,c=entry.ci!=null?g?.findings_candidates?.[entry.ci]:null;
  if(entry.section==='tasks')return `<div data-actionable-tasks>${this.task(item)}</div>`;
  const fact=c?cardSummary({...g,findings_candidates:[c]}).facts[0]:null;
  const ids=Array.from(new Set<string>(c?[...(fact?.sources||[]),...(c.evidence_ids||[]),...(c.sources||[]),...['left','right','source'].map(k=>c[k]).filter(Boolean),...(c.items||[]).flatMap((r:any)=>[r.a_source,r.b_source,...Object.values(r.a_field_sources||{}),...Object.values(r.b_field_sources||{})].filter(Boolean))]:[...(item.evidence_ids||[]),...(item.sources||[])]));
  const finding=c?matchingFinding(this.findings,g.tool,c):matchingFinding(this.findings,item.rule_id?'business:'+item.rule_id:'',item);
  const linkedRecords=(entry.links||[]).map(link=>{
   const group=this.result.results[link.gi],candidate=group.findings_candidates[link.ci];
   const summary=cardSummary({...group,findings_candidates:[candidate]}).facts[0];
   return `<div class="candidate-record"><strong>${e(summary?.text||candidateSentence(group,candidate))}</strong>${this.sources(summary?.sources||[],entry.key+':linked:'+link.gi+':'+link.ci,group.evidence_summaries)}${inlineReview(matchingFinding(this.findings,group.tool,candidate),e)}</div>`;
  }).join('');
  return `<article class="investigation-summary" data-business-assessment><div class="candidate-record" data-card-fact><strong>${e(fact?.text||entry.title)}</strong>${item.reason?`<p class="candidate-context">${e(item.reason)}</p>`:''}${fact?.excerpt?`<p class="candidate-text">「${e(fact.excerpt)}」</p>`:''}</div>${item.lot_id&&item.lot_id!=='__whole_project__'?`<p>标段 ${e(item.lot_id)}</p>`:''}<section class="investigation-detail-sources"><h4>对应来源</h4>${ids.length?`<div class="result-source-list">${ids.slice(0,2).map((id:string,i:number)=>`<button type="button" class="btn btn-sm btn-outline-primary" data-evidence="${e(id)}">${e(g?.evidence_summaries?.find((s:any)=>s.id===id)?.label||g?.contract?.parties?.[i]?.file_name||'查看原文 '+(i+1))}</button>`).join('')}</div>${ids.length>2?this.sources(ids,'entry:'+entry.key+':sources',g?.evidence_summaries):''}`:'<p class="text-secondary">此项未保存原文位置。</p>'}</section>
   <section class="investigation-next-check"><h4>检查与下一步</h4><p>${e(c&&(c.kind==='phone'||c.field==='phone'||c.kind==='联系电话'||c.field==='联系电话')?'对照两份材料，核对这个号码分别登记给谁。':g?nextCheck(g):'对照对应来源核实该项问题。')}</p>${inlineReview(finding,e)}</section>
   ${linkedRecords?`<details class="investigation-audit" data-open-key="${e(entry.key+':linked')}" ${this.opened.has(entry.key+':linked')?'open':''}><summary>关联的核查记录</summary>${linkedRecords}</details>`:''}${g?`<details class="investigation-audit" data-check-records data-open-key="${e('record:'+entry.key)}" ${this.opened.has('record:'+entry.key)?'open':''}><summary>本项检查记录 · ${e(toolNames[g.tool]||g.tool)}</summary>${this.group(g,true)}</details>`:''}</article>`;
 }
 private saveState(){if(!this.result?.snapshot_key)return;history.replaceState({...history.state,investigation:{caseId:this.caseId,snapshot:this.snapshot,selected:this.selected,filter:this.filter,mobileDetail:this.mobileDetail,collapsed:this.collapsed,listScroll:this.listScroll,detailScroll:this.detailScroll,opened:[...this.opened],pages:this.pages}},'')}
 html(result:any,files:any[],job?:any){
  this.result=result;this.files=files;this.job=job;
  if(result&&!result.snapshot_key&&result!==this.legacyResult){this.legacyResult=result;this.legacyVersion++}const snapshot=result?(result.snapshot_key||'legacy:'+this.legacyVersion):'';
  if(snapshot!==this.snapshot){this.snapshot=snapshot;this.selected='';this.pages={};this.opened.clear();this.filter='';this.listScroll=0;this.detailScroll=0;this.mobileDetail=false;this.collapsed=false;const saved=history.state?.investigation;if(result?.snapshot_key&&saved?.caseId===this.caseId&&saved?.snapshot===snapshot){this.selected=saved.selected;this.filter=saved.filter;this.mobileDetail=saved.mobileDetail;this.collapsed=saved.collapsed;this.listScroll=saved.listScroll;this.detailScroll=saved.detailScroll;this.opened=new Set(saved.opened);this.pages=saved.pages||{}}}
  if(!result)return `<section class="card screen-workbench" data-screen-root><div class="card-body"><h3>${this.esc(job?.contract?.label||'尚未执行检查')}</h3><p>${job?'检查尚未完成，请查看进度。':'确认材料的用途和投标人后，即可开始检查。'}</p></div></section>`;
  const groups=result.results||[];this.entries=this.buildEntries();const filtered=this.entries.filter(entry=>!this.filter||(entry.gi!=null&&groups[entry.gi]?.tool===this.filter));
  if(!filtered.some(entry=>entry.key===this.selected)){this.selected=filtered[0]?.key||'';this.mobileDetail=false}
  const selected=filtered.find(entry=>entry.key===this.selected),labels:Record<string,string>={issues:'发现问题',clues:'待核查线索',tasks:'待处理事项',records:'其他检查记录'},e=this.esc;this.saveState();
  return `<section class="card screen-workbench" data-screen-root>${result.stale?'<div class="alert alert-warning" data-rerun-notice>以下为上次结果，材料或规则已变化。请重新检查。<button type="button" class="btn btn-sm btn-primary ms-2" data-screen-rerun>重新检查</button></div>':''}
   <div class="investigation-workbench ${this.collapsed?'is-list-collapsed':''}" data-investigation-view="${this.mobileDetail?'detail':'list'}"><aside class="investigation-master" data-investigation-list><div class="investigation-list-toolbar"><h3>调查清单</h3>${this.findings.some(f=>f.stale||f.reviews?.length)?'<button class="btn btn-sm btn-link" data-review-archive>历史复核记录</button>':''}<button type="button" class="btn btn-sm btn-link" data-investigation-collapse aria-label="${this.collapsed?'展开':'收起'}调查清单" aria-expanded="${!this.collapsed}">${this.collapsed?'展开':'收起'}</button></div>
   <p data-result-counts>发现问题 ${this.entries.filter(x=>x.section==='issues').length} 项 · 待核查线索 ${this.entries.filter(x=>x.section==='clues').length} 项 · 待处理 ${this.entries.filter(x=>x.section==='tasks').length} 项</p>
   <label class="result-toolbar">检查项目<select class="form-select" data-group-filter><option value="">全部检查</option>${Array.from(new Set<string>(groups.map((g:any)=>g.tool))).map(t=>`<option value="${e(t)}" ${this.filter===t?'selected':''}>${e(toolNames[t]||t)}</option>`).join('')}</select></label>${this.filter?'<button type="button" class="btn btn-sm btn-link" data-investigation-clear-filter>清除筛选</button>':''}${Object.entries(labels).map(([section,label])=>{const entries=filtered.filter(entry=>entry.section===section),listKey='list-page:'+section,listPage=this.page(listKey,entries.length);return entries.length?`<details class="investigation-list-group" data-open-key="list:${section}" ${this.opened.has('closed-list:'+section)?'':'open'}><summary>${label}<span>${entries.length}</span></summary>${entries.slice(listPage*10,(listPage+1)*10).map(entry=>`<button type="button" class="investigation-list-item" data-investigation-select="${e(entry.key)}" aria-controls="investigation-detail" aria-current="${entry.key===this.selected?'true':'false'}"><strong>${e(entry.title)}</strong>${entry.gi!=null&&entry.title!==(toolNames[groups[entry.gi].tool]||groups[entry.gi].tool)?`<span>${e(toolNames[groups[entry.gi].tool]||groups[entry.gi].tool)}</span>`:''}</button>`).join('')}${pager(listPage,entries.length,10,listKey,e)}</details>`:''}).join('')}${!filtered.length?'<p class="investigation-empty">当前筛选没有调查记录。</p>':''}<details class="investigation-audit investigation-list-tools" data-open-key="list-tools" ${this.opened.has('list-tools')?'open':''}><summary>检查工具</summary>${result.notice||result.warnings?.length?`<details class="investigation-audit" data-open-key="scope" ${this.opened.has('scope')?'open':''}><summary>检查范围与执行说明</summary>${result.notice?`<p>${e(result.notice)}</p>`:''}${(result.warnings||[]).map((w:string)=>`<p>${e(w)}</p>`).join('')}</details>`:''}${result.snapshot_key?`<button type="button" class="btn btn-sm btn-outline-primary" data-content-snapshot="${e(result.snapshot_key)}">浏览重复内容与全部位置</button>`:''}</details></aside>
   <section class="investigation-detail" id="investigation-detail" aria-label="当前调查详情"><div class="investigation-detail-toolbar"><button type="button" class="btn btn-sm btn-link" data-investigation-back>返回清单</button><h3 data-investigation-heading tabindex="-1">${e(selected?labels[selected.section]:'调查详情')}</h3></div>${selected?this.detail(selected):'<p class="investigation-empty">本次结果未列出待处理线索或检查记录。</p>'}</section></div></section>`;
 }

 capture(element?:Element|null){const list=document.querySelector<HTMLElement>('[data-investigation-list]'),detail=document.querySelector<HTMLElement>('.investigation-detail');if(list?.getClientRects().length)this.listScroll=window.scrollY;if(detail?.getClientRects().length)this.detailScroll=window.scrollY;this.saveState();const group=element?.closest<HTMLElement>('[data-group-key]')||Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).sort((a,b)=>Math.abs(a.getBoundingClientRect().top)-Math.abs(b.getBoundingClientRect().top))[0];if(group)this.anchor={key:group.dataset.groupKey!,top:group.getBoundingClientRect().top}}
 restore(){const list=document.querySelector<HTMLElement>('[data-investigation-list]'),detail=document.querySelector<HTMLElement>('.investigation-detail');if(list||detail){const top=matchMedia('(max-width:599px)').matches&&this.mobileDetail?this.detailScroll:this.listScroll;window.scrollTo({top,behavior:'instant'})}if(!this.anchor)return;const a=this.anchor;requestAnimationFrame(()=>{const group=Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).find(g=>g.dataset.groupKey===a.key);if(group)window.scrollBy(0,group.getBoundingClientRect().top-a.top)})}
 private redraw(){const root=document.querySelector('[data-screen-root]');if(root){root.outerHTML=this.html(this.result,this.files,this.job);this.bind();this.after();this.restore()}}
 bind(){
  const root=document.querySelector<HTMLElement>('[data-screen-root]');if(!root)return;
  window.onpagehide=()=>this.capture();
  root.querySelectorAll<HTMLDetailsElement>('[data-open-key]').forEach(el=>el.ontoggle=()=>{const key=el.dataset.openKey!;if(key.startsWith('list:')){if(el.open)this.opened.delete('closed-'+key);else this.opened.add('closed-'+key)}else if(el.open)this.opened.add(key);else this.opened.delete(key);this.saveState()});
  root.querySelector<HTMLSelectElement>('[data-group-filter]')?.addEventListener('change',e=>{this.capture();this.filter=(e.target as HTMLSelectElement).value;this.mobileDetail=false;this.collapsed=false;this.detailScroll=0;this.redraw();document.querySelector<HTMLSelectElement>('[data-group-filter]')?.focus({preventScroll:true})});
  root.onclick=e=>{
   const button=(e.target as Element).closest<HTMLElement>('button');if(!button)return;
   if(button.dataset.investigationSelect){this.capture();this.selected=button.dataset.investigationSelect;this.mobileDetail=true;this.detailScroll=0;this.anchor=null;this.redraw();const heading=document.querySelector<HTMLElement>('[data-investigation-heading]');heading?.focus({preventScroll:true});if(heading){const box=heading.getBoundingClientRect();if(box.top<0||box.bottom>innerHeight)document.querySelector<HTMLElement>('.investigation-detail')?.scrollIntoView({block:'start',behavior:'instant'})}return}
   if(button.hasAttribute('data-investigation-back')){this.capture();this.mobileDetail=false;this.anchor=null;this.redraw();Array.from(document.querySelectorAll<HTMLElement>('[data-investigation-select]')).find(el=>el.dataset.investigationSelect===this.selected)?.focus({preventScroll:true});return}
   if(button.hasAttribute('data-investigation-collapse')||button.hasAttribute('data-investigation-expand')){this.capture();this.collapsed=!this.collapsed;this.redraw();document.querySelector<HTMLElement>('[data-investigation-collapse]')?.focus({preventScroll:true});return}
   if(button.hasAttribute('data-investigation-clear-filter')){this.capture();this.filter='';this.redraw();document.querySelector<HTMLSelectElement>('[data-group-filter]')?.focus({preventScroll:true});return}
   if(button.hasAttribute('data-review-archive'))this.actions?.archive?.();
   if(button.dataset.versionReview&&!button.onclick)this.actions?.review(button.dataset.versionReview);
   if(button.dataset.versionHistory&&!button.onclick)this.actions?.history(button.dataset.versionHistory);
   if(button.dataset.personTask){const t=this.result?.presentation?.person_tasks?.find((t:any)=>t.id===button.dataset.personTask);if(t)this.actions?.personnel(t)}
   if(button.dataset.page){const key=button.dataset.page;this.capture(button);if(key==='groups')this.groupPage=Number(button.dataset.to);else this.pages[key]=Number(button.dataset.to);this.redraw();if(key==='groups')document.querySelector('[data-group-filter]')?.scrollIntoView({block:'start',behavior:'instant'});else if(key.startsWith('list-page:'))document.querySelector<HTMLElement>('[data-open-key="list:'+key.slice(10)+'"]')?.scrollIntoView({block:'start',behavior:'instant'});else this.restore()}
   if(button.dataset.evidence&&!button.onclick)this.evidence(button.dataset.evidence);
   if(button.dataset.screenRole){this.capture(button);this.annotate(button.dataset.screenRole)}
   if(button.hasAttribute('data-screen-materials'))this.materials?.(button.dataset.materialFile);
   if(button.hasAttribute('data-screen-personnel')){document.querySelector('#personnel-panel')?.scrollIntoView({block:'start'})}
   if(button.hasAttribute('data-screen-rerun')){this.capture(button);this.rerun()}
  };
 }
}
