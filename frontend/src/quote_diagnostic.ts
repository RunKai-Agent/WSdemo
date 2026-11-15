import {pager,readable} from './display_values';
export function quoteDiagnostic(r:any,esc:(x:any)=>string,page=0,key='quote',rowsOnly=false){
 if(r.tool!=='analyze_quote_pattern')return '';
 const m=r.metrics||{},modern=m.diagnostic_version==='s9-quote-diagnostics-v5';
 if(!modern)return `<p class="text-secondary">${r.contract?.state==='legacy'?'历史报价结果，计数保留原口径。':'本组尚无报价明细，请查看材料缺口。'}</p>`;
 const side=(entry:any,s:string)=>{
  const rows=entry[`${s}_rows`]||[],file=entry.files?.[s];
  if(!rows.length)return `未匹配；材料：${esc(file?.file_name||'未提供')}`;
  return rows.map((row:any)=>`<div class="mb-2"><strong>${esc(row.amount??'金额缺失')}</strong><div class="small text-secondary">${esc(row.file?.bidder||'主体未确认')} · ${esc(row.file?.file_name||'材料')}<br>${esc(row.currency||'币种缺失')} · ${esc(row.tax_basis||'税口径缺失')} · ${esc(row.price_basis==='unit_price'?'单价':row.price_basis==='line_total'?'合价':row.price_basis||'口径未明确')} · 数量 ${esc(row.quantity??'未提供')}</div></div>`).join('');
 };
 const refs=(e:any)=>['a','b'].flatMap((s)=>e[s+'_rows']||[]).filter((r:any)=>r.source).map((row:any)=>`<button type="button" class="btn btn-sm btn-link" data-evidence="${esc(row.source)}">${esc(row.file?.file_name||'材料')} · ${esc(row.location?.sheet||'')} ${esc(row.location?.row?'第'+row.location.row+'行':'原文')} · 查看原文</button>`).join('');
 const entries=[...(m.items||[]),...(r.exclusions||[])],shown=entries.slice(page*10,(page+1)*10);
 const controls=new Map<string,string>();
 for(const e of r.exclusions||[])for(const reason of e.reason_details||[])if(reason.code.startsWith('price_basis_'))for(const s of reason.sides){const f=e.files?.[s];if(f?.file_id)controls.set(f.file_id,f.file_name||'报价材料')}
 const stats=Object.fromEntries(['ratio_median','ratio_share','difference_median','difference_share','repeat_share','linear','linear_unavailable_reason'].filter(k=>m[k]!=null).map(k=>[k,m[k]]));
 const patterns=r.findings_candidates.flatMap((c:any)=>c.patterns||[]);
 const rows=`${entries.length?`${pager(page,entries.length,10,key,esc)}<div class="table-responsive mt-3"><table class="table table-sm result-table"><thead><tr><th>编码 / 名称</th><th>材料一报价</th><th>材料二报价</th><th>状态及原因</th><th>原文</th></tr></thead><tbody>${shown.map(e=>`<tr><td data-label="编码 / 名称"><strong>${esc(e.code||e.key[0]||'编码缺失')}</strong><div>${esc(e.a_name||e.b_name||'原文未提供名称')}</div><small>${esc(e.key.slice(1).join(' / '))}</small></td><td data-label="材料一报价">${side(e,'a')}</td><td data-label="材料二报价">${side(e,'b')}</td><td data-label="状态及原因">${e.status==='valid'?'有效，参与计算':esc(e.reason)}</td><td data-label="原文">${refs(e)}</td></tr>`).join('')}</tbody></table></div>`:'<p class="text-secondary">尚无可对齐的报价明细，请核对材料标题及标段。</p>'}`;
 const full=`<div data-quote-diagnostic><p>匹配明细 ${esc(m.matched_count)} 条；有效明细 ${esc(m.valid_count)} 条；未参与计算明细 ${esc(m.excluded_entries)} 条；涉及双方原始行 ${esc(m.excluded_row_count)} 行。</p><p>原因出现 ${esc(m.reason_occurrences)} 次（同一明细可有多项原因，不等于排除明细数）。</p><p class="text-secondary">系统计算门槛：至少 ${esc(m.threshold.min_items)} 条有效明细，来自报价规则配置；不是统计显著性或违法认定门槛。</p>${patterns.length?`<div class="alert alert-info">候选报价规律：${esc(patterns.join('、'))}，需要结合原文及共同价格依据复核。</div>`:''}${Object.keys(stats).length?`<h4>计算指标</h4>${readable(stats,esc)}`:''}${Object.entries(m.exclusion_counts||{}).map(([reason,count])=>`<div>${esc(reason)}：${esc(count)} 条</div>`).join('')}${Array.from(controls,([id,name])=>`<button type="button" class="btn btn-outline-primary btn-sm me-2 mt-2" data-role="${esc(id)}">修改标注：${esc(name)}（报价口径）</button>`).join('')}${rows}</div>`;
 return rowsOnly?`<div data-quote-diagnostic>${rows}</div>`:full;
}
