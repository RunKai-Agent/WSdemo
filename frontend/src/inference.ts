type Esc=(value:unknown)=>string;

const pct=(value:unknown,digits=1)=>{const num=Number(value);return Number.isFinite(num)?(num*100).toFixed(digits)+'%':'—'};
const pairName=(pair:string[])=>pair.map(name=>String(name||'').replace('合成','').replace(/研究服务有限公司|工程咨询有限公司/g,'')).join(' · ');

function arcPoint(p:number,r=88,cx=104,cy=104){
  const angle=Math.PI*(1-Math.min(1,Math.max(0,p)));
  return `${(cx+r*Math.cos(angle)).toFixed(1)},${(cy-r*Math.sin(angle)).toFixed(1)}`;
}

function gauge(hero:any,esc:Esc){
  const p=Number(hero.posterior.median)||0,low=Number(hero.posterior.low)||0,high=Number(hero.posterior.high)||0;
  const ticks=[0,.25,.5,.75,1].map(t=>`<text x="${arcPoint(t).split(',')[0]}" y="${(104-88*Math.sin(Math.PI*(1-t))-6).toFixed(1)}" text-anchor="middle" class="gauge-tick">${Math.round(t*100)}</text>`).join('');
  return `<svg viewBox="0 0 208 124" class="inf-gauge" role="img" aria-label="后验概率与九成区间">
   <path d="M ${arcPoint(0)} A 88 88 0 0 1 ${arcPoint(1)}" class="gauge-track"/>
   <path d="M ${arcPoint(low)} A 88 88 0 0 1 ${arcPoint(high)}" class="gauge-band"/>
   <line x1="104" y1="104" x2="${arcPoint(p).split(',')[0]}" y2="${(104-88*Math.sin(Math.PI*(1-p))).toFixed(1)}" class="gauge-needle"/>
   <circle cx="104" cy="104" r="5" class="gauge-hub"/>
   ${ticks}
   <text x="104" y="94" text-anchor="middle" class="gauge-value">${pct(p,0)}</text>
   <text x="104" y="114" text-anchor="middle" class="gauge-caption">${esc(hero.tier?.label||'')}</text>
  </svg>`;
}

function rangeBar(hero:any){
  const low=Math.round((Number(hero.posterior.low)||0)*100),high=Math.round((Number(hero.posterior.high)||0)*100),mid=Math.round((Number(hero.posterior.median)||0)*100);
  return `<div class="inf-range" role="img" aria-label="后验九成区间 ${low}% 到 ${high}%">
   <div class="inf-range-track"><span class="inf-range-band" style="left:${low}%;width:${Math.max(4,high-low)}%"></span><span class="inf-range-tick" style="left:${mid}%"></span></div>
   <div class="inf-range-labels"><span>0</span><span>区间 ${low}%–${high}%</span><span>100%</span></div>
  </div>`;
}

function waterfall(path:any,esc:Esc){
  const steps:any[]=path?.steps||[];
  const rows=steps.map(step=>`<div class="inf-step"><div class="inf-step-head"><span class="inf-step-label">${esc(step.label)}</span><span class="inf-step-lr">×${esc(Number(step.lr).toFixed(1))}</span><span class="inf-step-to">${pct(step.to)}</span></div><div class="inf-step-bar"><span style="width:${Math.max(2,Math.round(Number(step.to)*100))}%"></span></div><div class="inf-step-basis">${esc(step.basis)}</div></div>`).join('');
  const first=steps.length?`<div class="inf-step inf-step-prior"><div class="inf-step-head"><span class="inf-step-label">先验（基率）</span><span class="inf-step-lr">—</span><span class="inf-step-to">${pct(0.03)}</span></div><div class="inf-step-bar"><span style="width:3%"></span></div><div class="inf-step-basis">抽查经验基率；先验越低，同样的证据越有说服力</div></div>`:'';
  return first+rows;
}

function pairsStrip(pairs:any[],heroPair:string[],esc:Esc){
  if(!pairs.length)return '';
  const items=pairs.map(row=>{
    const p=Number(row.posterior.median)||0,lo=Number(row.posterior.low)||0,hi=Number(row.posterior.high)||0;
    const has=Number(row.posterior.sd)>0;
    const hero=row.pair.join()===heroPair.join();
    return `<div class="inf-pair ${hero?'is-hero':''}"><div class="inf-pair-name">${esc(pairName(row.pair))}</div>
     <div class="inf-pair-track"><span class="inf-pair-band" style="left:${Math.round(lo*100)}%;width:${Math.max(2,Math.round((hi-lo)*100))}%"></span><span class="inf-pair-dot" style="left:${Math.round(p*100)}%"></span></div>
     <div class="inf-pair-meta">${has?`${pct(p)} <span class="text-secondary">[${pct(lo,0)}–${pct(hi,0)}]</span>`:`<span class="text-secondary">未形成可融合证据</span>`}<span class="badge ${hero?'bg-blue-lt':''}">${esc(row.tier?.label||'')}</span></div></div>`}).join('');
  return `<div class="inf-pairs">${items}</div>`;
}

function nextBest(rows:any[],esc:Esc){
  if(!rows.length)return '<div class="text-secondary small">没有可排序的待核证据。</div>';
  return rows.map((row,index)=>`<div class="inf-next"><div class="inf-next-rank">${index+1}</div><div class="inf-next-body">
    <div class="inf-next-head"><strong>${esc(row.label)}</strong>${row.flip?'<span class="inf-next-flip">推翻即跨档</span>':''}</div>
    <div class="inf-next-line">若核实：${pct(row.p_now)} → ${pct(row.p_confirmed)}，区间收窄 ${Math.round((Number(row.shrink)||0)*100)}%</div>
    <div class="inf-next-line">若推翻：${pct(row.p_now)} → ${pct(row.p_refuted)}，档位由「${esc(row.tier_now||'')}」变为「${esc(row.tier_refuted||'')}」</div>
    <div class="inf-next-links">${(row.evidence_ids||[]).slice(0,2).map((id:string)=>`<button class="btn btn-sm btn-outline-primary" data-evidence="${esc(id)}">查看原文</button>`).join('')}</div>
  </div></div>`).join('');
}

export function inferenceHtml(data:any,esc:Esc){
  if(!data||!data.hero)return '';
  const hero=data.hero,pairs=data.pairs||[],robust=data.robustness||{},method=data.method||[],unevaluated=data.unevaluated||[],incomparable=data.incomparable||[];
  const priorOdds=Number(data.prior?.p||0.03);
  const posterior=Number(hero.posterior.median)||0;
  const multiple=priorOdds>0&&posterior<1?((posterior/(1-posterior))/(priorOdds/(1-priorOdds))):0;
  const width=Math.round((Number(hero.posterior.high)-Number(hero.posterior.low))*100);
  const rows=(data.next_best||[]).map((row:any)=>({...row,tier_now:row.tier_now||hero.tier?.label||'',tier_refuted:row.tier_refuted||''}));
  const steps:any[]=hero.path?.steps||[];
  const glance=steps.map((step:any)=>`<span class="inf-glance-item"><i>${esc(step.label)}</i>×${esc(Number(step.lr).toFixed(1))}<b>${pct(step.to,0)}</b></span>`).join('');
  const head=rows[0];
  return `<div class="card inf-card">
   <div class="inf-hero">
    <div class="inf-hero-copy">
     <div class="inf-eyebrow">证据推演</div>
     <div class="inf-pair-title">${esc(pairName(hero.pair))}</div>
     <div class="inf-hero-value">${pct(posterior)}<span class="inf-hero-ci">90% 区间 ${pct(hero.posterior.low,0)}–${pct(hero.posterior.high,0)}</span></div>
     <div class="inf-hero-sub">先验 ${pct(priorOdds,0)} → 后验 ${pct(posterior)}；${hero.evidence_count} 族证据各自独立同向，合计把赔率放大约 ${multiple?Math.round(multiple):0} 倍，区间宽 ${width} 个百分点${width>=35?'，还不到下结论的时候':''}。</div>
     <div class="inf-glance">${glance}</div>
     ${rangeBar(hero)}
     <div class="inf-hero-badges"><span class="inf-tier">${esc(hero.tier?.label||'')}</span><span class="inf-chip">${esc(hero.tier?.note||'')}</span></div>
    </div>
    ${gauge(hero,esc)}
   </div>
   <div class="inf-body">
    ${head?`<div class="inf-nextline"><span class="inf-nextline-tag">下一站</span><strong>${esc(head.label)}</strong> · 若推翻 ${pct(head.p_now,0)} → ${pct(head.p_refuted,0)}${head.flip?`（档位降为「${esc(head.tier_refuted)}」）`:''}</div>`:''}
    ${incomparable.length?`<div class="inf-incomparable">${incomparable.length} 项证据因脱敏不可比，未计入：${esc(incomparable.map((x:any)=>`${x.kind} ${x.value}`).join('；'))}</div>`:''}
    <details class="inf-fold">
     <summary>展开推演过程：证据瀑布、三对区间、稳健性与算法对照</summary>
     <div class="inf-block">
      <div class="inf-block-title">证据如何把先验推到后验<span class="text-secondary">（每族证据的似然比与累计后验）</span></div>
      ${waterfall(hero.path,esc)}
     </div>
     <div class="inf-block">
      <div class="inf-block-title">同一案件里的三组主体对<span class="text-secondary">（逐对给区间，不只一个总分）</span></div>
      ${pairsStrip(pairs,hero.pair,esc)}
      <div class="inf-note">未形成可融合证据的主体对保持先验区间；这不是「查无问题」，而是「还没查」。</div>
     </div>
     <div class="inf-block">
      <div class="inf-block-title">下一条最该查什么<span class="text-secondary">（按推翻后的结论变化排序，而不是线索条数）</span></div>
      ${nextBest(rows,esc)}
     </div>
     <div class="inf-block inf-robust">
      <div class="inf-block-title">结论稳健性</div>
      <div class="inf-robust-line">${robust.without_top?`去掉最强一族（${esc(robust.without_top.label||'')}）后：<strong>${pct(robust.without_top.median)}</strong>（${pct(robust.without_top.low,0)}–${pct(robust.without_top.high,0)}）`:'—'}${robust.flip?'<span class="inf-flip-flag">档位翻转</span>':''}</div>
      <div class="inf-note">${esc(robust.note||'')}${unevaluated.length?`；另有 ${unevaluated.length} 项工具因缺数据未评估（${esc(unevaluated.map((u:any)=>u.label).slice(0,4).join('、'))}），未计入阴性证据。`:''}</div>
     </div>
     <div class="inf-block">
      <div class="inf-block-title">这套算法跟常规「线索评分」哪里不一样</div>
      <div class="inf-compare">
       <div class="inf-compare-row inf-compare-head"><span>常规线索评分</span><span>这里的做法</span></div>
       <div class="inf-compare-row"><span>每条线索加固定分，越过阈值就报警</span><span>每条证据给似然比区间，结论随证据强弱连续变化</span></div>
       <div class="inf-compare-row"><span>只输出一个总分</span><span>输出后验和 90% 区间，区间宽就说明还不能下结论</span></div>
       <div class="inf-compare-row"><span>线索条数越多越可疑</span><span>同源证据按证据族折减，避免同一件事数三遍</span></div>
       <div class="inf-compare-row"><span>不知道先查哪一条</span><span>按「推翻后结论变化」排序，直接给出下一站</span></div>
      </div>
      <div class="inf-method">${method.map((item:any,index:number)=>`<div class="inf-method-item"><span class="inf-method-no">${index+1}</span><div><strong>${esc(item.title)}</strong><p>${esc(item.text)}</p></div></div>`).join('')}</div>
     </div>
     <div class="inf-disclaimer">${esc((data.warnings||[]).join('；'))}</div>
    </details>
   </div>
  </div>`;
}
