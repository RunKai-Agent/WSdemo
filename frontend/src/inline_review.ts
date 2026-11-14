export function matchingFinding(findings:any[],tool:string,item:any){
 if(tool==='compare_documents'&&item.content_group_id)return findings.find(f=>f.kind===tool&&f.detail?.content_group_id===item.content_group_id);
 if(item.id)return findings.find(f=>f.detail?.id===item.id);
 const ids=Array.from(new Set([...(item.evidence_ids||[]),...(item.sources||[]),...['left','right','source'].map(k=>item[k]).filter(Boolean),...(item.items||[]).flatMap((r:any)=>[r.a_source,r.b_source,...Object.values(r.a_field_sources||{}),...Object.values(r.b_field_sources||{})].filter(Boolean))])).sort();
 return ids.length?findings.find(f=>f.kind===tool&&JSON.stringify([...f.evidence_ids].sort())===JSON.stringify(ids)&&['relation','field','kind'].every(k=>f.detail?.[k]===item[k])):undefined;
}
export function inlineReview(f:any,esc:(x:any)=>string){
 if(!f)return '';
 const r=f.reviews?.at(-1),labels:Record<string,string>={confirmed:'确认线索',excluded:'排除线索',needs_more:'需补充'};
 return `<div class="inline-review" data-inline-review="${esc(f.id)}">${r?`<p>最近复核：${esc(labels[r.decision]||r.decision)}${r.note?' · '+esc(r.note):''}</p>`:''}<div class="result-actions">${f.stale?'':`<button class="btn btn-sm btn-outline-primary" data-version-review="${esc(f.id)}">复核此项</button>`}<button class="btn btn-sm btn-link" data-version-history="${esc(f.finding_id)}">版本与复核历史</button></div></div>`;
}
