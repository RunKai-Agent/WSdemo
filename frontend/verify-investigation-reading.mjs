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
 {tool:'extract_and_link_entities',status:'ok',inputs:{},metrics:{},findings_candidates:[{id:'phone-one',kind:'联系电话',value:'138****5678',subjects:['甲','乙'],sources:['phone-a','phone-b']},{id:'phone-two',kind:'联系电话',value:'139****4321',subjects:['丙','丁'],sources:['phone-c','phone-d']}],evidence_ids:['phone-a','phone-b']},
 {tool:'screen_history',status:'ok',inputs:{file_id:'history'},metrics:{output:{Maps:{ocid_tenderer_r028:{H1:['B','C']},ocid_tenderer_r024:{H1:['A','B']}}}},findings_candidates:[{project_id:'H1',indicators:{R024:.01,R028:1},subjects:['A','B','C'],sources:['h1']}],evidence_ids:['h1']}];
const clues=groups.flatMap((g,group_index)=>g.findings_candidates.map((x,candidate_index)=>({id:'clue-'+group_index+'-'+candidate_index,group_index,candidate_index,summary:'旧版线索说明',evidence_ids:x.sources||g.evidence_ids})));
const result={snapshot_key:'synthetic-investigation-v1',material_revision:1,results:groups,assessment:{issues:[]},presentation:{issues:[],clues,tasks:[],candidate_records:[],person_tasks:[]}};
const {candidateSentence}=await import(moduleURL('investigation_copy'));
const quote=result.results.find(g=>g.tool==='analyze_quote_pattern'),item=quote.findings_candidates[0];
assert.equal(candidateSentence(quote,item),'6个可比项目中，乙的单价每项都比甲高2%');
const changed=structuredClone(quote);changed.metrics.items.find(r=>r.status==='valid').b_amount='102.001';assert.ok(!candidateSentence(changed,item).includes('每项都'));
const lower=structuredClone(quote);lower.metrics.ratio_median='0.98';for(const row of lower.metrics.items.filter(r=>r.status==='valid'))row.b_amount=String(Number(row.a_amount)*.98);assert.match(candidateSentence(lower,item),/比甲低2%/);
const equal=structuredClone(quote);equal.metrics.ratio_median='1';for(const row of equal.metrics.items.filter(r=>r.status==='valid'))row.b_amount=row.a_amount;assert.match(candidateSentence(equal,item),/每项都与甲相同/);
const unconfirmed=structuredClone(quote);for(const row of unconfirmed.metrics.items)row.price_basis='';assert.ok(!candidateSentence(unconfirmed,item).includes('单价'));
const reverse=structuredClone(quote);reverse.metrics.ratio_median='0.9803921568627451';for(const row of reverse.metrics.items){[row.a_amount,row.b_amount]=[row.b_amount,row.a_amount]};assert.match(candidateSentence(reverse,item),/每项都比甲低约1\.9608%/);
const tiny=structuredClone(quote);tiny.metrics.ratio_median='1.000000000001';for(const row of tiny.metrics.items){row.a_amount='100';row.b_amount='100.0000000001'};assert.match(candidateSentence(tiny,item),/每项都比甲高1\.000E-10%/);assert.ok(!candidateSentence(tiny,item).includes('高0%'));
const near=structuredClone(reverse);near.metrics.items[0].b_amount='100.001';assert.ok(!candidateSentence(near,item).includes('每项都'));
const browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<main style="max-width:1180px;margin:auto;padding:16px"><div id="root"></div></main>');
 for(const path of ['static/design-tokens.css','frontend/node_modules/@tabler/core/dist/css/tabler.min.css','frontend/src/workspace.css','frontend/src/investigation.css'])await page.addStyleTag({path:resolve(root,path)});
 await page.evaluate(async({url,result})=>{
  const {ScreenResults}=await import(url);const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  history.replaceState(null,'','#/projects/fixture/investigation');window.calls=[];window.fixture=result;
  window.findings=[{id:'version-one',finding_id:'finding-one',kind:'extract_and_link_entities',detail:{id:'phone-one'},evidence_ids:['phone-a','phone-b'],reviews:[]}];
  window.newRenderer=()=>{const r=new ScreenResults(esc,id=>window.calls.push('source:'+id),()=>{},()=>{},()=>{},undefined,{review:id=>{window.findings[0].reviews.push({decision:'confirmed',note:'合成复核意见'});window.draw()},history:id=>window.calls.push('history:'+id),personnel:()=>{},archive:()=>window.calls.push('archive')});r.reset('fixture');return r};
  window.renderer=window.newRenderer();window.draw=(next=window.fixture)=>{window.fixture=next;window.renderer.setFindings(window.findings);document.querySelector('#root').innerHTML=window.renderer.html(next,[]);window.renderer.bind();window.renderer.restore()};window.addEventListener('hashchange',()=>window.draw());window.draw();
 },{url:moduleURL('screen_results'),result});
 const detail=page.locator('.investigation-detail'),list=page.locator('[data-investigation-list]');
 const select=async key=>{await page.locator('[data-investigation-select="'+key+'"]').click();await detail.waitFor()};
 const back=async()=>{await page.locator('[data-investigation-back]').click();await list.waitFor()};
 assert.equal(await detail.count(),0);assert.equal(await list.isVisible(),true);
 assert.equal(await page.locator('[data-investigation-select]').first().evaluate(el=>el.tagName),'A');
 await select('clues:clue-1-0');assert.match(await detail.innerText(),/6个可比项目中，乙的单价每项都比甲高2%/);assert.equal(await list.count(),0);assert.equal(await detail.locator('[data-entry-quotes]').count(),1);
 await back();await select('clues:clue-2-0');assert.match(await detail.innerText(),/138\*\*\*\*5678/);assert.ok(!(await detail.innerText()).includes('139****4321'));
 await detail.locator('[data-evidence="phone-a"]').first().click();assert.equal((await page.evaluate(()=>window.calls)).at(-1),'source:phone-a');
 await detail.locator('[data-version-review]').click();assert.match(await detail.innerText(),/确认线索.*合成复核意见/);
 await detail.locator('[data-version-history]').click();assert.equal((await page.evaluate(()=>window.calls)).at(-1),'history:finding-one');
 await back();assert.match(await page.locator('[data-investigation-select="clues:clue-2-0"]').innerText(),/人工复核：确认线索/);
 await page.locator('[data-group-filter]').selectOption('extract_and_link_entities');await select('clues:clue-2-1');const copied=await page.evaluate(()=>location.hash);
 assert.ok(copied.includes('/results/synthetic-investigation-v1/'));assert.ok(copied.includes('filter='));assert.equal(await page.locator('[data-investigation-next]').count(),0);
 await page.locator('[data-investigation-prev]').click();await page.waitForFunction(()=>document.querySelector('[data-investigation-heading]')?.textContent.includes('138'));
 await page.goBack();await page.waitForFunction(()=>document.querySelector('[data-investigation-heading]')?.textContent.includes('139'));
 await page.goForward();await page.waitForFunction(()=>document.querySelector('[data-investigation-heading]')?.textContent.includes('138'));
 await page.evaluate(hash=>{location.hash=hash},copied);await page.waitForFunction(()=>document.querySelector('[data-investigation-heading]')?.textContent.includes('139'));
 await page.evaluate(()=>{window.renderer=window.newRenderer();window.draw(structuredClone(window.fixture))});assert.match(await detail.innerText(),/139\*\*\*\*4321/);
 await back();assert.equal(await page.locator('[data-group-filter]').inputValue(),'extract_and_link_entities');await page.locator('[data-investigation-clear-filter]').click();
 for(const width of [1440,726,645,554,390]){await page.setViewportSize({width,height:844});await select('clues:clue-2-1');assert.equal(await list.count(),0);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'overflow '+width);await page.screenshot({path:resolve(out,'investigation-'+width+'.png'),fullPage:true});await back();assert.equal(await detail.count(),0)}
 await page.evaluate(()=>{const many=structuredClone(window.fixture);many.snapshot_key='long-list';many.presentation.clues=Array.from({length:30},(_,i)=>({...many.presentation.clues[0],id:'long-'+i}));window.draw(many)});
 const group=page.locator('[data-open-key="list:clues"]');assert.equal(await group.locator('[data-investigation-select]').count(),10);await group.locator('[data-to="1"]').click();
 await select('clues:long-16');await back();assert.equal(await page.locator('[data-investigation-select="clues:long-16"]').count(),1);assert.equal(await page.locator('[data-investigation-select="clues:long-16"]').getAttribute('aria-current'),'true');
 await select('clues:long-19');await page.locator('[data-investigation-next]').click();await page.waitForFunction(()=>location.hash.includes('long-20'));await back();assert.equal(await page.locator('[data-investigation-select="clues:long-20"]').count(),1);
 await page.evaluate(()=>{location.hash='#/projects/fixture/investigation/results/long-list/clues%3Along-26'});await detail.waitFor();await back();assert.equal(await page.locator('[data-investigation-select="clues:long-26"]').count(),1);
 await page.evaluate(()=>{location.hash='#/projects/fixture/investigation/results/expired/clues%3Along-16'});await page.getByRole('alert').waitFor();assert.equal(await detail.locator('[data-card-fact]').count(),0);await back();
 await page.evaluate(()=>{window.draw({results:[],assessment:{issues:[]},presentation:{issues:[],clues:[],tasks:[]}})});assert.equal(await page.locator('[data-investigation-select]').count(),0);assert.equal(await detail.count(),0);
 assert.deepEqual(errors,[]);writeFileSync(resolve(out,'investigation-checks.json'),JSON.stringify({status:'pass',syntheticFixture:true,fullPageRoutes:true,realLinks:true,filteredPreviousNext:true,backForward:true,copiedLinkAndRendererReload:true,reviewStatus:true,listPagination:true,staleLinkRejected:true,widths:[1440,726,645,554,390],pageErrors:errors},null,2));console.log('PASS investigation reading: '+out);
}finally{await browser.close()}
