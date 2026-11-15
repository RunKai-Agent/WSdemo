import {chromium,request} from 'playwright-core';
import {spawn} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

// Real project APIs in the existing isolated host. Authentication responses are
// UI fixtures, so this routing regression needs no private account or model API.
const project=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const root=mkdtempSync(join(tmpdir(),'project-navigation-'));
const port=Number(process.env.NAVIGATION_TEST_PORT||18788),base=`http://127.0.0.1:${port}`;
const pause=ms=>new Promise(r=>setTimeout(r,ms));
let browser,api;
const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.s9_test_server'],{cwd:project,env:{...process.env,S9_TEST_ROOT:root,S9_TEST_PORT:String(port),BIAOZHENG_TEST_FRONTEND_DIST:join(project,'frontend/dist')},stdio:'ignore'});
try{
 for(let n=0;n<100;n++){if(server.exitCode!==null)throw Error('isolated host exited');try{if((await fetch(base+'/api/health')).ok)break}catch{}if(n===99)throw Error('isolated host startup timeout');await pause(100)}
 api=await request.newContext({baseURL:base});
 const create=async name=>{const r=await api.post('/api/cases',{data:{name}});assert.ok(r.ok());return (await r.json()).id};
 const a=await create('导航测试甲项目'),b=await create('导航测试乙项目');
 const uploaded=await api.post(`/api/cases/${b}/files`,{multipart:{files:{name:'很长的项目材料名称用于验证分屏与手机换行不会挤出操作按钮以及预览面板的边界测试.txt',mimeType:'text/plain',buffer:Buffer.from('导航布局测试材料')}}});assert.ok(uploaded.ok());
 for(let n=0;n<16;n++){const r=await api.post(`/api/cases/${b}/files`,{multipart:{files:{name:n===15?'history.csv':`长材料名称-${n}.txt`,mimeType:'text/plain',buffer:Buffer.from(`独立滚动材料 ${n}`)}}});assert.ok(r.ok())}
 browser=await chromium.launch({executablePath:process.env.CHROME_BIN||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 let signedIn=false,slowA=false;
 await page.route('**/api/auth/session',r=>r.fulfill({json:{authenticated:signedIn,diagnostics:true,username:'导航验收',csrf_token:''}}));
 await page.route('**/api/auth/login',r=>{signedIn=true;return r.fulfill({json:{authenticated:true,diagnostics:true,username:'导航验收',csrf_token:''}})});
 await page.route('**/api/cases/**',async r=>{if(slowA&&new URL(r.request().url()).pathname.startsWith(`/api/cases/${a}`))await pause(650);await r.continue()});
 await page.goto(`${base}/#/projects/${a}/reports`);await page.locator('#login-user').fill('navigation-test');await page.locator('#login-password').fill('isolated-ui-fixture');await page.locator('#login-form button').click();
 await page.waitForFunction(()=>document.querySelector('#page-title')?.textContent==='调查报告');assert.match(await page.locator('.project-context').innerText(),/甲项目/);
 await page.reload();await page.waitForFunction(()=>document.querySelector('#page-title')?.textContent==='调查报告');
 await page.locator('.project-nav [data-view=documents]').click();await page.waitForFunction(()=>document.querySelector('#page-title')?.textContent==='项目材料');
 await page.goBack();await page.waitForFunction(()=>document.querySelector('#page-title')?.textContent==='调查报告');
 await page.goForward();await page.waitForFunction(()=>document.querySelector('#page-title')?.textContent==='项目材料');
 const hash=await page.evaluate(()=>location.hash);await page.locator('.skip-link').focus();await page.keyboard.press('Enter');assert.equal(await page.evaluate(()=>location.hash),hash);assert.equal(await page.evaluate(()=>document.activeElement.id),'workspace-main');
 await page.locator('.project-nav [data-view=investigation]').click();await page.locator('#investigation-ai-options > summary').click();await page.locator('#investigation-focus').fill('甲项目的调查疑点');
 await page.locator('#project-switcher').selectOption(b);await page.waitForFunction(()=>document.querySelector('.project-context')?.textContent?.includes('乙项目'));assert.equal(await page.locator('#investigation-focus').inputValue(),'');
 await page.locator('#project-switcher').selectOption(a);await page.waitForFunction(()=>document.querySelector('.project-context')?.textContent?.includes('甲项目'));assert.equal(await page.locator('#investigation-focus').inputValue(),'甲项目的调查疑点');
 assert.equal(await page.locator('.project-nav-link').count(),3);
 await page.locator('.investigation-tabs [data-view=relations]').click();assert.match(await page.evaluate(()=>location.hash),/investigation\/relations$/);assert.equal(await page.locator('.project-nav [data-view=investigation]').getAttribute('aria-current'),'page');
 await page.reload();await page.locator('.investigation-tabs [data-view=relations][aria-current=page]').waitFor();await page.goBack();await page.locator('#investigation-ai-options > summary').waitFor();if(!await page.locator('#investigation-ai-options').evaluate(el=>el.open))await page.locator('#investigation-ai-options > summary').click();await page.locator('#investigation-focus').waitFor();
 await page.goto(`${base}/#/projects/${a}/relations`);await page.locator('.investigation-tabs [data-view=relations][aria-current=page]').waitFor();
 await page.locator('.back-to-projects').click();assert.equal(await page.locator('.project-nav').count(),0);assert.equal(await page.locator('#page-title').textContent(),'调查项目');
 slowA=true;await page.locator(`[data-open="${a}"]`).click();await page.locator('#project-switcher').selectOption(b);await page.waitForFunction(()=>document.querySelector('.project-context')?.textContent?.includes('乙项目'));await pause(850);assert.match(await page.locator('.project-context').innerText(),/乙项目/);slowA=false;
 assert.equal(await page.locator('#workspace-main > .page-header').count(),1);assert.equal(await page.locator('#workspace-main > .page-body').count(),1);assert.ok((await page.locator('.material-name').first().boundingBox()).width>180);
 const list=page.locator('.material-list');assert.equal(await list.evaluate(el=>getComputedStyle(el).overflowY),'auto');assert.ok(await list.evaluate(el=>el.scrollHeight>el.clientHeight));
 const sidebar=await page.locator('.materials-sidebar').boundingBox(),preview=await page.locator('.materials-preview').boundingBox();assert.ok(sidebar.x+sidebar.width<=preview.x);
 const chosen=page.locator('[data-file]').nth(10);const fileId=await chosen.getAttribute('data-file');await chosen.click();await page.locator('.preview-text').waitFor();
 const beforeCollapse=await page.locator('.materials-preview').boundingBox();await page.locator('#collapse-materials').click();assert.equal(await page.locator('.materials-sidebar').isVisible(),true);assert.equal(await list.isVisible(),false);assert.equal(await page.locator('#collapse-materials').textContent(),'展开清单');assert.deepEqual(await page.locator('.materials-preview').boundingBox(),beforeCollapse);await page.locator('#collapse-materials').click();assert.equal(await chosen.getAttribute('aria-current'),'true');
 await page.reload();await page.locator('.preview-text').waitFor();assert.equal(await page.locator(`[data-file="${fileId}"]`).getAttribute('aria-current'),'true');
 for(const width of [1000,727,645]){await page.setViewportSize({width,height:900});const mediumList=await page.locator('.materials-sidebar').boundingBox(),mediumPreview=await page.locator('.materials-preview').boundingBox();assert.ok(mediumList.x+mediumList.width<=mediumPreview.x);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);assert.ok((await page.locator('.material-name').first().boundingBox()).width>160);await page.evaluate(async()=>{scrollTo(0,0);await new Promise(requestAnimationFrame);await new Promise(requestAnimationFrame)});await page.screenshot({path:`/private/tmp/ws-materials-${width}.png`,fullPage:false})}
 // First/last menu actions remain inside the scrollable list at split width.
 const files=(await (await api.get(`/api/cases/${b}`)).json()).files;
 for(const file of [files[0],files.at(-1)])assert.ok((await api.put(`/api/cases/${b}/files/${file.id}/role`,{data:{role:'history',bidder_id:''}})).ok());
 await page.reload();await page.locator('.material-list').waitFor();await page.setViewportSize({width:727,height:680});
 assert.equal(await page.locator('.workspace-brand').evaluate(el=>el.tagName),'DIV');
 assert.ok(Math.abs((await page.locator('.materials-sidebar').boundingBox()).y-(await page.locator('.reader').boundingBox()).y)<1);
 for(const menuWidth of [727,1440,390]){
  await page.setViewportSize({width:menuWidth,height:680});if(menuWidth===390)await page.locator('#back-to-materials').click();
 for(const index of [0,files.length-1]){
  const row=page.locator('.material-row').nth(index),trigger=row.locator('summary'),action=row.getByRole('button',{name:'修改材料信息'});
  await trigger.scrollIntoViewIfNeeded();await trigger.focus();const closedPosition=await trigger.evaluate(el=>{const a=el.getBoundingClientRect(),b=el.closest('.material-row').getBoundingClientRect();return {x:a.x-b.x,y:a.y-b.y}});await page.keyboard.press('Enter');await action.scrollIntoViewIfNeeded();assert.deepEqual(await trigger.evaluate(el=>{const a=el.getBoundingClientRect(),b=el.closest('.material-row').getBoundingClientRect();return {x:a.x-b.x,y:a.y-b.y}}),closedPosition);assert.notEqual(await trigger.locator('span').evaluate(el=>getComputedStyle(el).transform),'none');
  const rect=await action.boundingBox(),bounds=await list.boundingBox();assert.ok(rect.x>=bounds.x&&rect.x+rect.width<=bounds.x+bounds.width&&rect.y>=bounds.y&&rect.y+rect.height<=bounds.y+bounds.height);
  assert.equal(await page.evaluate(({x,y})=>document.elementFromPoint(x,y)?.tagName,{x:rect.x+rect.width/2,y:rect.y+rect.height/2}),'BUTTON');
  await trigger.focus();await page.keyboard.press('Tab');assert.equal(await action.evaluate(el=>el===document.activeElement),true);await trigger.focus();await page.keyboard.press('Enter');assert.equal(await action.isVisible(),false);
 }
 }
 assert.equal(await page.locator('.material-row').nth(1).locator('.material-menu').count(),0);
 await page.locator('.material-row').last().locator('summary').click();await page.locator('.material-row').last().getByRole('button',{name:'修改材料信息'}).click();await page.locator('#role-dialog').waitFor({state:'visible'});await page.locator('#role-cancel').click();
 await page.setViewportSize({width:727,height:680});await page.locator(`[data-file="${fileId}"]`).click();
 await page.setViewportSize({width:390,height:844});await page.locator('#back-to-materials').click();assert.equal(await page.locator('.materials-sidebar').isVisible(),true);assert.equal(await page.locator('.materials-preview').isVisible(),false);await page.locator(`[data-file="${fileId}"]`).click();assert.equal(await page.locator('.materials-sidebar').isVisible(),false);await page.locator('.preview-text').waitFor();await page.reload();await page.locator('#back-to-materials').waitFor();assert.equal(await page.locator('.materials-sidebar').isVisible(),false);await page.locator('#back-to-materials').click();
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);assert.ok((await page.locator('.material-name').first().boundingBox()).width>160);
 for(const link of await page.locator('.project-nav-link').all()){const rect=await link.boundingBox();assert.ok(rect.x>=0&&rect.x+rect.width<=390)}
 await page.locator('.back-to-projects').click();const button=await page.locator(`[data-open="${b}"]`).boundingBox();assert.ok(button.x>=0&&button.x+button.width<=390);
 // A bounded UI result fixture exercises the actual application router without model work.
 const routedResult={snapshot_key:'navigation-result-v1',material_revision:1,results:[{tool:'extract_and_link_entities',status:'ok',inputs:{},metrics:{},findings_candidates:[{id:'nav-phone',kind:'联系电话',value:'138****5678',subjects:['甲','乙'],sources:['nav-a','nav-b']}],evidence_ids:['nav-a','nav-b']}],assessment:{issues:[]},presentation:{issues:[],clues:[{id:'nav-clue',group_index:0,candidate_index:0,summary:'联系电话线索'}],tasks:[],candidate_records:[],person_tasks:[]}};
 await page.route(`**/api/cases/${a}/screen/latest`,r=>r.fulfill({json:{result:routedResult,stale:false}}));
 await page.goto(`${base}/#/projects/${a}/investigation`);await page.locator('[data-investigation-select]').waitFor();
 assert.equal(await page.locator('.investigation-detail').count(),0);await page.locator('[data-group-filter]').selectOption('extract_and_link_entities');
 const row=page.locator('[data-investigation-select="clues:nav-clue"]'),href=await row.getAttribute('href');assert.match(href,/results\/navigation-result-v1/);await page.setViewportSize({width:727,height:680});await row.click();await page.locator('[data-investigation-heading]').waitFor();assert.ok(await page.locator('.investigation-detail').evaluate(el=>Math.abs(el.getBoundingClientRect().top)<=20));
 assert.equal(await page.locator('[data-investigation-list]').count(),0);assert.equal(await page.locator('#investigation-ai-options').count(),0);assert.equal(await page.locator('#page-title').count(),0);
 await page.reload();await page.locator('[data-investigation-heading]').waitFor();assert.match(await page.locator('[data-investigation-heading]').innerText(),/138/);
 await page.locator('[data-investigation-back]').click();await row.waitFor();assert.equal(await page.locator('[data-group-filter]').inputValue(),'extract_and_link_entities');assert.equal(await row.evaluate(el=>document.activeElement===el),true);
 await page.goBack();await page.locator('[data-investigation-heading]').waitFor();await page.goForward();await row.waitFor();assert.equal(await row.evaluate(el=>document.activeElement===el),true);
 await page.goto(`${base}/#/projects/${a}/investigation/results/expired/clues%3Anav-clue`);await page.locator('[data-investigation-heading]').waitFor();assert.match(await page.locator('[data-investigation-heading]').innerText(),/无法打开/);assert.equal(await page.locator('[data-card-fact]').count(),0);
 assert.deepEqual(errors,[]);console.log('PASS project navigation: login return, deep link, refresh, back/forward, keyboard skip, project drafts, slow response isolation, material split at 1440/1000/727/645; first/last inline menus at 727×680/1440/390; keyboard and real action; stable collapse, independent list scroll, collapse/reopen, file selection and refresh, relations deep links, mobile reader return and project actions.');
}finally{if(browser)await browser.close();if(api)await api.dispose();if(server.exitCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r))}rmSync(root,{recursive:true,force:true})}
