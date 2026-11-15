type Api = (path:string, options?:RequestInit)=>Promise<any>;
export class ScreenJobs {
 job:any=null;
 private generation=0;
 private timer:ReturnType<typeof setTimeout>|null=null;
 private caseId='';
 constructor(private api:Api, private changed:()=>void,private finished:(result:any)=>Promise<void>,private failed:(message:string)=>void){}
 private active(){return this.job && ['queued','running'].includes(this.job.status)}
 private clear(){if(this.timer)clearTimeout(this.timer);this.timer=null}
 dispose(){++this.generation;this.clear();this.caseId='';this.job=null}
 async restore(caseId:string,notify=true){const generation=++this.generation;this.clear();this.caseId=caseId;this.job=null;const job=await this.api(`/api/cases/${caseId}/screen/jobs/latest`);if(generation!==this.generation)return;this.job=job;if(notify)this.changed();if(this.active())this.schedule(generation)}
 async start(caseId:string){
  const generation=++this.generation;this.clear();this.caseId=caseId;
  this.job={status:'queued',completed_batches:0,total_batches:0,contract:{state:'not_executed',label:'尚未执行',candidate_count:null}};this.changed();
  try{const job=await this.api(`/api/cases/${caseId}/screen/jobs`,{method:'POST'});if(generation!==this.generation)return;this.job=job;this.changed();this.schedule(generation)}
  catch(error){if(generation===this.generation){this.job={...this.job,status:'failed',stale:true,contract:{label:'计算失败',candidate_count:null}};this.changed()}throw error}
 }

 private schedule(generation:number){this.clear();this.timer=setTimeout(()=>void this.poll(generation),350)}
 private async poll(generation:number){
  if(generation!==this.generation||!this.job)return;
  const id=this.job.id,caseId=this.caseId;
  try{
   const job=await this.api(`/api/cases/${caseId}/screen/jobs/${id}`);
   if(generation!==this.generation)return;
   this.job=job;
   if(job.result_available){const result=await this.api(`/api/cases/${caseId}/screen/jobs/${id}/result`);if(generation!==this.generation)return;await this.finished(result)}
   this.changed();if(this.active())this.schedule(generation);
  }catch(error){if(generation===this.generation){this.failed(String(error));this.schedule(generation)}}
 }
 html(){
  const j=this.job;if(!j)return '';
  const labels:Record<string,string>={queued:'检查排队中',running:'检查进行中',cancelled:'检查已取消',paused:'检查已暂停',failed:'检查未完成',completed:'检查已完成'};
  const progress=Math.round(100*j.completed_batches/Math.max(1,j.total_batches));
  const resumable=['cancelled','paused','failed'].includes(j.status)&&!j.stale;
  return `<div class="card mb-3" id="screen-job-status" role="status"><div class="card-body"><h3 class="card-title mb-3">当前任务</h3><div class="d-flex justify-content-between align-items-center"><strong>${labels[j.status]||'检查任务'}</strong><span>${j.completed_batches} / ${j.total_batches||'待规划'} 批次</span></div>${j.status==='completed'?'':`<p class="mt-2 mb-0">${j.contract?.label?.replace(/初筛/g,'检查')||'处理状态待确认'}</p>`}<div class="progress mt-2" role="progressbar" aria-label="检查进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><div class="progress-bar" style="width:${progress}%"></div></div><div class="mt-2 text-secondary">${j.stale?'材料或规则已变化，请重新检查。':this.active()?'已完成批次会保存，可离开页面后继续查看。':resumable?'已完成批次已保存，可继续执行。':j.status==='failed'?'任务未完成，请重新检查。':''}</div>${this.active()&&j.id?'<button class="btn btn-sm btn-outline-secondary mt-2" id="screen-job-cancel">取消检查</button>':''}${resumable?'<button class="btn btn-sm btn-outline-primary mt-2" id="screen-job-resume">继续检查</button>':''}</div></div>`;
 }
 bind(){
  const button=document.querySelector<HTMLButtonElement>('#run-screen');if(button){button.disabled=Boolean(this.active());button.textContent=this.active()?'检查进行中…':this.job?'重新检查':'开始检查'}
  document.querySelector('#screen-job-cancel')?.addEventListener('click',()=>void this.action('cancel'));
  document.querySelector('#screen-job-resume')?.addEventListener('click',()=>void this.action('resume'));
 }
 private async action(action:'cancel'|'resume'){
  if(!this.job)return;
  const generation=++this.generation;this.clear();
  try{const job=await this.api(`/api/cases/${this.caseId}/screen/jobs/${this.job.id}/${action}`,{method:'POST'});if(generation!==this.generation)return;this.job=job;this.changed();if(this.active())this.schedule(generation);else this.clear()}catch(error){this.failed(String(error))}
 }
}
