let current=null,data=null;
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(url,opt){const r=await fetch(url,opt);if(!r.ok){const x=await r.json();throw Error(x.detail||'请求失败')}return r.json()}
function status(text,error=false){const box=$('#diagnostic-status');box.hidden=!text;box.textContent=text;box.classList.toggle('error',error);box.setAttribute('role',error?'alert':'status')}
async function list(){
 const x=await api('/api/cases');$('#count').textContent=x.length+' 个';
 $('#cases').innerHTML=x.map(c=>`<button type="button" class="item ${current===c.id?'selected':''}" aria-pressed="${current===c.id}" data-id="${esc(c.id)}"><b>${esc(c.name)}</b><small>项目编号 ${esc(c.id)}</small></button>`).join('')||'<div class="item"><small>暂无项目</small></div>';
 document.querySelectorAll('[data-id]').forEach(e=>e.onclick=()=>openCase(e.dataset.id).catch(e=>status(e.message,true)))
}
async function openCase(id){
 const next=await api('/api/cases/'+encodeURIComponent(id));current=id;data=next;
 $('#empty').hidden=true;$('#content').hidden=false;$('#name').textContent=data.case.name;
 $('#model').textContent=data.model_ready?'模型已配置，发现线索后将执行 Agent 研判。':'未配置模型：可运行确定性文本初筛，Agent 研判不可用。';
 $('#filecount').textContent=data.files.length;
 $('#filelist').innerHTML=data.files.map(f=>`<div class="file">▤　${esc(f.name)}<small>SHA-256 ${esc(f.sha.slice(0,16))}…</small></div>`).join('')||'<p>暂无材料</p>';
 $('#findingcount').textContent=data.findings.length;
 $('#findings').innerHTML=data.findings.map((f,i)=>`<button type="button" class="finding" data-index="${i}"><span class="tag">${esc(f.status)}</span><b>${esc(f.title)}</b><small>${esc(f.detail)}</small></button>`).join('')||'<p>暂无线索，请导入材料并运行调查。</p>';
 document.querySelectorAll('[data-index]').forEach(e=>e.onclick=()=>detail(+e.dataset.index));
 const run=data.runs[0];$('#trace').innerHTML=run?`<p>${esc(run.status)}</p>`+run.trace.map(t=>`<div class="event"><b>${esc(t.step)}</b><small>${esc(t.detail)}</small></div>`).join(''):'<p>调查执行后将在此显示真实记录。</p>';
 await list()
}
function detail(i){
 const f=data.findings[i];
 $('#detailbody').innerHTML=`<h2 id="detail-heading">${esc(f.title)}</h2><p>${esc(f.detail)}</p>${f.evidence.map(e=>`<div class="evidence"><b>${esc(e.name)} · ${esc(e.location)}</b><br>${esc(e.excerpt)}<br><a target="_blank" rel="noopener" href="/api/files/${encodeURIComponent(e.file_id)}#page=${(e.location.match(/\d+/)||['1'])[0]}">查看原文件 ↗</a></div>`).join('')}<p>相似片段可能来自招标模板、标准规范或公共资料，请人工核实。</p><p id="review-error" role="alert" hidden></p><div class="review"><button type="button" data-review="已确认">确认线索</button><button type="button" class="secondary" data-review="已排除">排除线索</button></div>`;
 $('#detail').setAttribute('aria-labelledby','detail-heading');
 document.querySelectorAll('[data-review]').forEach(button=>button.onclick=async()=>{
  button.disabled=true;
  try{await api('/api/findings/'+encodeURIComponent(f.id),{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:button.dataset.review})});$('#detail').close();status('复核意见已保存');await openCase(current)}
  catch(e){$('#review-error').hidden=false;$('#review-error').textContent=e.message;button.disabled=false}
 });
 $('#detail').showModal()
}
$('#close-detail').onclick=()=>$('#detail').close();
$('#create').onclick=()=>{$('#create-form').reset();$('#create-error').hidden=true;$('#create-dialog').showModal()};
$('#cancel-create').onclick=()=>$('#create-dialog').close();
$('#create-form').onsubmit=async event=>{
 event.preventDefault();const name=$('#project-name').value.trim();if(!name){$('#project-name').setCustomValidity('请输入项目名称');$('#project-name').reportValidity();return}
 const button=event.submitter;button.disabled=true;
 try{const c=await api('/api/cases',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});$('#create-dialog').close();status('项目已创建');await openCase(c.id)}
 catch(e){$('#create-error').hidden=false;$('#create-error').textContent=e.message}
 finally{button.disabled=false}
};
$('#project-name').oninput=()=>$('#project-name').setCustomValidity('');
$('#files').onchange=async event=>{
 const form=new FormData();for(const f of event.target.files)form.append('files',f);
 status('正在导入材料…');
 try{const r=await api('/api/cases/'+encodeURIComponent(current)+'/files',{method:'POST',body:form});status(r.map(x=>x.name+'：'+(x.error||x.warning||'导入成功')).join('\n'),r.some(x=>x.error));await openCase(current)}
 catch(e){status(e.message,true)}event.target.value=''
};
$('#run').onclick=async()=>{
 const button=$('#run');button.disabled=true;button.textContent='调查中…';status('调查正在执行…');
 try{const r=await api('/api/cases/'+encodeURIComponent(current)+'/run',{method:'POST'});status(r.status+'，发现 '+r.count+' 条线索');await openCase(current)}
 catch(e){status(e.message,true)}finally{button.disabled=false;button.textContent='开始调查'}
};
list().catch(e=>status(e.message,true));
