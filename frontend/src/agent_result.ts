type Escape=(v:unknown)=>string;
export function agentProgress(run:any,esc:Escape):string{
 if(!run||run.status==='none')return '<p class="text-secondary">尚未开始深度调查。</p>';
 const b=run.business||run.final?.user_result;const progress=run.progress||{};
 const resumable=['waiting_input','recoverable','failed','cancelled','partial'].includes(run.status)||run.stale;
 return `<span class="badge bg-blue-lt">${esc(run.cancel_requested&&['queued','running'].includes(run.status)?'正在取消深度调查':run.stale&&!['recoverable','cancelled'].includes(run.status)?'上次材料或规则版本的深度调查记录':b?.label||'状态暂不可用')}</span>${progress.total?`<p class="mt-3">已完成 ${esc(progress.completed)} / ${esc(progress.total)} 项</p>`:''}${b?.notice?`<p class="text-secondary mt-3">${esc(b.notice)}</p>`:''}${resumable?`<button class="btn btn-sm btn-outline-primary mt-2" id="agent-resume">${b?.can_continue?'继续未完成深度调查':run.stale?'依据当前材料重新深度调查':'继续深度调查'}</button>`:''}${['queued','running','waiting_input','recoverable'].includes(run.status)?'<button class="btn btn-sm btn-outline-secondary mt-2 ms-1" id="agent-cancel">取消深度调查</button>':''}`;
}
export function agentConclusion(b:any,esc:Escape):string{
 if(!b)return '';
 const group=(title:string,items:any[])=>items.length?`<section class="mt-3"><h4 class="h3">${title}</h4>${items.map(h=>`<div class="evidence"><strong>${esc(h.subject)}</strong><p>${esc(h.conclusion)}</p>${h.remaining?.length?`<ul>${h.remaining.map((q:string)=>`<li>${esc(q)}</li>`).join('')}</ul>`:''}${(h.sources||[]).map((ref:string)=>`<button class="btn btn-sm btn-outline-primary me-1 mt-2" data-evidence="${esc(ref)}">查看依据原文</button>`).join('')}</div>`).join('')}</section>`:'';
 const items=b.items||[];
 return `<div class="card"><div class="card-header"><h3 class="card-title">调查结论</h3></div><div class="card-body"><p class="fw-bold">${esc(b.summary)}</p>${b.notice?`<p class="text-warning">${esc(b.notice)}</p>`:''}${group('需要补充或继续核实的事项',items.filter((x:any)=>['needs_materials','pending','incomplete'].includes(x.status)))}${b.missing?.length?`<button class="btn btn-outline-primary mt-2" data-agent-materials>前往材料管理补充或核对</button>`:''}${group('有依据的深度调查结果',items.filter((x:any)=>x.status==='supported'))}${group('已有合理解释的事项',items.filter((x:any)=>x.status==='explained'))}${group('历史深度调查记录',items.filter((x:any)=>x.status==='superseded'))}<details class="mt-3"><summary>检查范围与说明</summary><p class="mt-2">结果对应材料版本 ${esc(b.scope?.material_revision)}。${b.scope?.groups?`规则检查共 ${esc(b.scope.groups)} 组，其中 ${esc(b.scope.complete_groups)} 组已形成有效结果。`:''}</p><p>${esc(b.scope?.notice)}</p></details></div></div>`;
}
