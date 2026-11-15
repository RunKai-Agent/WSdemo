import ts from 'typescript';
import {readFileSync,mkdirSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {chromium} from 'playwright-core';
import assert from 'node:assert/strict';
const root=resolve(import.meta.dirname,'..'),out=resolve(root,'artifacts/workbench-theme/deep');mkdirSync(out,{recursive:true});
const source=readFileSync(resolve(root,'frontend/src/main.ts'),'utf8'),ast=ts.createSourceFile('main.ts',source,ts.ScriptTarget.Latest,true);
const wanted=['relations','reportsView','renderAgentPanel','eventText','openVersionReview','openVersionHistory','openReviewArchive','openEvidence','openQuoteReview','showImageHighlight'];
const funcs=ast.statements.filter(n=>ts.isFunctionDeclaration(n)&&wanted.includes(n.name?.text)).map(n=>n.getText(ast)).join('\n');
const prelude=`const selected='synthetic';const diagnostics=false;const toolNames={};const toolLabels={};const skillLabels={};const decisionLabels={confirmed:'确认线索',excluded:'排除线索',needs_more:'需要补充'};const agentStatus={completed:'调查完成',failed:'执行失败',waiting_input:'等待补充材料'};const agentEvents=[];let versionFindings=[];let reportList=[];let detail;let screen;let agentRun;const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const title=()=>'';const readable=(data)=>'<dl class="readable-fields"><div><dt>记录内容</dt><dd>'+esc(JSON.stringify(data))+'</dd></div></dl>';const toast=e=>{throw Error(e)};const api=async(path,init)=>{if(init?.method)throw Error('Visual check cannot write');return window.fixtureApi(path)};`;
const compiled=ts.transpileModule(prelude+funcs+`;window.deep={${wanted.join(',')},set:v=>{({detail,screen,agentRun,reportList,versionFindings}=v)}}`,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try{
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<base href="http://synthetic.local/"><main class="workspace-content"><div id="root" class="container-xl"></div></main><dialog id="evidence-dialog" class="app-dialog"><div id="evidence-content"></div><button id="evidence-close" class="btn mt-3">关闭</button></dialog>');
 for(const p of ['frontend/node_modules/@tabler/core/dist/css/tabler.min.css','static/design-tokens.css','frontend/src/workspace.css','frontend/src/investigation.css'])await page.addStyleTag({content:readFileSync(resolve(root,p),'utf8').replace(/@import[^;]+;/g,'')});
 await page.addScriptTag({content:compiled});
 await page.evaluate(()=>{
 const file={id:'image',name:'合成报价扫描.png',kind:'.png',role:'quote',bidder_id:'甲'};
 window.deep.set({detail:{case:{name:'合成调查项目'},files:[file],model_ready:false},screen:{material_revision:2,results:[{tool:'extract_and_link_entities',status:'ok',metrics:{entities:[{bidder_id:'甲建设有限公司'},{bidder_id:'乙建筑有限公司'}],links:[{subjects:['甲建设有限公司','乙建筑有限公司'],kind:'phone',value:'138****5678',interpretation:'联系方式一致',sources:['source']}]} }]},agentRun:{status:'waiting_input',model_calls:2,tool_calls:4},reportList:[{id:'report',material_revision:2,created_at:'2026-11-15T10:00:00Z'}],versionFindings:[{finding_id:'finding',material_revision:1,stale:true,detail:{title:'历史联系信息重复'},reviews:[{note:'已核对原文'}]}]});
 window.fixtureApi=path=>path.includes('/versions')?{versions:[{material_revision:1,status:'candidate',detail:{subject:'合成企业',observation:'联系方式重复，需核实'},reviews:[{decision:'needs_more',note:'待补充证明材料',created_at:'2026-11-15'}]}]}:path.includes('ocr-quote-sources')?{sources:[{evidence_id:'source',text:'清单编码 001 单价 100 元',location:{bbox:[.1,.1,.7,.2]}}]}:{file_id:'image',excerpt:'合成报价清单：单价 100 元。',source_location:{page:1,bbox:[.1,.1,.7,.2]}};
 document.querySelector('#evidence-close').onclick=()=>document.querySelector('dialog').close();
 });
 await page.route('**/api/files/image/image-preview',route=>route.fulfill({status:200,contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="960"><rect width="720" height="960" fill="white"/><text x="72" y="145" font-size="28">合成报价 100 元</text></svg>'}));
 const checks=[];
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:900});
  for(const [name,open] of [
   ['relations',()=>window.deep.relations()],['reports',()=>window.deep.reportsView()],['ai-waiting',()=>window.deep.renderAgentPanel()]
  ]){await page.evaluate(fn=>document.querySelector('#root').innerHTML=eval('('+fn+')')(),open.toString());assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,name+' page overflow');await page.screenshot({path:resolve(out,`${name}-${width}.png`),fullPage:true});checks.push(name+'-'+width)}
  for(const [name,method,arg] of [['review','openVersionReview','v'],['history','openVersionHistory','finding'],['archive','openReviewArchive',null],['quote','openQuoteReview','image'],['image-evidence','openEvidence','source']]){
   await page.evaluate(async({method,arg})=>{document.querySelector('#root').innerHTML='';await window.deep[method](arg)},{method,arg});
   assert.equal(await page.locator('#evidence-dialog').isVisible(),true,name);
   assert.equal(await page.locator('#evidence-dialog').evaluate(el=>el.scrollWidth>el.clientWidth+1),false,name+' dialog overflow at '+width);
   if(await page.locator('.image-preview-page img').count())await page.locator('.image-preview-page img').evaluate(img=>img.decode());
   await page.screenshot({path:resolve(out,`${name}-${width}.png`),fullPage:true});
   if(name==='image-evidence'){await page.locator('.image-zoom').fill('200');assert.equal(await page.locator('.image-preview-page').evaluate(el=>el.style.width),'200%');assert.equal(await page.locator('#evidence-dialog').evaluate(el=>el.scrollWidth>el.clientWidth+1),false,'zoom containment '+width)}
   await page.keyboard.press('Escape');assert.equal(await page.locator('#evidence-dialog').isVisible(),false);checks.push(name+'-'+width);
  }
 }
 assert.deepEqual(errors,[]);writeFileSync(resolve(out,'checks.json'),JSON.stringify({status:'pass',syntheticFixture:true,realRenderingFunctions:true,noDataWrites:true,checks,pageErrors:errors},null,2));console.log('PASS deep theme: '+out);
}finally{await browser.close()}
