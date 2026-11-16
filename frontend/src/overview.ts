import {inferenceHtml} from './inference';
type Esc=(value:unknown)=>string;

const ROLE_LABELS:Record<string,string>={tender_template:'招标模板',bid:'投标文件',quote:'报价材料',history:'历史记录',supplement:'补充材料',unconfirmed:'未标注'};
const ORIGIN_LABELS:Record<string,string>={anonymized_source:'原文脱敏',synthetic:'合成情节',synthetic_supplement:'合成补充',user_material:'用户材料'};
const KIND_LABELS:Record<string,string>={compare_documents:'文本与模板比对',analyze_quote_pattern:'报价规律',extract_and_link_entities:'主体关联',screen_history:'历史投标指标',screen_participation:'陪标业务事实',inspect_company_mentions:'主体名称引用',compare_file_metadata:'文件声明元数据',screen_bid_handlers:'办理人线索',screen_management_members:'项目管理成员线索',inspect_mixed_documents:'疑似文件混装',screen_deposit_sources:'保证金来源'};
const REVIEW_LABELS:Record<string,string>={pending:'待复核',confirmed:'确认线索',excluded:'排除线索',needs_more:'需要补充',stale:'旧版本待重核'};

function money(value:unknown,esc:Esc){const raw=String(value??'');const num=Number(raw);if(!raw||Number.isNaN(num))return esc(raw||'—');return esc(num.toLocaleString('zh-CN',{maximumFractionDigits:2}))}
function percent(value:unknown){const num=Number(value);return Number.isFinite(num)?(num*100).toFixed(1)+'%':'—'}
function ratio(value:unknown){const num=Number(value);return Number.isFinite(num)?num.toFixed(3):''}

function band(counts:Record<string,number>,esc:Esc){
 const items:[string,number,string][]=[['材料',Number(counts.materials)||0,'份'],['投标主体',Number(counts.bidders)||0,'家'],['待核线索',Number(counts.findings)||0,'条'],['来源引用',Number(counts.evidence)||0,'处']];
 return `<div class="overview-band">${items.map(([label,value,unit])=>`<div class="overview-band-item"><b>${value}</b><span>${esc(label)}</span><i>${esc(unit)}</i></div>`).join('')}</div>`;
}

function bars(counts:Record<string,number>,labels:Record<string,string>,esc:Esc,empty:string){
 const entries=Object.entries(counts).filter(([,n])=>n>0).sort((a,b)=>b[1]-a[1]);
 if(!entries.length)return `<div class="text-secondary">${esc(empty)}</div>`;
 const max=Math.max(...entries.map(([,n])=>n));
 return entries.map(([key,n])=>`<div class="overview-bar-row"><div class="overview-bar-label">${esc(labels[key]||key)}</div><div class="overview-bar-track"><span style="width:${Math.round(n/max*100)}%"></span></div><div class="overview-bar-value">${n}</div></div>`).join('')
}

function quoteBlock(pair:any,index:number,esc:Esc){
 const items:any[]=pair.items||[];
 if(!items.length)return `<div class="overview-quote"><div class="quote-heading"><strong>${esc(pair.a||'甲方')} · ${esc(pair.b||'乙方')}</strong></div><div class="text-secondary">${esc(pair.label||'')}${pair.patterns?.length?' · '+esc(pair.patterns.join('；')):''}</div></div>`;
 const max=Math.max(...items.map(item=>Math.max(Number(item.a_amount)||0,Number(item.b_amount)||0)),1);
 const shown=items.slice(0,3);
 const row=(item:any,side:'a'|'b')=>{
  const amount=side==='a'?item.a_amount:item.b_amount;const width=Math.max(2,Math.round((Number(amount)||0)/max*100));
  return `<div class="quote-bar-line"><span class="quote-side">${side==='a'?'甲':'乙'}</span><div class="quote-track"><span class="quote-bar ${side}" style="width:${width}%"></span></div><span class="quote-amount">${money(amount,esc)}</span></div>`};
 return `<div class="overview-quote"><div class="quote-heading"><strong>${esc(pair.a||'甲方')} · ${esc(pair.b||'乙方')}</strong><span class="badge bg-blue-lt">${items.length} 项对齐${pair.ratio_median?` · 中位比率 ${ratio(pair.ratio_median)}`:''}</span></div>
 ${pair.patterns?.length?`<div class="quote-pattern">${esc(pair.patterns.join('；'))}</div>`:''}
 ${shown.map(item=>`<div class="quote-item"><div class="quote-item-head"><span class="quote-key">${esc((item.key||[]).join(' / ')||'未命名清单项')}</span><span class="text-secondary">${item.ratio?`比率 ${ratio(item.ratio)}`:''}</span></div>${row(item,'a')}${row(item,'b')}</div>`).join('')}
 ${items.length>shown.length?`<details><summary>全部 ${items.length} 项与来源</summary><div class="quote-detail">${items.map(item=>`<div class="quote-detail-row"><span class="quote-key">${esc((item.key||[]).join(' / '))}</span><span>${money(item.a_amount,esc)}</span><span>${money(item.b_amount,esc)}</span><span>${item.ratio?`${ratio(item.ratio)}×`:''}</span><span>${item.a_source?`<button class="btn btn-sm btn-outline-primary" data-evidence="${esc(item.a_source)}">甲来源</button>`:''}${item.b_source?`<button class="btn btn-sm btn-outline-primary" data-evidence="${esc(item.b_source)}">乙来源</button>`:''}</span></div>`).join('')}</div></details>`:''}
</div>`}

function textBlock(pairs:any[],esc:Esc){
 if(!pairs.length)return '';
 const rows=pairs.map(pair=>{
  const a=Number(pair.sides?.a?.raw_coverage),b=Number(pair.sides?.b?.raw_coverage);
  const na=Number(pair.sides?.a?.non_template_coverage);
  const width=(value:number)=>Number.isFinite(value)?Math.max(1,Math.round(value*100)):1;
  return `<div class="overview-bar-row text-pair"><div class="overview-bar-label">${esc((pair.a||'甲').slice(0,6))}·${esc((pair.b||'乙').slice(0,6))}</div><div><div class="overview-bar-track"><span style="width:${width(a)}%"></span></div><div class="overview-bar-track second"><span style="width:${width(b)}%"></span></div></div><div class="overview-bar-value">${percent(a)}<br>${percent(b)}</div></div>`}).join('');
 return `<div class="card mt-3"><div class="card-header"><h3 class="card-title">文本重合度</h3><span class="text-secondary small ms-auto">上：甲向 / 下：乙向</span></div><div class="card-body">${rows}<div class="text-secondary small mt-2">百分比为规范化后连续 30 字符以上的重合比例，不是相似度评分。</div></div></div>`}

export function overviewHtml(analytics:any,catalog:any,writable:boolean,esc:Esc,inference?:any,screened?:boolean){
 const counts=analytics?.counts;
 const heading=`<div class="page-header"><div class="container-xl"><div class="row align-items-center"><div class="col page-heading"><div class="page-pretitle">${writable?'调查总览':'工作空间 / 总览'}</div><h2 class="page-title">调查总览</h2><div class="text-secondary page-description overview-desc">统计、报价对比与线索分布；只读视图，不重算规则。</div></div><div class="col-auto ms-auto d-flex gap-2">${analytics?.case_id?'<button class="btn btn-outline-primary" id="overview-screen">重新核查</button><button class="btn btn-outline-primary" data-view="investigation">调查工作台</button>':'<button class="btn btn-outline-primary" data-view="projects">选择项目</button>'}</div></div></div></div>`;
 const demoCard=catalog?`<div class="card overview-demo"><div class="card-header"><div><h3 class="card-title">内置演示案例</h3><div class="card-subtitle">${esc(catalog.title||'')}</div></div><div class="ms-auto">${catalog.case_id?`<button class="btn btn-primary" id="demo-open" data-case="${esc(catalog.case_id)}">打开演示案件</button>`:'<button class="btn btn-primary" id="demo-import">导入演示案例</button>'}</div></div><div class="card-body"><p class="text-secondary mb-2">${esc(catalog.description||'')}</p><details class="overview-demo-files"><summary>${(catalog.files||[]).length} 份演示材料</summary><div class="overview-demo-badges">${(catalog.files||[]).map((f:any)=>`<span class="badge">${esc(f.name)} · ${esc(ROLE_LABELS[f.role]||f.role)} · ${esc(ORIGIN_LABELS[f.origin]||f.origin)}</span>`).join('')}</div></details><div class="alert alert-warning mt-3 mb-0">${esc(catalog.notice||'')}</div>${catalog.case_id?'<div class="mt-3 d-flex gap-2"><button class="btn btn-sm btn-outline-primary" id="demo-supplement">补充演示模板后重核</button><a class="btn btn-sm btn-outline-secondary" href="/api/demo/download/docx">下载脱敏标书</a><a class="btn btn-sm btn-outline-secondary" href="/api/demo/download/text">下载文本</a></div>':''}</div></div>`:'';
 if(!writable||!counts)return heading+`<div class="page-body"><div class="container-xl"><div class="card"><div class="empty"><div class="empty-icon">◉</div><p class="empty-title">尚未打开调查项目</p><p class="empty-subtitle text-secondary">选择项目后查看统计与报价对比；也可以先导入内置演示案例。</p></div></div></div>${demoCard}</div>`;
 const quotePairs:any[]=analytics.quote_pairs||[];
 const typeCounts:Record<string,number>=analytics.finding_types||{};
 const reviewCounts:Record<string,number>=analytics.reviews||{};
 const roleCounts:Record<string,number>=analytics.material_roles||{};
 const origins:Record<string,number>=analytics.material_origins||{};
 return heading+`<div class="page-body"><div class="container-xl">
 ${analytics.stale?'<div class="alert alert-warning">材料已变化，当前总览为旧版本，请重新核查后再引用。</div>':''}
 ${screened===false&&analytics?.case_id?`<div class="overview-screened"><div><strong>尚未运行规则初筛</strong><p>统计、报价对比与证据推演在初筛后生成。先导入材料，再到调查工作台运行初筛。</p></div><div class="d-flex gap-2"><button class="btn btn-sm btn-outline-primary" data-view="documents">去导入材料</button><button class="btn btn-sm btn-primary" data-view="investigation">去运行初筛</button></div></div>`:''}
 ${inference?inferenceHtml(inference,esc):''}
 <div class="row row-cards mb-1">
  <div class="col-12">${band(counts,esc)}</div>
 </div>
 ${analytics.is_demo?`<div class="alert alert-info">${esc(analytics.source_notice)}</div>`:''}
 <div class="row row-cards mt-1">
  <div class="col-lg-7"><div class="card"><div class="card-header"><h3 class="card-title">报价对比</h3><span class="badge bg-blue-lt ms-2">${quotePairs.length} 组主体对</span></div><div class="card-body">${quotePairs.length?`${quoteBlock(quotePairs[0],0,esc)}${quotePairs.length>1?`<details class="overview-quote-rest"><summary>其余 ${quotePairs.length-1} 组主体对</summary>${quotePairs.slice(1).map((pair,index)=>quoteBlock(pair,index+1,esc)).join('')}</details>`:''}`:'<div class="text-secondary">尚无报价比较结果；需要两份及以上同标段、口径明确的报价材料。</div>'}</div></div>${textBlock(analytics.text_pairs||[],esc)}</div>
  <div class="col-lg-5">
   <div class="card"><div class="card-header"><h3 class="card-title">线索类型</h3></div><div class="card-body">${bars(typeCounts,KIND_LABELS,esc,'初筛后显示线索分类')}</div></div>
   <div class="card mt-3"><div class="card-header"><h3 class="card-title">复核状态</h3></div><div class="card-body">${bars(reviewCounts,REVIEW_LABELS,esc,'尚无复核记录')}</div></div>
   <div class="card mt-3"><div class="card-header"><h3 class="card-title">材料构成</h3></div><div class="card-body">${bars(roleCounts,ROLE_LABELS,esc,'尚无材料')}${Object.keys(origins).length?`<div class="overview-origins">${Object.entries(origins).map(([key,n])=>`<span class="badge">${esc(ORIGIN_LABELS[key]||key)} ${n}</span>`).join('')}</div>`:''}</div></div>
  </div>
 </div>
 ${demoCard}
</div></div>`}
