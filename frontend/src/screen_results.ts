import {resultContract} from './result_contract';
import {quoteDiagnostic} from './quote_diagnostic';
import {pager,readable,toolNames} from './display_values';
type Escape=(value:any)=>string;
export class ScreenResults {
 private result:any=null;private job:any=null;private files:any[]=[];private caseId='';
 private pages:Record<string,number>={};private opened=new Set<string>();private filter='';private groupPage=0;
 private anchor:{key:string,top:number}|null=null;
 constructor(private esc:Escape,private evidence:(id:string)=>void,private annotate:(id:string)=>void,private rerun:()=>void,private after:()=>void){}
 reset(caseId:string){if(this.caseId!==caseId){this.caseId=caseId;this.pages={};this.opened.clear();this.filter='';this.groupPage=0;this.anchor=null}}
 private key(g:any){return [g.tool,g.inputs?.a,g.inputs?.b,g.inputs?.file_id].filter(Boolean).join(':')}
 private page(key:string,total:number,size=10){return this.pages[key]=Math.max(0,Math.min(this.pages[key]||0,Math.ceil(total/size)-1))}
 private sources(ids:string[],key:string,summaries:any[]=[]){
  const p=this.page(key,ids.length),labels=new Map(summaries.map(e=>[e.id,e.label]));
  return ids.length?`<details class="mt-3" data-open-key="${this.esc(key)}" ${this.opened.has(key)?'open':''}><summary>原文来源 · ${ids.length} 处</summary><div class="result-source-list">${ids.slice(p*10,(p+1)*10).map((id,i)=>`<button type="button" class="btn btn-sm btn-outline-primary" data-evidence="${this.esc(id)}">${this.esc(labels.get(id)||'原文来源 '+(p*10+i+1))}</button>`).join('')}</div>${pager(p,ids.length,10,key,this.esc)}</details>`:'';
 }
 private candidates(g:any,key:string){
  const items=g.findings_candidates||[],p=this.page(key,items.length);
  if(!items.length)return `<p class="text-secondary">${g.contract?.state==='completed_empty'?'本工具在声明范围内完成，未发现候选线索。':'尚无可展示候选，请查看状态、覆盖和材料缺口。'}</p>`;
  return `<h4>候选线索</h4>${items.slice(p*10,(p+1)*10).map((c:any)=>`<div class="candidate-record">${g.tool==='compare_documents'?`<p class="candidate-text">${this.esc(c.text||c.normalized_text||'原文见来源')}</p><p class="text-secondary small">代表片段；完整重复内容和全部位置见分页目录。</p>`:readable(c,this.esc,this.files)}</div>`).join('')}${pager(p,items.length,10,key,this.esc)}`;
 }
 private group(g:any){
  const key=this.key(g),c=g.contract,parties=c?.parties?.length?c.parties:(['a','b','file_id'].flatMap(side=>{const f=this.files.find(f=>f.id===g.inputs?.[side]);return f?[{file_name:f.name,bidder:f.bidder_id}]:[]}));
  const exclusions=g.exclusions||[],ekey=key+':excluded',ep=this.page(ekey,exclusions.length);
  const detail=g.tool==='analyze_quote_pattern'?quoteDiagnostic(g,this.esc,this.page(key+':quote',(g.metrics?.items?.length||0)+exclusions.length),key+':quote').replaceAll('data-role=','data-screen-role='):`${Object.keys(g.metrics||{}).length?`<h4>计算指标</h4>${readable(g.tool==='compare_documents'?{a:g.metrics.a,b:g.metrics.b}:g.metrics,this.esc,this.files)}`:''}${this.candidates(g,key+':candidates')}${exclusions.length?`<h4>排除与反证</h4>${exclusions.slice(ep*10,(ep+1)*10).map((e:any)=>`<div class="candidate-record">${readable({reason:e.reason||e.interpretation||'模板覆盖',text:(e.text||'')+(e.text_truncated?'…（预览，完整原文见来源）':'')},this.esc,this.files)}${[e.document,e.template,e.evidence_id].filter(Boolean).map(id=>`<button type="button" class="btn btn-sm btn-link" data-evidence="${this.esc(id)}">查看原文</button>`).join('')}</div>`).join('')}${pager(ep,exclusions.length,10,ekey,this.esc)}`:'<p class="text-secondary">本工具没有排除记录。</p>'}`;
  const clean=c?.state==='completed_empty'&&c.coverage?.complete===true&&g.status==='ok'&&!this.result?.stale;
  const label=this.result?.stale?'上次结果':clean?'无异常':c?.state==='completed_candidates'?'有待复核线索':c?.label||'历史结果';
  const conclusion=this.result?.stale?'这是上次初筛结果，请重新初筛。':clean?'初筛完毕，无异常（建议人工复审）':c?.state==='completed_candidates'?`发现待复核线索 ${c.candidate_count} 组，建议人工复审。`:c?.state==='needs_input'?'材料不足，暂不能判断是否异常。':c?.state==='failed'?'初筛失败，暂不能判断是否异常。':'初筛尚未完整完成，暂不能判断是否异常。';
  const comparison=(parties||[]).map((p:any,i:number)=>`<div class="comparison-party"><span class="comparison-side">${parties.length===2?'材料'+(i===0?'一':'二'):'核查材料'}</span><div><strong>${this.esc(p.bidder||'主体未确认')}</strong><div class="text-secondary">${this.esc(p.file_name||'材料未确认')}</div></div></div>`).join('');
  return `<article class="evidence result-group" data-group-key="${this.esc(key)}"><div class="result-group-heading"><strong>${this.esc(g.tool==='compare_documents'?'投标文件文本比对':toolNames[g.tool]||'核查结果')}</strong><span class="badge ${clean?'bg-green-lt':c?.state==='failed'?'bg-red-lt':'bg-yellow-lt'}">${this.esc(label)}</span></div>${comparison?`<div class="comparison-parties">${comparison}</div>`:''}<p class="screen-conclusion ${clean?'text-success':''}">${this.esc(conclusion)}</p><details class="mt-2" data-open-key="${this.esc(key)}" ${this.opened.has(key)?'open':''}><summary>查看核查详情</summary><div class="mt-3">${g.tool==='compare_documents'?'<p class="text-secondary">比较上述两份投标材料的正文，并使用招标模板解释共同内容。</p>':''}${resultContract(g,this.esc)}${(g.warnings||[]).map((w:string)=>`<p class="text-secondary">${this.esc(w)}</p>`).join('')}${detail}</div></details>${this.sources(g.evidence_ids||[],key+':sources',g.evidence_summaries)}</article>`;

 }
 private business(a:any){
  const issues=a.issues.filter((i:any)=>i.investigation_status!=='explained');const p=this.page('issues',issues.length);
  const status=this.result?.stale?'历史版本，请重新初筛':a.issue_count?`发现需重点核查问题 ${a.issue_count} 项`:a.status==='partial'?'规则初筛未完整完成，请查看具体缺口':'规则初筛完成，未发现明确异常（建议人工复审）。';
  return `<section class="mb-3" data-business-assessment><h3>${this.esc(status)}</h3>${a.status==='partial'?'<p class="text-warning">规则初筛未完整完成，请查看具体缺口。</p>':''}<p class="text-secondary">适用制度：${this.esc(({engineering:'工程招投标',government_goods_services:'政府采购货物和服务',unknown:'待确认，仅输出材料事实',conflict:'来源冲突，待确认'} as Record<string,string>)[a.procurement_context?.regime]||'待确认')}；方式：${this.esc(a.procurement_context?.method==='unknown'?'待确认':a.procurement_context?.method||'待确认')}</p><p>Agent 深度调查：${this.esc(a.investigation_status==='not_started'?'尚未执行':a.investigation_status)}；待调查观察 ${a.observations.filter((o:any)=>o.status==='needs_investigation').length} 项。</p>${issues.slice(p*10,(p+1)*10).map((i:any)=>`<article class="evidence"><strong>${this.esc(i.title)}</strong><p>涉及：${this.esc(i.subjects.join('、'))}；标段 ${this.esc(i.lot_id||'见调查比较范围')}</p><p>${this.esc(i.reason)}</p>${this.sources(i.evidence_ids,'issue:'+i.id)}</article>`).join('')}${pager(p,issues.length,10,'issues',this.esc)}${a.gaps.filter((g:any)=>!g.optional).map((g:any)=>`<p class="text-warning">${this.esc(toolNames[g.tool]||g.tool)}：${this.esc(g.reason.join('；'))}</p>`).join('')}<details><summary>检查范围与未评估项</summary>${a.checks.map((c:any)=>`<p>${this.esc(toolNames[c.tool]||c.tool)}：${this.esc(({completed:'已完成',partial:'部分完成',not_evaluated:'未评估',needs_materials:'缺少材料',failed:'执行失败',not_executed:'尚未执行'} as Record<string,string>)[c.state]||c.state)}；${this.esc((c.reasons||[]).join('；'))}</p>`).join('')}</details></section>`;
 }
 html(result:any,files:any[],job?:any){
  this.result=result;this.files=files;this.job=job;
  if(!result)return `<section class="card screen-workbench" data-screen-root><div class="card-body"><h3>${this.esc(job?.contract?.label||'尚未执行初筛')}</h3><p>候选数量未确定。${job?'请查看任务进度；只有完成的可核验结果才会发布。':'请确认材料标注后开始规则初筛。'}</p></div></section>`;
  const groups=result.results||[],filtered=groups.filter((g:any)=>!this.filter||g.tool===this.filter);this.groupPage=Math.max(0,Math.min(this.groupPage,Math.ceil(filtered.length/6)-1));
  return `<section class="card screen-workbench" data-screen-root><div class="card-header"><h3 class="card-title">规则初筛结果</h3><span class="text-secondary ms-2">材料版本 ${this.esc(result.material_revision)}</span></div><div class="card-body">${result.stale?'<div class="alert alert-warning" data-rerun-notice>当前保留上次结果，请重新初筛；执行期间请等待新结果发布。<button type="button" class="btn btn-sm btn-primary ms-2" data-screen-rerun>重新初筛</button></div>':''}${result.assessment?this.business(result.assessment):'<p class="text-warning">历史业务契约：此快照只有原始计算结果，请重新规则初筛后查看重点问题。</p>'}<details data-open-key="raw-records" ${!result.assessment||this.opened.has('raw-records')?'open':''}><summary>原始观察与计算检查记录</summary><p class="text-secondary">${this.esc(result.notice||'结果是待人工核查线索，不构成串通认定')}</p>${(result.warnings||[]).map((w:string)=>`<p class="text-warning">${this.esc(w)}</p>`).join('')}${result.snapshot_key?`<button type="button" class="btn btn-outline-primary mb-3" data-content-snapshot="${this.esc(result.snapshot_key)}">浏览重复内容与全部位置</button>`:'<p class="text-warning">历史契约结果：原始快照保留，覆盖语义未按新版本回填。</p>'}<div class="result-toolbar"><label>筛选工具 <select class="form-select" data-group-filter><option value="">全部工具</option>${Array.from(new Set<string>(groups.map((g:any)=>g.tool))).map(t=>`<option value="${this.esc(t)}" ${this.filter===t?'selected':''}>${this.esc(toolNames[t]||'其他核查')}</option>`).join('')}</select></label>${pager(this.groupPage,filtered.length,6,'groups',this.esc)}</div>${filtered.slice(this.groupPage*6,(this.groupPage+1)*6).map((g:any)=>this.group(g)).join('')||'<p>当前筛选没有结果组。</p>'}</details></div></section>`;
 }
 capture(element?:Element|null){const group=element?.closest<HTMLElement>('[data-group-key]')||Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).sort((a,b)=>Math.abs(a.getBoundingClientRect().top)-Math.abs(b.getBoundingClientRect().top))[0];if(group)this.anchor={key:group.dataset.groupKey!,top:group.getBoundingClientRect().top}}
 restore(){if(!this.anchor)return;const a=this.anchor;requestAnimationFrame(()=>{const group=Array.from(document.querySelectorAll<HTMLElement>('[data-group-key]')).find(g=>g.dataset.groupKey===a.key);if(group)window.scrollBy(0,group.getBoundingClientRect().top-a.top)})}
 private redraw(){const root=document.querySelector('[data-screen-root]');if(root){root.outerHTML=this.html(this.result,this.files,this.job);this.bind();this.after()}}
 bind(){
  const root=document.querySelector<HTMLElement>('[data-screen-root]');if(!root)return;
  root.querySelectorAll<HTMLDetailsElement>('[data-open-key]').forEach(el=>el.ontoggle=()=>{const key=el.dataset.openKey!;if(el.open)this.opened.add(key);else this.opened.delete(key)});
  root.querySelector<HTMLSelectElement>('[data-group-filter]')?.addEventListener('change',e=>{this.opened.add('raw-records');this.filter=(e.target as HTMLSelectElement).value;this.groupPage=0;this.redraw()});
  root.onclick=e=>{
   const button=(e.target as Element).closest<HTMLElement>('button');if(!button)return;
   if(button.dataset.page){const key=button.dataset.page;this.capture(button);if(key==='groups')this.groupPage=Number(button.dataset.to);else this.pages[key]=Number(button.dataset.to);this.redraw();if(key==='groups')document.querySelector('[data-group-filter]')?.scrollIntoView({block:'start'});else this.restore()}
   if(button.dataset.evidence&&!button.onclick)this.evidence(button.dataset.evidence);
   if(button.dataset.screenRole){this.capture(button);this.annotate(button.dataset.screenRole)}
   if(button.hasAttribute('data-screen-rerun')){this.capture(button);this.rerun()}
  };
 }
}
