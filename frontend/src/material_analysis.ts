type Api=(path:string,init?:RequestInit)=>Promise<any>;type Esc=(v:unknown)=>string;
export class MaterialAnalysis{
 private investigation:any=null;
 currentInvestigation(){return this.investigation}
 setInvestigation(value:any){if(!value)return;const old=this.investigation;if(!old?.run_id||value.order>old.order||value.run_id===old.run_id&&value.version>=old.version)this.investigation=value}
 private cid='';private data:any=null;private timer:ReturnType<typeof setTimeout>|null=null;private generation=0;private active=false;private offset=0;private loading=false;private reloadPending=false;private snapshot='';private readError=false;
 private expandedFacts=new Set<string>();private factPages=new Map<string,number>();
 constructor(private api:Api,private esc:Esc,private changed:()=>void,private source:(ids:string[],matches?:any[])=>Promise<void>,private review:(id:string)=>void,private history:(id:string)=>void){document.addEventListener('material-review-saved',()=>{if(this.active)void this.load()})}
 private summaries=new Map<string,any>();
 restore(cid:string,token?:string){
  const data=this.summaries.get(cid);
  if(!token||data?.summary_token!==token)return;
  this.cid=cid;this.data=data;this.offset=0;this.readError=false;this.snapshot=data.snapshot_ref||'';
 }
 clearSummaries(){this.summaries.clear()}
 reset(){this.investigation=null;this.deactivate();this.cid='';this.data=null;this.offset=0;this.snapshot='';this.loading=false;this.readError=false;this.expandedFacts.clear();this.factPages.clear()}
 deactivate(){this.loading=false;this.reloadPending=false;this.active=false;++this.generation;if(this.timer)clearTimeout(this.timer);this.timer=null}
 incomplete(){return Boolean(this.data&&(this.data.stale||this.data.status!=='completed'||this.data.screening_conclusion?.state==='incomplete')&&!this.pending())}
 pending(){return Boolean(['queued','running'].includes(this.data?.status))}
 html(allowClear=true){const d=this.data,e=this.esc,i=this.investigation||d?.investigation;const items=d?.items||[];
  const agentFacts=new Set(items.filter((r:any)=>r.investigation_result).map((r:any)=>r.fact_key).filter(Boolean));
  const conclusions=(i?.conclusions||[]).filter((r:any)=>!agentFacts.has(r.risk_fact_key));
  const FACTS_PAGE_SIZE=5;
  const facts=(r:any,key:string)=>{
   const list:any[]=r.source_facts||[];
   if(!list.length)return '';
   const open=this.expandedFacts.has(key);
   if(!open)return `<div class="my-2"><button type="button" class="btn btn-sm btn-outline-secondary" data-facts-toggle="${e(key)}">展开出处明细（共 ${list.length} 条）</button></div>`;
   const totalPages=Math.max(1,Math.ceil(list.length/FACTS_PAGE_SIZE));
   const page=Math.min(Math.max(0,this.factPages.get(key)||0),totalPages-1);
   const slice=list.slice(page*FACTS_PAGE_SIZE,(page+1)*FACTS_PAGE_SIZE);
   const rows=slice.map((f:any)=>`<div class="border-start ps-3 mb-2"><strong>${e(f.bidder||f.bidder_id||'主体待确认')}</strong> · ${e(f.file_name||f.name||'材料')}<p class="mb-1 text-secondary">${e(typeof f.location==='string'?f.location:f.location?.page?'第 '+f.location.page+' 页':f.location?.line?'第 '+f.location.line+' 行':f.location?.address||'')}</p><p class="mb-1">${e(f.value??f.excerpt??'')}</p></div>`).join('');
   const pager=totalPages>1?`<div class="d-flex align-items-center gap-2 mt-2 mb-2"><button type="button" class="btn btn-sm btn-outline-secondary" data-facts-page="${e(key)}" data-page="${page-1}" ${page<=0?'disabled':''}>上一页</button><span class="text-secondary small">第 ${page+1} / ${totalPages} 页（共 ${list.length} 条）</span><button type="button" class="btn btn-sm btn-outline-secondary" data-facts-page="${e(key)}" data-page="${page+1}" ${page>=totalPages-1?'disabled':''}>下一页</button></div>`:'';
   return `<div class="my-2"><button type="button" class="btn btn-sm btn-outline-secondary mb-2" data-facts-toggle="${e(key)}">收起出处明细（共 ${list.length} 条）</button>${rows}${pager}</div>`;
  };
  const renderItem=(r:any,idx:number)=>`<article class="evidence mt-3"><strong>${e(r.title)}</strong><span class="badge bg-blue-lt ms-2">${e(r.label)}</span><p class="text-secondary">${e(r.origin)}</p><p>${e(r.reason)}</p>${facts(r,'item:'+(r.id||idx))}${(r.remaining||[]).map((v:string)=>`<p class="text-warning">需补充：${e(v)}</p>`).join('')}<button class="btn btn-sm btn-outline-primary me-2" data-material-sources="${e(JSON.stringify(r.preview_evidence_ids||r.evidence_ids))}" data-match-spans="${e(JSON.stringify(r.source_facts||[]))}">查看依据</button><button class="btn btn-sm btn-outline-primary" data-material-review="${e(r.id)}">复核此项</button><button class="btn btn-sm btn-link" data-material-history="${e(r.finding_id)}">版本与复核历史</button>${r.reviews?.length?`<p class="mt-2">人工复核：${e(({confirmed:'确认线索',excluded:'排除线索',needs_more:'需要补充'} as Record<string,string>)[r.reviews.at(-1).decision]||'已保存')} · ${e(r.reviews.at(-1).note)}</p>`:''}</article>`;
  const clear=allowClear&&d?.status==='completed'&&!d.stale&&!d.checks_summary?.incomplete&&d.active_count===0&&d.material_count===0&&!d.pending_clue_count&&d?.screening_conclusion?.eligible;
  const unchecked=d?.screening_conclusion?.unchecked||[];
  return `<section id="material-analysis-panel">${clear?`<div class="alert alert-success" role="status" data-screen-clear><strong>${e(d.screening_conclusion.title)}</strong>${unchecked.length?`<p class="mb-0 mt-1">本次未包含 ${e(unchecked.join("、"))}。</p>`: ''}</div>`:''}${allowClear&&d?.screening_conclusion&&['incomplete','needs_materials','pending_review'].includes(d.screening_conclusion.state)?`<p class="text-warning" data-screen-incomplete>${e(d.screening_conclusion.title)}</p>`:''}<p data-result-counts>${d?.active_count!==undefined?`线索 ${e(d.active_count)} 项 · 缺口 ${e(d.material_count)} 项${d.pending_clue_count?` · 待调查 ${e(d.pending_clue_count)} 项`:''}`:this.readError?'初筛结果暂时无法加载。':'正在读取初筛结果…'}</p>${this.readError?'<button class="btn btn-sm btn-outline-primary" data-material-retry>重新读取结果</button>':''}${d?.status==='completed'?'':`<p>${e(d?.summary||'正在读取初筛结果…')}</p>`}${d?.checks_summary?.incomplete?'<p class="text-warning">部分来源暂不可核验，相应内容未作判断。</p>':''}<p class="text-secondary" data-investigation-status>${e(i?.label||'尚未开始深度调查')}</p>${d?.stale?'<p class="text-warning">材料或判断规则已更新，请重新核查。</p>':''}${d?.notice?`<p class="text-warning">${e(d.notice)}</p>`:''}${d&&['queued','running'].includes(d.status)?`<p role="status">初筛正在检查材料，进度 ${e(d.progress??0)}%</p>`:''}${items.filter((r:any)=>!i?.run_id||!r.investigation_result).map(renderItem).join('')}${(d?.pending_items||[]).map((r:any,idx:number)=>`<article class="evidence mt-3" data-pending-investigation><strong>${e(r.title)}</strong><span class="badge bg-yellow-lt ms-2">${r.manual_review_required?"待人工复核":"待深度调查"}</span>${r.reason?`<p>${e(r.reason)}</p>`:''}${facts(r,'pending:'+(r.id||r.title||idx))}<p class="text-secondary">${e(r.next_check)}</p>${r.reviews?.length?`<p>人工复核：${e(r.reviews.at(-1).note)}</p>`:''}${r.manual_review_required&&r.id?`<button class="btn btn-sm btn-outline-primary me-2" data-material-review="${e(r.id)}">复核此项</button>`:""}${r.evidence_ids?.length?`<button class="btn btn-sm btn-outline-primary" data-material-sources="${e(JSON.stringify(r.evidence_ids))}" data-match-spans="${e(JSON.stringify(r.source_facts||[]))}">查看依据原文</button>`:''}</article>`).join('')}${(d?.material_requests||[]).map((r:any)=>`<article class="evidence mt-3"><strong>需要补充或确认材料</strong><p>${e(r.title)}</p><a class="btn btn-outline-primary" href="#/projects/${e(this.cid)}/documents">查看或补充材料</a></article>`).join('')}${i?.run_id?`<section class="mt-3" data-investigation-conclusion><h4>${i.historical?'上次深度调查结论':'深度调查结论'}</h4><p class="fw-bold">${e(i.summary)}</p>${i.notice?`<p class="text-warning">${e(i.notice)}</p>`:''}${items.filter((r:any)=>r.investigation_result).map(renderItem).join('')}${conclusions.map((r:any,idx:number)=>`<section class="evidence mt-3"><strong>${e(r.label)}：${e(r.title)}</strong><p>${e(r.reason)}</p>${facts(r,'conc:'+(r.id||r.title||idx))}${(r.remaining||[]).map((v:string)=>`<p>需补充：${e(v)}</p>`).join('')}${!r.source_valid?'<p class="text-warning">部分依据暂不可核验，原记录仅供历史查阅。</p>':''}${r.evidence_ids?.length?`<button class="btn btn-sm btn-outline-primary" data-material-sources="${e(JSON.stringify(r.evidence_ids))}" data-match-spans="${e(JSON.stringify(r.source_facts||[]))}">查看依据原文</button>`:''}</section>`).join('')}<p class="text-secondary">${e(i.scope_notice)}</p></section>`:''}${d?.next_offset!==null&&d?.next_offset!==undefined?'<button class="btn btn-outline-primary mt-3" data-material-next>下一页</button>':''}${this.offset?'<button class="btn btn-outline-secondary mt-3" data-material-first>返回首页</button>':''}${d?.reviewed_exclusions?.length?`<details class="mt-3"><summary>人工复核记录</summary>${d.reviewed_exclusions.map((r:any)=>`<p>${e(r.title)}：已人工排除 · ${e(r.note)}</p><button class="btn btn-link" data-material-history="${e(r.finding_id)}">版本与复核历史</button>`).join('')}</details>`:''}<details class="mt-3"><summary>检查范围与说明</summary><p>普通共同内容和仅有相似依据的对应不计为风险线索。</p>${!clear&&unchecked.length?`<p>本次未包含：${e(d.screening_conclusion.unchecked.join('、'))}。</p>`:''}${['semantic_scope','visual_scope'].map(k=>d?.coverage?.[k]?`<p>${e(d.coverage[k])}</p>`:'').join('')}${(d?.coverage?.warnings||[]).map((v:string)=>`<p>${e(v)}</p>`).join('')}<p>${e(d?.scope_notice||'结论仅限已检查的上传材料。')}</p></details></section>`}

 bind(cid:string){const returning=!this.active;this.active=true;if(this.cid!==cid){this.cid=cid;this.data=null;this.offset=0;this.snapshot='';this.readError=false;this.expandedFacts.clear();this.factPages.clear();void this.load()}else if(returning&&(!this.data||this.pending()))void this.load();
  const bind=(selector:string,fn:()=>Promise<void>|void)=>document.querySelector(selector)?.addEventListener('click',()=>{Promise.resolve(fn()).catch(()=>{if(this.active&&this.cid===cid){this.data={...this.data,summary:'本次操作未完成，请刷新后重试。'};this.changed()}})});
  bind('[data-material-retry]',()=>this.load());bind('[data-material-next]',()=>{this.offset=this.data.next_offset;return this.load()});bind('[data-material-first]',()=>{this.offset=0;return this.load()});document.querySelectorAll<HTMLElement>('[data-facts-toggle]').forEach(el=>el.onclick=()=>{const k=el.dataset.factsToggle!;if(this.expandedFacts.has(k))this.expandedFacts.delete(k);else{this.expandedFacts.add(k);this.factPages.set(k,0)}this.changed()});document.querySelectorAll<HTMLElement>('[data-facts-page]').forEach(el=>el.onclick=()=>{const k=el.dataset.factsPage!,p=Number(el.dataset.page||'0');if(!Number.isNaN(p)&&p>=0){this.factPages.set(k,p);this.changed()}});document.querySelectorAll<HTMLElement>('[data-material-sources]').forEach(el=>el.onclick=()=>void this.source(JSON.parse(el.dataset.materialSources!),JSON.parse(el.dataset.matchSpans||"[]")));document.querySelectorAll<HTMLElement>('[data-material-review]').forEach(el=>el.onclick=()=>this.review(el.dataset.materialReview!));document.querySelectorAll<HTMLElement>('[data-material-history]').forEach(el=>el.onclick=()=>this.history(el.dataset.materialHistory!));}
 refresh(){
  if(this.loading){this.reloadPending=true;return}
  return this.load();
 }

 async load(attempt=0){
  if(!this.cid||this.loading)return;
  const generation=++this.generation,cid=this.cid;
  const isCurrent=()=>this.active&&generation===this.generation&&cid===this.cid;
  this.loading=true;
  if(this.timer)clearTimeout(this.timer);
  this.timer=null;
  try{
   const d=await this.api(`/api/cases/${cid}/material-analysis?offset=${this.offset}${this.offset&&this.snapshot?'&snapshot_ref='+encodeURIComponent(this.snapshot):''}`);
   if(!isCurrent())return;
   this.data=d;
   if(this.offset===0&&d.summary_token){
    this.summaries.delete(cid);this.summaries.set(cid,d);
    if(this.summaries.size>8)this.summaries.delete(this.summaries.keys().next().value!);
   }
   this.readError=false;
   this.setInvestigation(d.investigation);
   this.snapshot=d.snapshot_ref||'';
   this.changed();
   if(['queued','running'].includes(d.status))this.timer=setTimeout(()=>void this.load(),1500);
  }catch(error){
   if(!isCurrent())return;
   const status=(error as {status?:number})?.status;
   if(status===409){this.offset=0;this.snapshot=''}
   const transient=status===409||status===429||(status!==undefined&&status>=500)||error instanceof TypeError||error instanceof SyntaxError;
   if(transient&&attempt<3){this.timer=setTimeout(()=>void this.load(attempt+1),600*2**attempt);return}
   this.readError=true;
   this.changed();
  }finally{
   if(generation===this.generation){
    this.loading=false;
    if(this.reloadPending){this.reloadPending=false;void this.load()}
   }
  }
 }
}
