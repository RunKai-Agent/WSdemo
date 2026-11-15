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
 const uploaded=await api.post(`/api/cases/${b}/files`,{multipart:{files:{name:'测试材料.txt',mimeType:'text/plain',buffer:Buffer.from('导航布局测试材料')}}});assert.ok(uploaded.ok());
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
 await page.locator('.project-nav [data-view=investigation]').click();await page.locator('#investigation-focus').fill('甲项目的调查疑点');
 await page.locator('#project-switcher').selectOption(b);await page.waitForFunction(()=>document.querySelector('.project-context')?.textContent?.includes('乙项目'));assert.equal(await page.locator('#investigation-focus').inputValue(),'');
 await page.locator('#project-switcher').selectOption(a);await page.waitForFunction(()=>document.querySelector('.project-context')?.textContent?.includes('甲项目'));assert.equal(await page.locator('#investigation-focus').inputValue(),'甲项目的调查疑点');
 await page.locator('.back-to-projects').click();assert.equal(await page.locator('.project-nav').count(),0);assert.equal(await page.locator('#page-title').textContent(),'调查项目');
 slowA=true;await page.locator(`[data-open="${a}"]`).click();await page.locator('#project-switcher').selectOption(b);await page.waitForFunction(()=>document.querySelector('.project-context')?.textContent?.includes('乙项目'));await pause(850);assert.match(await page.locator('.project-context').innerText(),/乙项目/);slowA=false;
 assert.equal(await page.locator('#workspace-main > .page-header').count(),1);assert.equal(await page.locator('#workspace-main > .page-body').count(),1);assert.ok((await page.locator('.material-name').boundingBox()).width>180);
 await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);assert.ok((await page.locator('.material-name').boundingBox()).width>160);
 for(const link of await page.locator('.project-nav-link').all()){const rect=await link.boundingBox();assert.ok(rect.x>=0&&rect.x+rect.width<=390)}
 await page.locator('.back-to-projects').click();const button=await page.locator(`[data-open="${b}"]`).boundingBox();assert.ok(button.x>=0&&button.x+button.width<=390);
 assert.deepEqual(errors,[]);console.log('PASS project navigation: login return, deep link, refresh, back/forward, keyboard skip, project drafts, slow response isolation, material layout, mobile project actions.');
}finally{if(browser)await browser.close();if(api)await api.dispose();if(server.exitCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r))}rmSync(root,{recursive:true,force:true})}
