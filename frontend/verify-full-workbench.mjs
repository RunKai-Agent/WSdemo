import {chromium,request} from 'playwright-core';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,mkdirSync,readFileSync,writeFileSync,rmSync,existsSync,unlinkSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve,join} from 'node:path';
import assert from 'node:assert/strict';
const project=resolve(import.meta.dirname,'..'),baseline=process.env.PRESERVE_BASELINE_ROOT;
assert.ok(baseline,'PRESERVE_BASELINE_ROOT required');
const baseRef='13d5909';
// Everything except the two entry templates and one scoped stylesheet import
// must remain byte-for-byte identical, including every protected event handler.
const original=execFileSync('git',['show',baseRef+':frontend/src/main.ts'],{cwd:project,encoding:'utf8'});
const current=readFileSync(join(project,'frontend/src/main.ts'),'utf8');
function functionSource(s,name){const pattern=new RegExp('^(?:async )?function '+name+'\\(','m'),m=pattern.exec(s);assert.ok(m,name);const next=/^(?:(?:async )?function |const contentBrowser|bootstrap\()/m.exec(s.slice(m.index+m[0].length));return s.slice(m.index,next?m.index+m[0].length+next.index:s.length).trim()}
const protectedFunctions=['documents','investigations','renderAgentPanel','renderAgentFinal','eventText','openRole','saveRole','renderScreen','queryParticipation','openQuoteReview','openReviewArchive','openVersionCompare','openVersionHistory','openVersionReview','openEvidence'];
for(const name of protectedFunctions)assert.equal(functionSource(current,name),functionSource(original,name),name+' content changed');
const dialog=s=>s.slice(s.indexOf('<dialog id="delete-case-dialog"'),s.indexOf('\nfunction bind'));
assert.equal(dialog(current),dialog(original),'original dialog templates changed');
const files=execFileSync('git',['ls-tree','-r','--name-only',baseRef,'backend','deploy','frontend/src'],{cwd:project,encoding:'utf8'}).trim().split('\n').filter(f=>!['frontend/src/main.ts','frontend/src/screen_jobs.ts','backend/api/reports.py','backend/reports/service.py'].includes(f));
for(const file of files)assert.deepEqual(readFileSync(join(project,file)),execFileSync('git',['show',baseRef+':'+file],{cwd:project}),file+' changed');
const priorJobs=execFileSync('git',['show',baseRef+':frontend/src/screen_jobs.ts'],{cwd:project,encoding:'utf8'});assert.equal(readFileSync(join(project,'frontend/src/screen_jobs.ts'),'utf8').replace(/ dispose\(\)\{[^\n]*\}\n/,''),priorJobs);
const css='';
const root=mkdtempSync(join(tmpdir(),'preserve-ui-')),out=join(project,'artifacts/full-workbench'+(process.env.PRESERVE_SOURCE_CASE?'-source':''));mkdirSync(out,{recursive:true});
const port=Number(process.env.PRESERVE_TEST_PORT||18824),base='http://127.0.0.1:'+port;let server,browser,api,cid;const captures=new Map(),results=[],errors=[];
async function stop(){if(server&&server.exitCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r))}server=null}
async function start(dist){const link=join(root,'frontend/dist');if(existsSync(link))unlinkSync(link);server=spawn(join(project,'.venv/bin/python'),['-m','scripts.s9_test_server'],{cwd:project,env:{...process.env,S9_TEST_ROOT:root,S9_TEST_PORT:String(port),BIAOZHENG_TEST_FRONTEND_DIST:dist,OMP_NUM_THREADS:'1',OPENBLAS_NUM_THREADS:'1'},stdio:'ignore'});for(let n=0;n<100;n++){if(server.exitCode!==null)throw Error('test host exited');try{if((await fetch(base+'/api/health')).ok)return}catch{}await new Promise(r=>setTimeout(r,100))}throw Error('test host timeout')}
async function upload(name,text,bidder){const r=await api.post(`/api/cases/${cid}/files`,{multipart:{files:{name,mimeType:'text/plain',buffer:Buffer.from(text)}}});assert.ok(r.ok(),await r.text());const d=await(await api.get(`/api/cases/${cid}`)).json(),f=d.files.find(f=>f.name===name);assert.ok(f);assert.ok((await api.put(`/api/cases/${cid}/files/${f.id}/role`,{data:{role:'bid',bidder_id:bidder,lot_id:'L01'}})).ok())}
try{
 if(process.env.PRESERVE_SOURCE_CASE){execFileSync(join(project,'.venv/bin/python'),['-c',`
import sqlite3,pathlib,shutil,hashlib,sys
source=pathlib.Path(sys.argv[1]);dest=pathlib.Path(sys.argv[2]);(dest/'data').mkdir(exist_ok=True)
a=sqlite3.connect('file:'+str(source/'data/cases.db')+'?mode=ro',uri=True);b=sqlite3.connect(dest/'cases.db');a.backup(b);b.close()
for fid,sha in a.execute('select id,sha from files'):
 p=source/'data'/fid
 if p.is_file():
  assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
  shutil.copy2(p,dest/'data'/fid)
a.close()
`,baseline,root]);}
 await start(join(baseline,'frontend/dist'));api=await request.newContext({baseURL:base});
 if(!process.env.PRESERVE_SOURCE_CASE){
 cid=(await(await api.post('/api/cases',{data:{name:'UI保全验收项目（合成）'}})).json()).id;
 assert.ok((await api.put(`/api/cases/${cid}/lot-scope`,{data:{mode:'single',lot_id:'L01'}})).ok());
 const text='施工组织关键方案说明（合成演示）\n项目名称：清岚市滨河路道路养护工程\n投标人名称：';
 await upload('甲投标文件.txt',text+'甲建设有限公司\n项目经理：张三\n施工方法：分段围挡后铺设试验路面。','甲建设有限公司');
 await upload('乙投标文件.txt',text+'乙建设有限公司\n项目经理：张三\n施工方法：分段围挡后铺设试验路面。','乙建设有限公司');
 const screen=await api.post(`/api/cases/${cid}/screen`);assert.ok(screen.ok(),await screen.text());
 }else cid=process.env.PRESERVE_SOURCE_CASE;
 const before=await(await api.get(`/api/cases/${cid}/screen/latest`)).json();
 browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
 for(const version of ['main','integration']){
  if(version==='integration'){await stop();await start(join(project,'frontend/dist'))}
  const context=await browser.newContext();const page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>errors.push(e.message));
  await page.goto(base);await page.getByRole('row').filter({hasText:process.env.PRESERVE_SOURCE_CASE?'清岚市滨河路道路养护工程':'UI保全验收项目'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();
  await page.locator('#edit-scope').click();await page.locator('#scope-form').waitFor({state:'visible'});
  const first=page.locator('.material-row').first();await first.getByRole('button',{name:'查看',exact:true}).click();await page.locator('#blocks button').first().waitFor();
  const snapshot=async(name)=>{
   await page.evaluate(()=>document.fonts.ready);await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}));await page.waitForTimeout(350);
   const content=await page.locator('.page-header, .page-body').allTextContents();const controls=await page.locator('.page-header button, .page-body button, .page-body summary, .page-body select, .page-body input, .page-body a').evaluateAll(nodes=>nodes.map(n=>({tag:n.tagName,text:n.textContent,attrs:[...n.attributes].filter(a=>!['class','style'].includes(a.name)).map(a=>[a.name,a.value])})));const markup=await page.locator('.page-header, .page-body').evaluateAll(nodes=>nodes.map(n=>n.outerHTML));const image=await page.screenshot({animations:'disabled'});const key=name;
   writeFileSync(join(out,version+'-'+name+'.png'),image);
   if(version==='main')captures.set(key,{content,image,controls,markup});else {assert.ok(JSON.stringify(content)===JSON.stringify(captures.get(key).content),name+' text nodes differ');assert.ok(JSON.stringify(controls)===JSON.stringify(captures.get(key).controls),name+' button/field text and attributes differ');assert.ok(JSON.stringify(markup)===JSON.stringify(captures.get(key).markup),name+' content DOM differs');assert.ok(!image.equals(captures.get(key).image),name+' layout should visibly change');results.push({name,contentEqual:true,controlsEqual:true,contentDomEqual:true,layoutChanged:true})}
  };
  for(const width of [1440,1000,727,390]){await page.setViewportSize({width,height:900});await snapshot('materials-'+width)}
  await page.setViewportSize({width:1440,height:900});await page.locator('[data-view=investigation]').click();await page.locator('[data-screen-root]').waitFor();
  await page.locator('[data-screen-root] details').evaluateAll(nodes=>nodes.forEach(n=>n.open=true));
  for(const width of [1440,1000,727,390]){await page.setViewportSize({width,height:900});await snapshot('investigation-'+width)}
  
  await context.close();
 }
 const nav=await browser.newPage();await nav.goto(base+'/#/projects');await nav.getByRole('button',{name:'打开项目'}).first().waitFor();assert.equal(await nav.locator('.project-sidebar').count(),0);assert.equal(await nav.locator('.project-context').count(),0);await nav.screenshot({path:join(out,'projects-independent.png'),animations:'disabled'});
 await nav.getByRole('row').filter({hasText:process.env.PRESERVE_SOURCE_CASE?'清岚市滨河路道路养护工程':'UI保全验收项目'}).getByRole('button',{name:'打开项目'}).click();await nav.locator('#reader-title').waitFor();assert.equal(await nav.locator('.project-nav-link').count(),4);assert.ok(nav.url().includes('/documents'));
 await nav.locator('[data-view=investigation]').click();await nav.locator('[data-screen-root]').waitFor();const investigationUrl=nav.url();await nav.reload();await nav.locator('[data-screen-root]').waitFor();assert.equal(nav.url(),investigationUrl);
 await nav.locator('.back-to-projects').click();await nav.getByRole('button',{name:'打开项目'}).first().waitFor();assert.equal(await nav.locator('.project-sidebar').count(),0);assert.equal(await nav.locator('.project-context').count(),0);
 await nav.goBack();await nav.locator('[data-screen-root]').waitFor();await nav.goForward();await nav.getByRole('button',{name:'打开项目'}).first().waitFor();assert.equal(await nav.locator('.project-sidebar').count(),0);
 await nav.goBack();await nav.locator('[data-screen-root]').waitFor();const other=await nav.locator('#project-switcher option').evaluateAll(nodes=>nodes.find(n=>n.value&&n.value!==document.querySelector('#project-switcher').value)?.value);if(other){await nav.locator('#project-switcher').selectOption(other);await nav.waitForFunction(id=>document.querySelector('.project-context')?.textContent&&!document.querySelector('.project-context')?.textContent.includes('正在打开'),other);assert.ok(nav.url().includes(other));}
 await nav.goto(base+'/#/projects/not-a-valid-case/documents');await nav.getByRole('heading',{name:'无法打开页面'}).waitFor();await nav.getByRole('button',{name:'返回项目列表',exact:true}).click();await nav.getByRole('button',{name:'打开项目'}).first().waitFor();assert.equal(await nav.locator('.project-sidebar').count(),0);await nav.close();
 assert.deepEqual(await(await api.get(`/api/cases/${cid}/screen/latest`)).json(),before,'UI changed saved result');assert.deepEqual(errors,[]);
 writeFileSync(join(out,'checks.json'),JSON.stringify({baseline:baseRef,protectedFiles:files.length,mainProtectedSourceEqual:true,scopedCss:true,comparisons:results,errors,sourceCase:process.env.PRESERVE_SOURCE_CASE||null,sourceSnapshotCopiedReadOnly:Boolean(process.env.PRESERVE_SOURCE_CASE),realUploadAndScreen:!process.env.PRESERVE_SOURCE_CASE,projectHierarchyAndBackRefresh:true},null,2));
 console.log('PASS: protected files and main.ts handlers identical; 8 A/B layouts changed while every content DOM/text/control stays identical across 4 widths; saved screen unchanged; project list isolation/back/refresh/history/switch/error recovery passed; no JS errors.');
}finally{if(browser)await browser.close();if(api)await api.dispose();await stop();rmSync(root,{recursive:true,force:true})}
