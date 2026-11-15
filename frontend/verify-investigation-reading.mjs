import ts from 'typescript';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve} from 'node:path';
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';
const root=resolve(import.meta.dirname,'..'),cache=new Map(),out=mkdtempSync(resolve(tmpdir(),'investigation-reading-'));mkdirSync(out,{recursive:true});
function moduleURL(name){if(cache.has(name))return cache.get(name);let text=ts.transpileModule(readFileSync(resolve(root,'frontend/src',name+'.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;text=text.replace(/from ['"]\.\/([^'"]+)['"]/g,(_,dep)=>'from '+JSON.stringify(moduleURL(dep)));const url='data:text/javascript;base64,'+Buffer.from(text).toString('base64');cache.set(name,url);return url}
// Independent synthetic fixture: never reads the user's case database.
const parties=[{side:'a',bidder:'甲',file_name:'甲报价.csv'},{side:'b',bidder:'乙',file_name:'乙报价.csv'}];
const rows=Array.from({length:6},(_,i)=>({status:'valid',price_basis:'unit_price',a_amount:String((i+1)*100),b_amount:String((i+1)*102),ratio_match:true,a_source:'a'+i,b_source:'b'+i}));
const groups=[{tool:'compare_documents',status:'ok',inputs:{a:'a',b:'b'},metrics:{},findings_candidates:[],evidence_ids:[]},
 {tool:'analyze_quote_pattern',status:'ok',inputs:{a:'qa',b:'qb'},contract:{parties},metrics:{valid_count:6,ratio_median:'1.02',ratio_share:1,items:rows},findings_candidates:[{patterns:['固定比例'],items:rows}],evidence_ids:['a0','b0']},
 {tool:'extract_and_link_entities',status:'ok',inputs:{},metrics:{},findings_candidates:[{kind:'联系电话',value:'138****5678',subjects:['甲','乙'],sources:['phone-a','phone-b']}],evidence_ids:['phone-a','phone-b']},
 {tool:'screen_history',status:'ok',inputs:{file_id:'history'},metrics:{output:{Maps:{ocid_tenderer_r028:{H1:['B','C']},ocid_tenderer_r024:{H1:['A','B']}}}},findings_candidates:[{project_id:'H1',indicators:{R024:.01,R028:1},subjects:['A','B','C'],sources:['h1']}],evidence_ids:['h1']}];
const clues=groups.flatMap((g,group_index)=>g.findings_candidates.map((x,candidate_index)=>({id:'clue-'+group_index+'-'+candidate_index,group_index,candidate_index,summary:'旧版线索说明',evidence_ids:g.evidence_ids})));
const result={material_revision:1,results:groups,assessment:{issues:[]},presentation:{issues:[],clues,tasks:[],candidate_records:[],person_tasks:[]}};
const {candidateSentence}=await import(moduleURL('investigation_copy'));
const quote=result.results.find(g=>g.tool==='analyze_quote_pattern'),item=quote.findings_candidates[0];
assert.equal(candidateSentence(quote,item),'6个可比项目中，乙的单价每项都比甲高2%');
const changed=structuredClone(quote);changed.metrics.items.find(r=>r.status==='valid').b_amount='102.001';assert.ok(!candidateSentence(changed,item).includes('每项都'));
const lower=structuredClone(quote);lower.metrics.ratio_median='0.98';for(const row of lower.metrics.items.filter(r=>r.status==='valid'))row.b_amount=String(Number(row.a_amount)*.98);assert.match(candidateSentence(lower,item),/比甲低2%/);
const equal=structuredClone(quote);equal.metrics.ratio_median='1';for(const row of equal.metrics.items.filter(r=>r.status==='valid'))row.b_amount=row.a_amount;assert.match(candidateSentence(equal,item),/每项都与甲相同/);
const unconfirmed=structuredClone(quote);for(const row of unconfirmed.metrics.items)row.price_basis='';assert.ok(!candidateSentence(unconfirmed,item).includes('单价'));
const browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<main style="max-width:1180px;margin:auto;padding:16px"><div id="root"></div></main>');
 for(const path of ['frontend/node_modules/@tabler/core/dist/css/tabler.min.css','frontend/src/workspace.css','frontend/src/investigation.css'])await page.addStyleTag({path:resolve(root,path)});
 await page.evaluate(async({url,result})=>{const {ScreenResults}=await import(url);const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));window.calls=[];window.renderer=new ScreenResults(esc,id=>window.calls.push(id),()=>{},()=>{},()=>{});document.querySelector('#root').innerHTML=window.renderer.html(result,[]);window.renderer.bind()}, {url:moduleURL('screen_results'),result});
 assert.ok((await page.locator('[data-business-assessment]').innerText()).includes('6个可比项目中，乙的单价每项都比甲高2%'));
 assert.ok((await page.locator('[data-business-assessment]').innerText()).includes('联系电话均为138****5678'));
 assert.ok((await page.locator('[data-business-assessment]').innerText()).includes('B、C存在相同报价'));
 assert.equal(await page.locator('[data-check-records]').isVisible(),true);
 const columns=page.locator('.investigation-record-columns').first();assert.equal(await columns.evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length),2);
 const sourceList=page.locator('[data-group-key]').nth(1).locator('details').filter({has:page.locator('summary', {hasText:'原文来源'})});await sourceList.locator('summary').click();await sourceList.locator('[data-evidence]').first().click();assert.equal((await page.evaluate(()=>window.calls)).length,1);
 await page.screenshot({path:resolve(out,'investigation-desktop.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);assert.equal(await columns.evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length),1);
 await page.screenshot({path:resolve(out,'investigation-mobile.png'),fullPage:true});
 assert.deepEqual(errors,[]);writeFileSync(resolve(out,'investigation-checks.json'),JSON.stringify({status:'pass',syntheticFixture:true,exactRatio:true,toleranceNotExact:true,lowerPrice:true,equalPrice:true,unconfirmedPriceBasis:true,historySubjects:true,evidenceNavigation:true,desktopColumns:true,mobile390:true,pageErrors:errors},null,2));console.log('PASS investigation reading, exact decimal evidence, synthetic saved snapshot replay, source action, desktop and 390px.');
}finally{await browser.close()}
