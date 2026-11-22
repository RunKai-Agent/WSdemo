type Api = (path:string, options?:RequestInit)=>Promise<any>;
export class ScreenJobs {
 job:any=null;
 private generation=0;private loadedResult='';
 private timer:ReturnType<typeof setTimeout>|null=null;
 private caseId='';
 constructor(private api:Api, private changed:()=>void,private finished:(result:any)=>Promise<void>,private failed:(message:string)=>void){}
 active(){return this.job && (['queued','running'].includes(this.job.status)||this.job.material_check?.pending)}
 private clear(){if(this.timer)clearTimeout(this.timer);this.timer=null}
 dispose(){++this.generation;this.clear();this.job=null}
 async restore(caseId:string,notify=true,signal?:AbortSignal){const generation=++this.generation;this.clear();this.caseId=caseId;this.job=null;const job=await this.api(`/api/cases/${caseId}/screen/jobs/latest`,{signal});if(generation!==this.generation)return;this.job=job;if(notify)this.changed();if(this.active())this.schedule(generation)}
 async start(caseId:string){
  if(this.caseId===caseId&&this.active())return;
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
   this.job=job;this.changed();
   if(job.result_available&&this.loadedResult!==`${id}:${job.material_check?.status||''}`){const value=await this.api(`/api/cases/${caseId}/screen/workbench`);if(generation!==this.generation)return;if(value.result)await this.finished(value.result);this.loadedResult=`${id}:${job.material_check?.status||''}`}
   this.changed();if(this.active())this.schedule(generation);
  }catch(error){if(generation===this.generation){this.failed(String(error));this.schedule(generation)}}
 }
 html(){
  const j=this.job;if(!j)return '';
  const labels:Record<string,string>={queued:'初筛排队中',running:'初筛进行中',cancelled:'初筛已取消',paused:'初筛已暂停',failed:'初筛未完成',completed:'初筛已完成'};
  const base=100*j.completed_batches/Math.max(1,j.total_batches);
  const progress=Math.round(this.active()?j.material_check?.pending?80+Math.min(19,(j.material_check.progress||0)*.2):Math.min(79,base*.8):base);
  const resumable=['cancelled','paused','failed'].includes(j.status)&&!j.stale;
  return `<div class="card mb-3" id="screen-job-status" role="status"><div class="card-body"><h3 class="card-title mb-3">任务记录</h3><div class="d-flex justify-content-between align-items-center"><strong>${j.material_check?.pending?'初筛正在检查材料':j.material_check?.incomplete?'初筛部分检查未完成':labels[j.status]||'初筛任务'}</strong><span>${j.completed_batches} / ${j.total_batches||'待规划'} 批次</span></div>${j.status==='completed'?`<p class="mt-2 mb-0">${j.material_check?.pending?({index:'正在整理材料及证据位置。',semantic:'正在检查文字语义对应，完成后继续检查图件和异常字段。',visual:'正在检查图件对应。',special:'正在检查共同异常字段。',judgment:'正在汇总风险判断。'} as Record<string,string>)[j.material_check.phase]||'正在完成材料检查，请稍候。':j.material_check?.incomplete?'已保留有效结果，请重新初筛以重试未完成部分。':'全部批次已处理'}</p>`:`<p class="mt-2 mb-0">${j.queue_reason||(j.status==='running'&&j.total_batches>0&&j.completed_batches>=j.total_batches?'规则批次已处理，正在整理并保存结果。':j.contract?.label)||'处理状态待确认'}</p>`}<div class="progress mt-2" role="progressbar" aria-label="初筛进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><div class="progress-bar ${this.active()?'progress-bar-striped progress-bar-animated':''}" style="width:${progress}%"></div></div><div class="mt-2 text-secondary">${j.stale?'材料或规则已变化，请重新初筛。':this.active()?'已完成批次会保存，可离开页面后继续查看。':resumable?'已完成批次已保存，可继续执行。':j.status==='failed'?'任务未完成，请重新初筛。':''}</div>${this.active()&&j.id?'<button class="btn btn-sm btn-outline-secondary mt-2" id="screen-job-cancel">取消初筛</button>':''}${resumable?'<button class="btn btn-sm btn-outline-primary mt-2" id="screen-job-resume">继续初筛</button>':''}</div></div>`;
 }
 bind(){
  for(const button of Array.from(document.querySelectorAll<HTMLButtonElement>('#run-screen,[data-screen-rerun],[data-person-rerun]'))){button.disabled=Boolean(this.active());button.textContent=this.active()?(this.job?.material_check?.pending?'材料检查中…':this.job?.status==='queued'?'等待处理…':'初筛进行中…'):this.job?'重新初筛':'规则初筛'}
  const notice=document.querySelector('[data-rerun-notice]');if(notice?.firstChild&&this.active())notice.firstChild.textContent='当前任务尚未完成，暂时显示上次结果；完成后会自动更新。';
  const state=document.querySelector('[data-execution-state]');if(state&&this.active())state.textContent=this.job?.material_check?.pending?'规则初筛正在检查材料':this.job?.status==='queued'?'规则初筛等待处理':'规则初筛进行中';
  document.querySelector('#screen-job-cancel')?.addEventListener('click',()=>void this.action('cancel'));
  document.querySelector('#screen-job-resume')?.addEventListener('click',()=>void this.action('resume'));
 }
 private async action(action:'cancel'|'resume'){
  if(!this.job)return;
  const generation=++this.generation;this.clear();
  try{const job=await this.api(`/api/cases/${this.caseId}/screen/jobs/${this.job.id}/${action}`,{method:'POST'});if(generation!==this.generation)return;this.job=job;this.changed();if(this.active())this.schedule(generation);else this.clear()}catch(error){this.failed(String(error))}
 }
}
