import {matchingFinding,inlineReview} from './inline_review';
import {cardSummary} from './screen_card_summary';
import {quoteDiagnostic} from './quote_diagnostic';
import {pager,readable,toolNames} from './display_values';
type Escape=(value:any)=>string;
export class ScreenResults {
 private findings:any[]=[];private agent:any=null;private integrated:(()=>{html:string,pending:boolean,incomplete?:boolean})|null=null;
 setIntegrated(render:()=>{html:string,pending:boolean,incomplete?:boolean}){this.integrated=render}
 setAgent(run:any){this.agent=run}
 setFindings(items:any[]){this.findings=items}
 private result:any=null;private job:any=null;private files:any[]=[];private caseId='';
 private pages:Record<string,number>={};private opened=new Set<string>();private filter='';private groupPage=0;
 private anchor:{key:string,top:number}|null=null;
 constructor(private esc:Escape,private evidence:(id:string)=>void,private annotate:(id:string)=>void,private rerun:()=>void,private after:()=>void,private materials?:(id?:string)=>void,private actions?:{review:(id:string)=>void,history:(id:string)=>void,personnel:(task:any)=>void,archive?:()=>void,groupEvidence?:(ids:string[],spans:any[])=>void,records?:(cid:string,offset:number,tool:string,key:string,signal:AbortSignal)=>Promise<any>}){}
 reset(caseId:string){if(this.caseId!==caseId){this.refreshRecords();this.caseId=caseId;this.pages={};this.opened.clear();this.filter='';this.groupPage=0;this.anchor=null}}
 private raw:any=null;
 private pending:AbortController|null=null;
 private rawError=false;
 refreshRecords(){this.pending?.abort();this.pending=null;this.raw=null;this.rawError=false}
 private async loadRecords(){
  const result=this.result;
  if(!result||this.pending||this.raw||!this.actions?.records)return;
  this.rawError=false;
  const request=new AbortController();this.pending=request;
  const cid=result.case_id||this.caseId;
  try{
   const raw=await this.actions.records(cid,this.groupPage*6,this.filter,result.snapshot_key,request.signal);
   if(request.signal.aborted)return;
   const last=Math.max(0,Math.ceil(raw.total/6)-1);
   if(this.groupPage>last){this.groupPage=last;this.pending=null;void this.loadRecords();return}
   this.raw=raw;
  }catch{if(!request.signal.aborted)this.rawError=true}
  finally{if(!request.signal.aborted){this.pending=null;this.redraw()}}
 }
 private key(g:any){return [g.tool,g.inputs?.a,g.inputs?.b,g.inputs?.file_id].filter(Boolean).join(':')}
 private page(key:string,total:number,size=10){return this.pages[key]=Math.max(0,Math.min(this.pages[key]||0,Math.ceil(total/size)-1))}
 private sources(ids:string[],key:string,summaries:any[]=[]){
  const p=this.page(key,ids.length),labels=new Map(summaries.map(e=>[e.id,e.label]));
  return ids.length?`<details class="mt-3" data-open-key="${this.esc(key)}" ${this.opened.has(key)?'open':''}><summary>原文来源 · ${ids.length} 处</summary><div class="result-source-list">${ids.slice(p*10,(p+1)*10).map((id,i)=>`<button type="button" class="btn btn-sm btn-outline-primary" data-evidence="${this.esc(id)}">${this.esc(labels.get(id)||'原文来源 '+(p*10+i+1))}</button>`).join('')}</div>${pager(p,ids.length,10,key,this.esc)}</details>`:'';
 }
 private group(g:any){
  const key=this.key(g),v=cardSummary(g),c=g.contract,gi=g.original_group_index??(this.result?.results||[]).indexOf(g);
  const classified=(this.raw?.presentation?.candidate_records||this.result?.presentation?.candidate_records||this.result?.presentation?.text_records||[]).filter((r:any)=>r.group_index===gi);
  const personnel=(this.raw?.presentation?.person_tasks||this.result?.presentation?.person_tasks||[]).filter((r:any)=>(g.exclusions||[]).some((x:any)=>x.sources?.includes(r.source_id)));
  if(personnel.length)v.gaps=[];
  if(classified.length)v.label=classified.some((r:any)=>r.category==='clue')?'待核查线索':classified.some((r:any)=>r.category==='observation')?'文字对应记录':classified.some((r:any)=>r.category==='general')?'一般重复内容':classified.some((r:any)=>r.category==='issue')?'发现问题':'已解释或排除';
  const parties=c?.parties?.length?c.parties:(['a','b','file_id'].flatMap(side=>{const f=this.files.find(f=>f.id===g.inputs?.[side]);return f?[{file_name:f.name,bidder:f.bidder_id}]:[]}));
  const e=this.esc,p=this.page(key+':facts',v.facts.length),gp=this.page(key+':gaps',v.gaps.length);
  const comparison=parties.map((p:any,i:number)=>`<div class="comparison-party"><span class="comparison-side">${parties.length===2?'材料'+(i===0?'一':'二'):'核查材料'}</span><div><strong>${e(p.bidder||'主体未确认')}</strong><div class="text-secondary">${e(p.file_name||'材料未确认')}</div></div></div>`).join('');
  const facts=v.facts.slice(p*10,(p+1)*10).map((f,fi)=>{const item=g.findings_candidates[p*10+fi],r=classified.find((r:any)=>r.candidate_index===p*10+fi),finding=matchingFinding(this.raw?.findings||this.findings,g.tool,item);return `<div class="candidate-record" data-card-fact data-category="${e(r?.category||'clue')}"><strong>${r?e(r.category==='general'?'一般重复内容':r.category==='clue'?'待核查线索':r.category==='excluded'?'人工已排除':r.category==='issue'?'发现问题':r.category==='observation'?'文字对应记录':'调查已有解释')+' · ':''}${e(f.text)}</strong>${r?`<p class="text-secondary">${e(r.reason)}</p>`:''}${f.excerpt?`<p class="candidate-text">「${e(f.excerpt.slice(0,140))}${f.excerpt.length>140?'…':''}」</p>`:''}<div class="result-actions">${f.sources.length?`<button type="button" class="btn btn-sm btn-link" data-evidence-group="${e(JSON.stringify(f.sources))}" data-evidence-spans="${e(JSON.stringify([...(item?.left_sources||[]),...(item?.right_sources||[])].map((span:any)=>({evidence_id:span.source,start:span.start,end:span.end}))))}">查看本条依据（${f.sources.length}）</button>`:''}</div>${inlineReview(finding,e)}</div>`}).join('');
  const gaps=v.gaps.slice(gp*10,(gp+1)*10).map(t=>`<p class="screen-conclusion" data-card-gap>${e(t)}</p>`).join('');
  const controls=v.annotations.map(id=>`<button type="button" class="btn btn-sm btn-outline-primary" data-screen-role="${e(id)}">确认${id===g.inputs?.a?'材料一':id===g.inputs?.b?'材料二':e(this.files.find(f=>f.id===id)?.name||'材料')}报价口径</button>`).join('');
  const qp=this.page(key+':quote',(g.metrics?.items?.length||0)+(g.exclusions?.length||0));
  return `<article class="evidence result-group" data-group-key="${e(key)}"><div class="result-group-heading"><strong>${e(g.tool==='compare_documents'?'投标文件文本比对':toolNames[g.tool]||'核查结果')}</strong><span class="badge ${v.failed?'bg-red-lt':v.label==='无异常'?'bg-green-lt':['一般重复内容','文字对应记录'].includes(v.label)?'bg-secondary-lt':'bg-yellow-lt'}">${e(this.result?.stale?'上次结果 · '+v.label:v.label)}</span></div>${comparison?`<div class="comparison-parties">${comparison}</div>`:''}${facts}${v.facts.length>10?pager(p,v.facts.length,10,key+':facts',e):''}${gaps}${personnel.map((t:any)=>this.task(t)).join('')}${v.gaps.length>10?pager(gp,v.gaps.length,10,key+':gaps',e):''}${v.limits.map(t=>`<p class="text-secondary" data-card-limit>${e(t)}</p>`).join('')}${!v.facts.length&&!v.gaps.length&&!v.limits.length&&!personnel.length?`<p class="screen-conclusion">${e(v.empty)}</p>`:''}${controls?`<div class="result-actions">${controls}</div>`:''}${v.failed?'<button class="btn btn-sm btn-primary" data-screen-rerun>重新检查</button>':''}${Object.keys(v.metrics).length?`<details class="mt-2" data-card-metrics data-open-key="${e(key)}" ${this.opened.has(key)?'open':''}><summary>计算指标</summary>${readable(v.metrics,e,this.files)}</details>`:''}${g.tool==='analyze_quote_pattern'&&(g.metrics?.items?.length||g.exclusions?.length)?`<details class="mt-2" data-open-key="${e(key+':rows')}" ${this.opened.has(key+':rows')?'open':''}><summary>报价明细</summary>${quoteDiagnostic(g,e,qp,key+':quote',true)}</details>`:''}${this.sources(g.evidence_ids||[],key+':sources',g.evidence_summaries)}</article>`;
 }
 private task(t:any){
  const e=this.esc,files=t.files||[],controls=t.action==='retry'?'<button class="btn btn-sm btn-primary" data-screen-rerun>重新初筛</button>':t.source_id?`<button class="btn btn-sm btn-outline-primary" data-person-task="${e(t.id)}">核对${e(t.person?.name||'此人')}的资料</button><button class="btn btn-sm btn-link" data-evidence="${e(t.source_id)}">查看姓名原文</button>`:files.length&&t.action!=='retry'&&t.action!=='personnel'?t.file_ids.map((id:string)=>`<button class="btn btn-sm btn-outline-primary" ${t.action==='annotate'?`data-screen-role="${e(id)}"`:`data-screen-materials data-material-file="${e(id)}"`}>${e(files.find((f:any)=>f.id===id)?.name||'查看材料')}</button>`).join(''):`<button class="btn btn-sm btn-outline-primary" ${t.action==='retry'?'data-screen-rerun':t.action==='personnel'?'data-screen-personnel':'data-screen-materials'}>${t.action==='retry'?'重新检查':t.action==='personnel'?'补充人员资料':'查看材料'}</button>`;
  return `<div class="mb-3" data-task="${e(t.id)}"><p>${e(t.summary)}</p><div class="result-actions">${controls}</div></div>`;
 }
 private business(a:any){
  const agentStatus=this.agent?.status&&this.agent.status!=='none'?(this.agent.stale?'stale':this.agent.status):a.investigation_status;
  const agentLabel=this.agent?.display_status||({not_started:'尚未执行',none:'尚未执行',queued:'等待执行',running:'调查中',completed:'已完成',failed:'执行失败',cancelled:'已取消',recoverable:'等待恢复',partial:'未完成',waiting_input:'等待补充材料',stale:'上次调查已过期'} as Record<string,string>)[agentStatus]||'尚未执行';
  const lifecycle:Record<string,string>={queued:'规则初筛排队中',running:'规则初筛进行中',paused:'规则初筛已暂停',cancelled:'规则初筛已取消',failed:'规则初筛执行中断'};
  const title=lifecycle[this.job?.status]||(this.result?.stale?'上次规则初筛已完成':'规则初筛已完成');
  if(this.integrated){const content=this.integrated();return `<section class="mb-3" data-business-assessment><h3 data-execution-state>${this.esc(content.pending&&!this.result?.stale?'规则初筛正在检查材料':content.incomplete?'规则初筛部分检查未完成':title)}</h3>${content.html}</section>`;}
  const v=this.result?.presentation||{issues:a.issues.filter((i:any)=>i.investigation_status!=='explained').map((i:any)=>({...i,summary:i.title})),clues:[],tasks:[]};
  const p=this.page('issues',v.issues.length),cp=this.page('clues',v.clues.length),tp=this.page('tasks',v.tasks.length);
  const record=(i:any)=>`<article class="evidence"><strong>${this.esc(i.summary)}</strong>${i.lot_id?`<p class="text-secondary">标段 ${this.esc(i.lot_id)}</p>`:''}${i.group_index!=null?`<button class="btn btn-sm btn-link" data-locate-group="${i.group_index}">查看对应结果</button>`:''}${inlineReview(matchingFinding(this.findings,i.rule_id?'business:'+i.rule_id:'',i),this.esc)}${i.reason&&i.reason!==i.summary?`<details><summary>判断依据</summary><p>${this.esc(i.reason)}</p></details>`:''}${this.sources(i.evidence_ids||[],'summary:'+i.id)}</article>`;
  return `<section class="mb-3" data-business-assessment><h3 data-execution-state>${this.esc(title)}</h3><p data-result-counts>问题 ${v.issues.length} 项 · 线索 ${v.clues.length} 项 · 缺口 ${v.gap_count??v.tasks.length} 项${v.refresh_count?' · 待更新 '+v.refresh_count+' 项':''}${v.general_count?' · 一般重复内容 '+v.general_count+' 项':''}${!v.issues.length&&!v.clues.length&&!v.tasks.length?' · 无异常':''}</p><p class="text-secondary">Agent 深度调查：${this.esc(agentLabel)}</p>${v.issues.slice(p*10,(p+1)*10).map(record).join('')}${v.issues.length>10?pager(p,v.issues.length,10,'issues',this.esc):''}${v.clues.length?`<h4>调查线索</h4>${v.clues.slice(cp*10,(cp+1)*10).map(record).join('')}${v.clues.length>10?pager(cp,v.clues.length,10,'clues',this.esc):''}`:''}${v.tasks.length?`<h4>待处理事项</h4><div data-actionable-tasks>${v.tasks.slice(tp*10,(tp+1)*10).map((t:any)=>this.task(t)).join('')}</div>${v.tasks.length>10?pager(tp,v.tasks.length,10,'tasks',this.esc):''}`:''}</section>`;
 }

 html(result:any,files:any[],job?:any){
  if(this.result?.snapshot_key!==result?.snapshot_key)this.refreshRecords();
  this.result=result;this.files=files;this.job=job;
  if(!result)return `<section class="card screen-workbench" data-screen-root><div class="card-body"><h3>${this.esc(job?.contract?.label||'尚未执行初筛')}</h3><p>候选数量未确定。${job?'请查看任务进度；只有完成的可核验结果才会发布。':'请确认材料标注后开始规则初筛。'}</p></div></section>`;
  const groups=this.raw?.items||[];
  const tools=this.raw?.tools||[];
  return `<section class="card screen-workbench" data-screen-root><div class="card-header"><h3 class="card-title">规则初筛结果</h3><span class="text-secondary ms-2">材料版本 ${this.esc(result.material_revision)}</span>${(result.has_history||this.findings.some(f=>f.stale||f.reviews?.length))?'<button class="btn btn-sm btn-link ms-auto" data-review-archive>历史复核记录</button>':''}</div><div class="card-body">${result.stale?'<div class="alert alert-warning" data-rerun-notice>当前保留上次结果，请重新初筛；执行期间请等待新结果发布。<button type="button" class="btn btn-sm btn-primary ms-2" data-screen-rerun>重新初筛</button></div>':''}${result.assessment?this.business(result.assessment):'<p class="text-warning">历史业务契约：此快照只有原始计算结果，请重新规则初筛后查看重点问题。</p>'}<details data-open-key="raw-records" ${!result.assessment||this.opened.has('raw-records')?'open':''}><summary>原始观察与计算检查记录</summary><p class="text-secondary">${this.esc(result.notice||'结果是待人工核查线索，不构成串通认定')}</p>${(this.raw?.warnings||[]).map((w:string)=>`<p class="text-warning">${this.esc(w)}</p>`).join('')}${result.snapshot_key?`<button type="button" class="btn btn-outline-primary mb-3" data-content-snapshot="${this.esc(result.snapshot_key)}">浏览重复内容与全部位置</button>`:'<p class="text-warning">历史契约结果：原始快照保留，覆盖语义未按新版本回填。</p>'}<div class="result-toolbar"><label>筛选工具 <select class="form-select" data-group-filter><option value="">全部工具</option>${(tools as string[]).map(t=>`<option value="${this.esc(t)}" ${this.filter===t?'selected':''}>${this.esc(toolNames[t]||'其他核查')}</option>`).join('')}</select></label>${this.raw?pager(this.groupPage,this.raw.total,6,'groups',this.esc):''}</div>${this.raw?groups.map((g:any)=>this.group(g)).join('')||'<p>当前筛选没有结果组。</p>':this.rawError?'<p>明细暂时无法读取。<button class="btn btn-link" data-retry-raw>重试</button></p>':'<p role="status">展开后读取当前页明细。</p>'}</details></div></section>`;
 }
 capture(element?:Element|null){const group=element?.closest<HTMLElement>('[data-group-key]')||Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).sort((a,b)=>Math.abs(a.getBoundingClientRect().top)-Math.abs(b.getBoundingClientRect().top))[0];if(group)this.anchor={key:group.dataset.groupKey!,top:group.getBoundingClientRect().top}}
 restore(){if(!this.anchor)return;const a=this.anchor;requestAnimationFrame(()=>{const group=Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).find(g=>g.dataset.groupKey===a.key);if(group)window.scrollBy(0,group.getBoundingClientRect().top-a.top)})}
 private redraw(){const root=document.querySelector('[data-screen-root]');if(root){root.outerHTML=this.html(this.result,this.files,this.job);this.bind();this.after()}}
 bind(){
  const root=document.querySelector<HTMLElement>('[data-screen-root]');if(!root)return;
  root.querySelectorAll<HTMLDetailsElement>('[data-open-key]').forEach(el=>el.ontoggle=()=>{const key=el.dataset.openKey!;if(el.open){this.opened.add(key);if(key==='raw-records'&&!this.rawError)void this.loadRecords()}else this.opened.delete(key)});
  if(root.querySelector<HTMLDetailsElement>('[data-open-key="raw-records"]')?.open&&!this.rawError)void this.loadRecords();
  root.querySelector<HTMLSelectElement>('[data-group-filter]')?.addEventListener('change',e=>{this.opened.add('raw-records');this.filter=(e.target as HTMLSelectElement).value;this.groupPage=0;this.refreshRecords();this.redraw()});
  root.onclick=e=>{
   const button=(e.target as Element).closest<HTMLElement>('button');if(!button)return;
   if(button.hasAttribute('data-locate-group')){const index=Number(button.dataset.locateGroup);this.filter='';this.groupPage=Math.floor(index/6);this.refreshRecords();this.opened.add('raw-records');this.redraw();document.querySelectorAll('[data-group-key]')[index%6]?.scrollIntoView({block:'start'})}
   if(button.hasAttribute('data-retry-raw')){this.refreshRecords();void this.loadRecords()}
   if(button.hasAttribute('data-review-archive'))this.actions?.archive?.();
   if(button.dataset.versionReview&&!button.onclick)this.actions?.review(button.dataset.versionReview);
   if(button.dataset.versionHistory&&!button.onclick)this.actions?.history(button.dataset.versionHistory);
   if(button.dataset.personTask){const t=(this.raw?.presentation?.person_tasks||this.result?.presentation?.person_tasks)?.find((t:any)=>t.id===button.dataset.personTask);if(t)this.actions?.personnel(t)}
   if(button.dataset.page){const key=button.dataset.page;this.capture(button);if(key==='groups'){this.groupPage=Number(button.dataset.to);this.refreshRecords()}else this.pages[key]=Number(button.dataset.to);this.redraw();if(key==='groups')document.querySelector('[data-group-filter]')?.scrollIntoView({block:'start'});else this.restore()}
   if(button.dataset.evidence&&!button.onclick)this.evidence(button.dataset.evidence);
   if(button.dataset.evidenceGroup)this.actions?.groupEvidence?.(JSON.parse(button.dataset.evidenceGroup),JSON.parse(button.dataset.evidenceSpans||'[]'));
   if(button.dataset.screenRole){this.capture(button);this.annotate(button.dataset.screenRole)}
   if(button.hasAttribute('data-screen-materials'))this.materials?.(button.dataset.materialFile);
   if(button.hasAttribute('data-screen-personnel')){document.querySelector('#personnel-panel')?.scrollIntoView({block:'start'})}
   if(button.hasAttribute('data-screen-rerun')){this.capture(button);this.rerun()}
  };
 }
}
