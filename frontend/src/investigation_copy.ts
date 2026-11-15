// Read saved calculations without changing their classification or evidence.
const fieldNames:Record<string,string>={phone:'联系电话',email:'电子邮箱',address:'地址',address_text:'地址',identifier:'身份编号'};
const number=(v:any)=>Number(v).toLocaleString('zh-CN',{maximumFractionDigits:4});
export function candidateSentence(g:any,x:any){
 const parties=g.contract?.parties||[],names=(x.subjects?.length?x.subjects:parties.map((p:any)=>p.bidder).filter(Boolean));
 const subjects=Array.from(new Set<string>(names)).join('、'),prefix=subjects?subjects+'的':'';
 if(g.tool==='analyze_quote_pattern'&&x.patterns?.length){
  const m=g.metrics||{},a=parties.find((p:any)=>p.side==='a')?.bidder||'材料一',b=parties.find((p:any)=>p.side==='b')?.bidder||'材料二';
  const rows=(m.items||x.items||[]).filter((r:any)=>r.status==='valid');
  const price=rows.length&&rows.every((r:any)=>r.price_basis==='unit_price')?'单价':'报价';
  // Decimal cross products distinguish exact relationships from tolerance matches.
  type Decimal={n:bigint,d:bigint};
  const decimal=(v:any):Decimal|null=>{const text=String(v);if(!/^-?\d+(?:\.\d+)?$/.test(text))return null;const digits=text.split('.');return {n:BigInt(digits.join('')),d:10n**BigInt(digits[1]?.length||0)}};
  const pairs:{a:Decimal|null,b:Decimal|null}[]=rows.map((r:any)=>({a:decimal(r.a_amount),b:decimal(r.b_amount)}));
  const complete=rows.length>0&&rows.length===m.valid_count&&pairs.every(p=>p.a&&p.b&&p.a.n>0n);
  const facts:string[]=[];
  if(x.patterns.includes('固定比例')&&m.ratio_median!=null){
   // Compare source amounts directly: a saved median can round a recurring ratio.
   const first=pairs[0];
   const exact=complete&&pairs.every(p=>p.a&&p.b&&first.a&&first.b&&p.b.n*p.a.d*first.a.n*first.b.d===first.b.n*first.a.d*p.a.n*p.b.d);
   if(exact){
    const signed=(first.b!.n*first.a!.d-first.a!.n*first.b!.d)*100n,denominator=first.a!.n*first.b!.d,numerator=signed<0n?-signed:signed;
    const scaled=numerator*10000n,whole=scaled/denominator,remainder=scaled%denominator;
    // Match the report's four-decimal, half-even presentation without float loss.
    const rounded=whole+(remainder*2n>denominator||(remainder*2n===denominator&&whole%2n!==0n)?1n:0n);
    let shown=(rounded/10000n).toString()+(rounded%10000n?'.'+(rounded%10000n).toString().padStart(4,'0').replace(/0+$/,''):'');
    let approximate=rounded*denominator!==numerator*10000n;
    if(numerator&&rounded===0n){
     shown=(Number(numerator)/Number(denominator)).toExponential(3).replace('e','E');
     const [coefficient,exponent]=shown.split('E'),value=decimal(coefficient)!;
     approximate=value.n*denominator!==numerator*value.d*10n**BigInt(-Number(exponent));
    }
    facts.push(`${rows.length}个可比项目中，${b}的${price}每项都${signed===0n?`与${a}相同`:`比${a}${signed>0n?'高':'低'}${approximate?'约':''}${shown}%`}`);
   }
   else {const matched=rows.filter((r:any)=>r.ratio_match).length;facts.push(`${a}、${b}的${price}中${matched?`有${matched}项`:''}呈接近的比例，${b}约为${a}的${number(m.ratio_median)}倍`)}
  }
  if(x.patterns.includes('固定差额')&&m.difference_median!=null){
   const difference=decimal(m.difference_median),delta=Number(m.difference_median);
   const exact=complete&&difference&&pairs.every(p=>p.a&&p.b&&(p.b.n*p.a.d-p.a.n*p.b.d)*difference.d===difference.n*p.a.d*p.b.d);
   facts.push(exact?`${rows.length}个可比项目中，${b}的${price}每项都${delta===0?`与${a}相同`:`比${a}${delta>0?'高':'低'}${number(Math.abs(delta))}`}（金额单位同原表）`:`${a}、${b}的${price}差额接近${number(m.difference_median)}（${b}减${a}，金额单位同原表）`);
  }
  if(x.patterns.includes('重复报价')){const equal=pairs.filter(p=>p.a&&p.b&&p.a.n*p.b.d===p.b.n*p.a.d).length;facts.push(rows.length?`${rows.length}个可比项目中，${a}、${b}有${equal}项${price}相同`:`${a}、${b}有重复报价，具体项目见明细`)}
  return facts.length?facts.join('；'):prefix+'报价出现'+x.patterns.join('、');
 }
 if(g.tool==='compare_documents')return `${subjects?subjects+'的投标文件':'两份投标文件'}有${x.length??(x.text||'').length}字相同正文`;
 if(x.relation==='name_match_needs_review')return `${prefix}${Array.from(new Set<string>(x.roles||[])).join('、')||'人员'}均登记为${Array.from(new Set<string>(x.subject_names||[])).join('、')}，身份尚未核对`;
 if(x.relation==='identifier_match')return prefix+'人员身份编号相同';
 if((x.kind||x.field)&&x.value!=null)return `${prefix}${fieldNames[x.kind||x.field]||x.kind||x.field}均为${x.value}${/负责人|经理|姓名/.test(x.kind||x.field)?'，身份尚未核对':''}`;
 if(g.tool==='screen_history'&&x.indicators){
  const maps=g.metrics?.output?.Maps||{},facts=[];
  if('R028' in x.indicators)facts.push(`${(maps.ocid_tenderer_r028?.[x.project_id]||names).join('、')}存在相同报价`);
  if('R024' in x.indicators)facts.push(`${(maps.ocid_tenderer_r024?.[x.project_id]||names).join('、')}的报价接近中标价`);
  return `历史项目${x.project_id||'未标明'}：`+facts.join('；');
 }
 return '';
}
export function nextCheck(g:any){
 if(g.tool==='compare_documents'&&!g.findings_candidates?.length)return '查看文本比对记录和原文位置。';
 const actions:Record<string,string>={compare_documents:'核对相同片段的来源。',analyze_quote_pattern:'查看对应项目的报价及计价依据。',extract_and_link_entities:'核对同名人员身份、联系方式用途。',screen_history:'核对历史报价和参投记录。',screen_management_members:'核对人员身份及本次岗位。',screen_bid_handlers:'核对授权文件、办理人身份和授权范围。'};
 return actions[g.tool]||'对照原文核实该项记录。';
}
