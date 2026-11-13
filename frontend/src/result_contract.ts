type Api=(path:string,options?:RequestInit)=>Promise<any>;
type Escape=(value:unknown)=>string;
export function resultContract(group:any,esc:Escape){
 const c=group.contract;
 if(c?.version!=='s9-result-v4')return '<p class="text-warning">历史结果：覆盖与计数语义未声明，请按新契约重新初筛。</p>';
 const parties=(c.parties||[]).map((p:any)=>`${esc(p.file_name||'材料未知')} · ${esc(p.bidder||'主体未确认')} · 标段 ${esc(p.lot_label||p.lot_id||'未确认')}`).join(' ↔ ');
 const scanned=c.coverage?.scanned_characters;
 return `<div class="mt-2"><strong>${esc(c.label)}</strong> · ${c.candidate_count===null?'候选数量未确定':`候选代表线索 ${esc(c.candidate_count)} 组`}</div>${parties?`<div class="text-secondary">${parties}</div>`:''}<div class="text-secondary small">材料版本 ${esc(c.material_revision)} · 已处理 ${esc(c.progress?.processed_batches??'未知')} / ${esc(c.progress?.total_batches??'未知')} 批次${scanned?' · 扫描字符 '+Object.entries(scanned).map(([side,n])=>`${side==='a'?'甲方':'乙方'} ${esc(n??'未知')}`).join('，'):''}${c.coverage?.exact_catalogs_verified!=null?' · 核验内容目录 '+esc(c.coverage.exact_catalogs_verified):''}</div>${Object.values(c.coverage?.uncovered_boundaries||{}).some((v:any)=>v.length)?'<div class="text-warning small">存在未跨越的页、表格或未知阅读顺序边界；完整范围保存在快照中。</div>':''}`;
}
export class ContentBrowser {
 private dialog:HTMLDialogElement|null=null;
 private key='';private caseId='';private group:any=null;
 private groupCursors=[''];private groupPage=0;private occurrenceCursors=[''];private occurrencePage=0;
 constructor(private api:Api,private esc:Escape,private evidence:(id:string)=>void,private reviewed?:()=>Promise<void>){}
 bind(caseId:string){document.querySelectorAll<HTMLElement>('[data-content-snapshot]').forEach(button=>button.onclick=()=>{this.caseId=caseId;this.key=button.dataset.contentSnapshot!;this.groupCursors=[''];this.groupPage=0;void this.groups()})}
 private shell(){
  if(!this.dialog){this.dialog=document.createElement('dialog');this.dialog.className='app-dialog content-dialog';this.dialog.style.width='min(1100px,95vw)';document.body.append(this.dialog)}
  if(!this.dialog.open)this.dialog.showModal();
  this.dialog.innerHTML='<div class="d-flex justify-content-between align-items-center"><h3>重复内容与全部位置</h3><button class="btn btn-sm" data-content-close>关闭</button></div><div data-content-body class="mt-3">加载中…</div>';
  this.dialog.querySelector<HTMLElement>('[data-content-close]')!.onclick=()=>this.dialog!.close();
 }
 private path(){return `/api/cases/${this.caseId}/screen/snapshots/${this.key}`}
 private async groups(){
  this.shell();const body=this.dialog!.querySelector<HTMLElement>('[data-content-body]')!;
  try{
   const page=await this.api(`${this.path()}/groups?limit=20&cursor=${encodeURIComponent(this.groupCursors[this.groupPage])}`);
   body.innerHTML=`<p class="text-secondary">材料版本 ${this.esc(page.material_revision)} · 第 ${this.groupPage+1} 页 · 本页 ${page.count} 个内容组${page.stale?' · 历史快照，当前材料或规则已变化':''}。相同正文跨文件合并；位置按原文逐处列出。</p>${page.items.map((g:any,i:number)=>`<div class="card mb-2"><div class="card-body"><strong>内容组 ${this.groupPage*20+i+1} · ${g.length} 字符</strong><p class="text-break mt-2">${this.esc(g.preview)}${g.preview_truncated?'…（代表预览）':''}</p><p class="text-secondary">${g.documents.map((d:any)=>this.esc(d.file_name||'原件')+' · '+this.esc(d.bidder||'主体未确认')+' · 标段 '+this.esc(d.lot_label||d.lot_id||'未确认')).join('；')}</p><button class="btn btn-sm btn-outline-primary" data-content-group="${i}">查看全部出现位置</button></div></div>`).join('')||'<p>本快照没有可展示的非模板重复内容组。</p>'}<div class="d-flex gap-2"><button class="btn btn-sm" data-content-prev ${this.groupPage?'':'disabled'}>上一页</button><button class="btn btn-sm" data-content-next ${page.next_cursor?'':'disabled'}>下一页</button></div>`;
   body.querySelectorAll<HTMLElement>('[data-content-group]').forEach(button=>button.onclick=()=>{this.group=page.items[Number(button.dataset.contentGroup)];this.occurrenceCursors=[''];this.occurrencePage=0;void this.occurrences()});
   body.querySelector<HTMLElement>('[data-content-prev]')!.onclick=()=>{if(this.groupPage){this.groupPage--;void this.groups()}};
   body.querySelector<HTMLElement>('[data-content-next]')!.onclick=()=>{if(page.next_cursor){this.groupCursors[++this.groupPage]=page.next_cursor;void this.groups()}};
  }catch(e){body.textContent=String(e)}
 }
 private async occurrences(){
  this.shell();const body=this.dialog!.querySelector<HTMLElement>('[data-content-body]')!;
  try{
   const page=await this.api(`${this.path()}/groups/${this.group.id}/occurrences?limit=20&reference=${encodeURIComponent(this.group.reference)}&cursor=${encodeURIComponent(this.occurrenceCursors[this.occurrencePage])}`);
   body.innerHTML=`<button class="btn btn-sm mb-2" data-content-back>返回内容组</button><p class="text-break">${this.esc(page.preview)}${page.length>200?'…':''}</p><form data-content-review class="mb-3"><label>复核此内容组 <select class="form-select" name="decision"><option value="needs_more">需要补充</option><option value="confirmed">确认线索</option><option value="excluded">排除线索</option></select></label><input class="form-control mt-2" name="note" maxlength="2000" placeholder="复核说明"><button class="btn btn-sm btn-primary mt-2" ${page.stale?'disabled':''}>保存复核</button><span data-content-review-message class="ms-2"></span></form><p>第 ${this.occurrencePage+1} 页 · 本页 ${page.count} 处${page.complete?' · 已到末页':' · 还有后续位置'}${page.stale?' · 历史快照':''}</p>${page.items.map((item:any,i:number)=>{const refs=new Map<string,any>();for(const s of item.sources){const old=refs.get(s.source);if(old){old.start=Math.min(old.start,s.start);old.end=Math.max(old.end,s.end)}else refs.set(s.source,{...s})}return `<div class="card mb-2"><div class="card-body"><strong>位置 ${this.occurrencePage*20+i+1}</strong><div class="text-secondary">${item.documents.map((d:any)=>this.esc(d.file_name||'原件')+' · '+this.esc(d.bidder||'主体未确认')+' · 标段 '+this.esc(d.lot_label||d.lot_id||'未确认')).join('；')}</div>${Array.from(refs.values()).map((s:any)=>`<button class="btn btn-sm btn-link" data-content-evidence="${this.esc(s.source)}">${s.location.page?'第'+s.location.page+'页':s.location.line?'第'+s.location.line+'行':'原文'} · 字符 ${s.start}–${s.end} · 查看来源</button>`).join('')}</div></div>`}).join('')}<div class="d-flex gap-2"><button class="btn btn-sm" data-occurrence-prev ${this.occurrencePage?'':'disabled'}>上一页</button><button class="btn btn-sm" data-occurrence-next ${page.next_cursor?'':'disabled'}>下一页</button></div>`;
   body.querySelector<HTMLFormElement>('[data-content-review]')!.onsubmit=event=>{event.preventDefault();const form=event.currentTarget as HTMLFormElement;const values=new FormData(form);void this.api(`${this.path()}/groups/${this.group.id}/reviews?reference=${encodeURIComponent(this.group.reference)}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({decision:values.get('decision'),note:values.get('note')})}).then(async()=>{body.querySelector('[data-content-review-message]')!.textContent='复核已保存';await this.reviewed?.()}).catch(error=>{body.querySelector('[data-content-review-message]')!.textContent=String(error)})};
   body.querySelector<HTMLElement>('[data-content-back]')!.onclick=()=>void this.groups();
   body.querySelectorAll<HTMLElement>('[data-content-evidence]').forEach(b=>b.onclick=()=>this.evidence(b.dataset.contentEvidence!));
   body.querySelector<HTMLElement>('[data-occurrence-prev]')!.onclick=()=>{if(this.occurrencePage){this.occurrencePage--;void this.occurrences()}};
   body.querySelector<HTMLElement>('[data-occurrence-next]')!.onclick=()=>{if(page.next_cursor){this.occurrenceCursors[++this.occurrencePage]=page.next_cursor;void this.occurrences()}};
  }catch(e){body.textContent=String(e)}
 }
}
