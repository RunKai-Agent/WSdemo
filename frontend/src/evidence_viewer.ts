import {readable} from './display_values';

type Api=(path:string, init?:RequestInit)=>Promise<any>;
export class EvidenceViewer {
 private dialog: HTMLDialogElement|null=null;
 private request: AbortController|null=null;
 private blob: string|null=null;
 constructor(private api:Api,private esc:(value:unknown)=>string,private identity:(id:string)=>void){}
 close(){
  this.release();
  if(this.dialog){this.dialog.close();this.dialog.remove();this.dialog=null}
 }
 private release(){
  this.request?.abort();this.request=null;
  if(this.blob){URL.revokeObjectURL(this.blob);this.blob=null}
 }
 async open(cid:string,ids:string[],matches:any[]=[]){
  this.close();
  const refs=[...new Set(ids.filter(Boolean))];
  if(!refs.length)return;
  const e=this.esc,dialog=document.createElement('dialog');
  dialog.className='evidence-viewer';
  dialog.setAttribute('aria-label','线索依据');
  dialog.style.cssText='width:min(860px,96vw);max-height:90vh;border:1px solid #d5dde4;border-radius:10px;padding:24px;overflow:auto';
  dialog.innerHTML='<div class="d-flex justify-content-between align-items-center mb-3"><h3 class="mb-0">线索依据</h3><button class="btn btn-sm btn-outline-secondary" data-close>关闭</button></div><div data-choices></div><div data-source role="status">正在读取来源列表…</div>';
  document.body.append(dialog);this.dialog=dialog;
  dialog.querySelector('[data-close]')!.addEventListener('click',()=>this.close());
  dialog.addEventListener('cancel',ev=>{ev.preventDefault();this.close()});
  dialog.showModal();
  const choices=dialog.querySelector<HTMLElement>('[data-choices]')!,source=dialog.querySelector<HTMLElement>('[data-source]')!;
  const labels=new Map<string,any>();
  const current=()=>this.dialog===dialog&&dialog.isConnected;
  const select=async(id:string)=>{
   this.release();
   const controller=new AbortController();this.request=controller;
   const valid=()=>current()&&!controller.signal.aborted;
   source.innerHTML='<p class="text-secondary">正在读取当前依据…</p>';
   try{
    const item=await this.api('/api/cases/'+encodeURIComponent(cid)+'/evidence/'+encodeURIComponent(id),{signal:controller.signal});
    if(!valid())return;
    const match=matches.find(v=>v.evidence_id===id&&Number.isInteger(v.start)&&Number.isInteger(v.end));
    const label=labels.get(id);
    const loc=item.source_location||{},position=loc.sheet?loc.sheet+' '+(loc.address||''):loc.page?'第 '+loc.page+' 页':loc.table_id?loc.table_id+' · 第 '+(loc.table_row??'')+' 行 / '+(loc.table_column??'')+' 列':loc.line?'第 '+loc.line+' 行':'文档内记录';
    const original=item.file_id?'<a class="btn btn-sm btn-outline-secondary" target="_blank" rel="noopener" href="/api/files/'+encodeURIComponent(item.file_id)+(loc.page?'#page='+encodeURIComponent(loc.page):'')+'">打开原件 ↗</a>':'';
    const typed=item.source_type==='declared_file_metadata'?'<div class="evidence"><p><strong>'+e(({author:'文件声明作者',last_modified_by:'最后修改人',creator:'创建工具',producer:'生成软件'} as Record<string,string>)[item.field]||item.field)+'</strong> · '+e(item.value)+'</p><p>来源：'+e(item.location)+'</p>'+(item.author_sources||[]).map((v:any)=>'<p>'+e(v.value)+' · '+e(v.location)+'</p>').join('')+'<small>声明属性需人工核对编制来源。</small></div>':item.source_type?readable(item.data||item,e,[]):'<div class="evidence" style="white-space:pre-wrap;overflow-wrap:anywhere">'+e(match?.value??(match?Array.from(String(item.excerpt||'')).slice(match.start,match.end).join(''):item.excerpt)??'')+'</div>';
    source.innerHTML='<h4 class="mt-3">'+e((label?.bidder_id?label.bidder_id+' · ':'')+(item.name||label?.name||'直接命中依据'))+'</h4><p class="text-secondary">'+e(position)+'</p>'+typed+'<div class="mt-3 d-flex flex-wrap gap-2">'+original+(!item.source_type&&!id.startsWith('material:')?'<button class="btn btn-sm btn-outline-secondary" data-identity>核对主体或人员</button>':'')+'</div><div data-preview class="mt-3"></div>';
    source.querySelector('[data-identity]')?.addEventListener('click',()=>{this.close();this.identity(id)});
    const parents=(item.parent_sources||[]).filter((ref:string)=>ref!==id);
    if(parents.length){
     const button=document.createElement('button');button.className='btn btn-sm btn-link';button.textContent='查看派生记录的原始依据';
     button.onclick=()=>void this.open(cid,parents);source.append(button);
    }
    if(item.context_sources?.length){
     const button=document.createElement('button');button.className='btn btn-sm btn-link';button.textContent='查看所属条款或表格上下文';button.onclick=()=>void this.open(cid,item.context_sources);source.append(button);
    }
    if(item.source_type||!item.file_id)return;
    const preview=source.querySelector<HTMLElement>('[data-preview]')!;
    if(!item.region_url&&!loc.bbox){preview.textContent='当前来源无法可靠精确框选，请核对摘录和原件位置。';return}
    preview.textContent='正在生成命中区域…';
    const url=item.region_url||'/api/cases/'+encodeURIComponent(cid)+'/evidence/'+encodeURIComponent(id)+'/preview'+(match?'?start='+match.start+'&end='+match.end:'');
    const response=await fetch(url,{signal:controller.signal});
    if(!valid())return;
    if(response.status===422){preview.textContent='当前来源无法可靠精确框选，请核对摘录和原件位置。';return}
    if(!response.ok)throw new Error('区域暂不可用');
    const image=await response.blob();if(!valid())return;
    this.blob=URL.createObjectURL(image);
    const img=document.createElement('img');img.alt='命中区域';img.src=this.blob;img.style.cssText='display:block;max-width:100%;height:auto;border:1px solid #b9c8d5';
    const frame=document.createElement('div');frame.style.cssText='max-height:50vh;overflow:auto;background:#f4f6f8;padding:12px';frame.append(img);
    const zoom=document.createElement('input');zoom.type='range';zoom.min='100';zoom.max='300';zoom.step='25';zoom.value='100';zoom.setAttribute('aria-label','命中区域缩放');zoom.oninput=()=>{img.style.maxWidth='none';img.style.width=(img.naturalWidth*Number(zoom.value)/100)+'px'};
    const caption=document.createElement('label');caption.className='d-flex align-items-center gap-2 mb-2';caption.textContent='局部缩放';caption.append(zoom);preview.replaceChildren(caption,frame);
   }catch(error){
    if(!valid())return;
    const target=source.querySelector('[data-preview]')||source;
    target.innerHTML='<p class="text-warning">此处依据暂时无法打开。</p><button class="btn btn-sm btn-outline-primary" data-retry>重试</button>';
    target.querySelector('[data-retry]')!.addEventListener('click',()=>void select(id));
   }
  };
  const load=async(page=0)=>{
   this.release();const controller=new AbortController();this.request=controller;
   source.textContent='正在读取当前来源列表…';
   try{
    const offset=page*100;
    const data=await this.api('/api/cases/'+encodeURIComponent(cid)+'/evidence-index',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:refs.slice(offset,offset+100)}),signal:controller.signal});
    if(!current()||controller.signal.aborted)return;
    const rows:any[]=data.sources;
    rows.forEach(row=>labels.set(row.id,row));
    const direct=rows.filter(row=>!['tender_template','supplement'].includes(row.role)||row.bidder_id);
    const counter=rows.filter(row=>!direct.includes(row));
    const ordered=[...direct,...counter];
    const option=(row:any,i:number)=>'<option value="'+e(row.id)+'">'+e((row.bidder_id?row.bidder_id+' · ':'')+row.name+(row.location.page?' · 第 '+row.location.page+' 页':row.location.address?' · '+row.location.address:'')+' · '+(i+1))+'</option>';
    choices.innerHTML='<label class="form-label" for="evidence-source-select">选择公司、材料及命中位置</label><select id="evidence-source-select" class="form-select">'+(direct.length?'<optgroup label="直接依据">'+direct.map(option).join('')+'</optgroup>':'')+(counter.length?'<optgroup label="模板或补充依据">'+counter.map((r,i)=>option(r,direct.length+i)).join('')+'</optgroup>':'')+'</select>';
    if(refs.length>100){
     const controls=document.createElement('div');controls.className='d-flex align-items-center gap-2 mt-2';
     controls.innerHTML='<button class="btn btn-sm btn-outline-secondary" data-prev '+(page===0?'disabled':'')+'>上一批</button><span class="text-secondary">来源 '+(offset+1)+'–'+Math.min(offset+100,refs.length)+' / '+refs.length+'</span><button class="btn btn-sm btn-outline-secondary" data-next '+(offset+100>=refs.length?'disabled':'')+'>下一批</button>';
     controls.querySelector('[data-prev]')!.addEventListener('click',()=>void load(page-1));
     controls.querySelector('[data-next]')!.addEventListener('click',()=>void load(page+1));choices.append(controls);
    }
    const picker=choices.querySelector<HTMLSelectElement>('select')!;
    picker.onchange=()=>void select(picker.value);
    if(ordered.length)void select(ordered[0].id);
   }catch{
    if(!current()||controller.signal.aborted)return;
    source.innerHTML='<p class="text-warning">无法读取来源列表。</p><button class="btn btn-sm btn-outline-primary">重试</button>';
    source.querySelector('button')!.onclick=()=>void load(page);
   }
  };
  await load();
 }
}
