type Escape=(v:unknown)=>string;
export function agentAction(run:any):{label:string,disabled:boolean,resume:boolean}{
 const i=run?.investigation,status=i?.status||run?.status;
 if(!run||status==='none')return {label:'开始深度调查',disabled:false,resume:false};
 if(i?.action==='adjust')return {label:'调整疑点后重新调查',disabled:false,resume:false};
 if(['queued','running'].includes(status))return {label:'深度调查中…',disabled:true,resume:false};
 if(status==='completed'&&!i?.needs_recovery)return {label:i?.stale?'按当前材料重新深度调查':'重新深度调查',disabled:false,resume:false};
 return {label:status==='waiting_input'?'补充材料后继续调查':'继续深度调查',disabled:false,resume:true};
}
export function agentProgress(run:any,esc:Escape):string{
 const i=run?.investigation;
 if(!i||!i.run_id)return '<p class="text-secondary">尚未开始深度调查。</p>';
 const p=i.progress||{},active=i.active,determinate=p.mode==='determinate',percent=p.percent??(p.total?Math.round(p.completed*100/p.total):0);
 return `<div class="investigation-progress" role="status" aria-live="polite"><span class="badge bg-blue-lt">${esc(i.label)}</span>${active?`<p class="mt-3 d-flex align-items-center gap-2"><span class="spinner-border spinner-border-sm" aria-hidden="true"></span>${esc(i.label)}，请稍候。</p>`:''}${p.total?`<p class="mt-3">已完成 ${esc(p.completed)} / ${esc(p.total)} 项</p>`:''}${active||p.total?`<div class="progress mt-3" role="progressbar" aria-label="疑点处理进度" ${determinate?`aria-valuenow="${esc(percent)}" aria-valuemin="0" aria-valuemax="100"`:`aria-valuetext="${esc(i.label)}"`}><div class="progress-bar ${active&&!determinate?'investigation-indeterminate':''}" style="width:${active&&!determinate?'40':percent}%"></div></div>`:''}${i.notice?`<p class="text-secondary mt-3">${esc(i.notice)}</p>`:''}${active&&run.connectionIssue?'<p class="text-warning mt-3">连接暂时中断，正在重新获取调查状态。</p>':''}${['queued','running','waiting_input','recoverable'].includes(i.status)?'<button class="btn btn-sm btn-outline-secondary mt-3" id="agent-cancel">取消深度调查</button>':''}</div>`;
}
