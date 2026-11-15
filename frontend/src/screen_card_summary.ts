import {candidateSentence} from './investigation_copy';
// Operator-facing facts derived only from this group's saved calculation.
export type CardFact={text:string,excerpt?:string,sources:string[]};
export function cardSummary(g:any){
 const m=g.metrics||{},coverage=g.coverage||{},c=g.contract||{},items=g.findings_candidates||[];
 const gaps=new Set<string>(),limits=new Set<string>(),annotations=new Set<string>();
 const facts:CardFact[]=[];
 const refs=(x:any)=>Array.from(new Set<string>([...(x.evidence_ids||[]),...(x.sources||[]),...(x.items||[]).flatMap((row:any)=>[row.a_source,row.b_source]),x.source,x.document,x.template].filter(Boolean)));
 const add=(text:string,x:any,excerpt?:string)=>{if(text)facts.push({text,excerpt,sources:refs(x)})};
 for(const x of items){
  const subjects=(x.subjects||[]).join('、');
  if(g.tool==='compare_documents'){
   const loc=(rows:any[])=>Array.from(new Set((rows||[]).map(r=>r.location?.page?'第'+r.location.page+'页':r.location?.line?'第'+r.location.line+'行':'').filter(Boolean))).slice(0,3).join('、');
   const a=loc(x.left_sources),b=loc(x.right_sources),where=a||b?`（材料一${a||'原文'}；材料二${b||'原文'}）`:'';
   const sourceIds=[x.left||x.left_sources?.[0]?.source,x.right||x.right_sources?.[0]?.source].filter(Boolean);
   add(candidateSentence(g,x)+where,{...x,sources:sourceIds.length?sourceIds:x.sources},x.text||x.normalized_text);
  }
  else if(g.tool==='analyze_quote_pattern'&&x.patterns?.length)add(candidateSentence(g,x),x);
  else if(x.relation){
   const names=Array.from(new Set((x.subject_names||[]).filter(Boolean))).join('、');
   const relation:Record<string,string>={identifier_match:'已核验的身份编号一致',name_match_needs_review:`人员姓名相同${names?'（'+names+'）':''}，尚未核实是否同一人`,platform_subject_match:'导入记录使用相同主体标识',shared_account_needs_review:'办理记录使用相同账号'};
   add(candidateSentence(g,x)||(subjects?subjects+'：':'')+(relation[x.relation]||x.interpretation||'人员记录存在关联'),x);
  }else if(x.owner_bidder_id&&x.mentioned_bidder_id)add(`${x.owner_bidder_id}的${x.field||'正文'}出现${x.mentioned_bidder_id}${x.field?'的信息':'的名称'}`,x,x.context);
  else if(g.tool==='screen_history'&&x.indicators){const names:Record<string,string>={R028:'存在相同报价',R024:'存在接近中标价的报价'};const facts=Object.entries(names).filter(([key])=>key in x.indicators).map(([,label])=>label);if(facts.length)add(candidateSentence(g,x),x)}
  else if(x.pattern==='repeated_award_rotation')add(subjects+'：在可比历史项目中重复轮流中标',x);
  else if((x.field||x.kind)&&x.value!=null)add(candidateSentence(g,x),x);
  else if(x.interpretation||x.reason||x.title)add(x.interpretation||x.reason||x.title,x);
 }
 if(g.tool==='analyze_quote_pattern'){
  const reasonText:Record<string,string>={price_basis_missing:'未确认单价或合价',price_basis_header_conflict:'单价/合价标注与表头不一致',price_basis_mismatch:'双方报价口径不一致',price_basis_invalid:'报价口径无效',currency_missing:'缺少币种',currency_mismatch:'币种不一致',tax_basis_missing:'缺少含税或不含税口径',tax_basis_mismatch:'税口径不一致',quantity_missing:'合价报价缺少数量',unverified_number:'识别数字或公式结果尚未核对',amount_invalid:'存在无效金额',unmatched:'清单项目未匹配',duplicate_key:'清单编码重复，无法唯一对齐',key_missing:'缺少清单编码、规格或单位'};
  for(const row of g.exclusions||[])for(const r of row.reason_details||[]){
   if(['public_basis','controlled_price'].includes(r.code))continue;
   const names=(r.sides||[]).map((s:string)=>s==='a'?'材料一':'材料二').join('、');
   const reason=reasonText[r.code]||r.message||row.reason;
   if(reason)gaps.add(r.code==='price_basis_missing'&&r.sides?.includes('a')&&r.sides?.includes('b')?'两份报价表均未确认单价或合价，无法比较报价规律':`${names||'报价表'}：${reason}`);
   if(r.code?.startsWith('price_basis_'))for(const s of r.sides||[]){const id=row.files?.[s]?.file_id||g.inputs?.[s];if(id)annotations.add(id)}
  }
  if(!gaps.size&&g.status==='needs_input'&&m.threshold?.min_items!=null&&m.valid_count!=null)limits.add(`可比较明细仅${m.valid_count}条，少于计算报价规律所需的${m.threshold.min_items}条`);
 }
 if(['screen_bid_handlers','screen_management_members'].includes(g.tool)&&g.status==='needs_input'){
  for(const x of g.exclusions||[])if(x.reason)gaps.add(x.reason);
  if(!gaps.size)gaps.add(g.tool==='screen_bid_handlers'?'缺少两家可比较的办理人或授权资料':'缺少两家可比较的本次拟派管理人员资料');
 }
 const warnings=(g.warnings||[]).join('；');
 const rules:[RegExp,string][]=[
  [/至少需要两份.*报价/,'缺少两家已绑定投标人的报价表'],[/至少需要两份.*投标文件/,'缺少两家已绑定投标人的投标文件'],
  [/请指定已确认的招标模板/,'未指定招标模板，无法排除共同指定内容'],[/缺少可用文本|需要两份已解析材料/,'比较材料缺少已解析正文'],
  [/未提供历史投标数据/,'未提供历史投标记录'],[/缺少主体绑定/,'投标材料未绑定投标人'],[/尚未确认投标主体名称或别名/,'投标人名称或别名未确认'],
  [/材料标段未确认或不一致/,'双方材料的标段未确认或不一致'],[/部分材料缺少标段/,'部分材料未绑定标段，未参与比较'],
  [/名称来源未绑定标段/,'主体名称来源未绑定标段，未参与比较'],[/解析失败|尚未解析/,'材料正文未成功解析'],
  [/原件.*(?:失败|失效)|哈希.*(?:失败|不一致)/,'材料原件校验失败，需核对或补传原件']
 ];
 for(const [pattern,text]of rules)if(pattern.test(warnings))gaps.add(text);
 if(/候选达到200条|超过演示上限|超过安全比较上限|命中超过500条/.test(warnings))limits.add('本次达到检查数量上限，后续记录尚未检查');
 if(coverage.identifier_fields_unverified)gaps.add(`${coverage.identifier_fields_unverified}条人员记录的证件字段缺少原文核验`);
 // Generic algorithm-boundary caveats do not create material gaps.
 const mixedChecked=g.tool==='inspect_mixed_documents'&&coverage.blocks>0&&!gaps.size&&!limits.size;
 let empty='本次检查未发现异常线索';
 if(g.tool==='compare_documents')empty='未发现未被招标模板解释的相同正文';
 if(g.tool==='inspect_mixed_documents')empty='已检查可识别的主体字段，未发现其他投标人的主体信息';
 if(g.tool==='analyze_quote_pattern')empty='未发现重复报价、固定比例或固定差额等报价规律';
 const failed=g.status==='error'||c.state==='failed';
 if(failed&&!gaps.size)gaps.add('本次计算失败，请重新检查');
 if(!facts.length&&!gaps.size&&!limits.size&&!mixedChecked&&g.status!=='ok'){
  // Legacy data lacking a specific reason must not be presented as no anomaly.
  limits.add('本次未保存可用的检查结论，请重新检查');
 }
 const label=failed?'检查失败':facts.length?'发现线索':gaps.size?'待补充或核对':limits.size?'未形成结论':mixedChecked?'字段检查完成':'未发现待核查线索';
 const metrics:any={};
 const take=(src:any,keys:string[])=>{for(const k of keys)if(src[k]!=null)metrics[k]=src[k]};
 if(g.tool==='compare_documents'){take(m,['a','b']);if(c.candidate_count!=null)metrics.candidate_count=c.candidate_count}
 else if(g.tool==='analyze_quote_pattern')take(m,['matched_count','valid_count','excluded_entries','excluded_row_count','ratio_median','ratio_share','difference_median','difference_share','repeat_share','linear']);
 else {take(m,['documents','input_records','eligible','count','pair_count']);take(coverage,['blocks','documents','input_records','eligible']);if(Array.isArray(m.files))metrics.documents=m.files.length;else if(typeof m.files==='number')metrics.documents=m.files;if(c.candidate_count!=null)metrics.candidate_count=c.candidate_count}
 return {facts,gaps:[...gaps],limits:[...limits],annotations:[...annotations],label,empty,metrics,failed};
}
