import {chromium,request} from 'playwright-core';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync,mkdirSync,writeFileSync} from 'node:fs';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const project=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const root=mkdtempSync(join(project,'work/s9-3/server-')),base='http://127.0.0.1:18768',sleep=ms=>new Promise(r=>setTimeout(r,ms));
const output=join(project,'artifacts/s9-3');mkdirSync(output,{recursive:true});
let server,browser,api,page;
function launch(){server=spawn(join(project,'.venv/bin/python'),['-m','scripts.s9_test_server'],{cwd:project,env:{...process.env,S9_TEST_ROOT:root,OMP_NUM_THREADS:'1',OPENBLAS_NUM_THREADS:'1'},stdio:'ignore'})}
async function ready(){for(let i=0;i<150;i++){try{if((await fetch(base+'/api/health')).ok)return}catch{}await sleep(100)}throw Error('server startup')}
async function stop(signal){if(server?.exitCode===null){server.kill(signal);await new Promise(r=>server.once('exit',r))}}
function sql(code){return JSON.parse(execFileSync(join(project,'.venv/bin/python'),['-c',`import sqlite3,json,hashlib\nc=sqlite3.connect(${JSON.stringify(join(root,'cases.db'))})\n${code}`],{encoding:'utf8'}))}
async function state(cid,id){const r=await api.get(`/api/cases/${cid}/screen/jobs/${id}`);if(!r.ok())throw Error(await r.text());return r.json()}
async function completed(cid,id){for(let i=0;i<600;i++){const j=await state(cid,id);if(j.status==='completed')return j;if(j.status==='failed')throw Error(JSON.stringify(j));await sleep(100)}throw Error('completion timeout')}
try{
 launch();await ready();api=await request.newContext({baseURL:base});const cid=(await(await api.post('/api/cases',{data:{name:'S9 恢复验证'}})).json()).id;
 await api.put(`/api/cases/${cid}/lot-scope`,{data:{mode:'single'}});
 let seed=917;function chars(n){let value='';for(let i=0;i<n;i++){seed=(Math.imul(seed,1664525)+1013904223)>>>0;value+=String.fromCharCode(0x4e00+seed%18000)}return value}
 const shared=chars(100);
 for(let i=0;i<8;i++){
  const name=i?'bid'+i+'.txt':'template.txt',text=i?chars(2400)+shared+chars(2500):'独立招标模板材料';
  const upload=await api.post(`/api/cases/${cid}/files`,{multipart:{files:{name,mimeType:'text/plain',buffer:Buffer.from(text)}}});if(!upload.ok()||(await upload.json())[0].error)throw Error('upload');
  const files=(await(await api.get(`/api/cases/${cid}`)).json()).files;const f=files.find(x=>x.name===name);const r=await api.put(`/api/cases/${cid}/files/${f.id}/role`,{data:{role:i?'bid':'tender_template',bidder_id:i?'企业'+i:''}});if(!r.ok())throw Error('role')
 }
 const started=Date.now();let r=await api.post(`/api/cases/${cid}/screen/jobs`);const creationMs=Date.now()-started;if(r.status()!==202||creationMs>1000)throw Error('creation was not quick');const id=(await r.json()).id;
 let partial;for(let i=0;i<300;i++){partial=await state(cid,id);if(partial.completed_batches>=3&&partial.status==='running')break;await sleep(20)}if(partial.status!=='running')throw Error('missed partial checkpoint');
 await stop('SIGKILL');const before=sql(`print(json.dumps({str(n):hashlib.sha256(result.encode()).hexdigest() for n,result in c.execute("SELECT batch_no,result_json FROM s9_batches WHERE job_id=? AND status='done'",(${JSON.stringify(id)},))}))`);
 const recoveryStart=Date.now();launch();await ready();const final=await completed(cid,id);const recoveryMs=Date.now()-recoveryStart;
 const after=sql(`print(json.dumps({str(n):hashlib.sha256(result.encode()).hexdigest() for n,result in c.execute("SELECT batch_no,result_json FROM s9_batches WHERE job_id=? AND status='done'",(${JSON.stringify(id)},))}))`);for(const [n,hash] of Object.entries(before))if(after[n]!==hash)throw Error('committed checkpoint changed');
 const resumed=await(await api.get(`/api/cases/${cid}/screen/jobs/${id}/result`)).json();if(resumed.results.filter(x=>x.tool==='compare_documents'&&x.status==='ok').length!==21)throw Error('missing text comparisons');
 r=await api.post(`/api/cases/${cid}/screen/jobs`);const freshId=(await r.json()).id;await completed(cid,freshId);const fresh=await(await api.get(`/api/cases/${cid}/screen/jobs/${freshId}/result`)).json();if(JSON.stringify(resumed,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v)!==JSON.stringify(fresh,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v))throw Error('restart result differed');
 const publications=sql(`print(json.dumps(c.execute('SELECT COUNT(*) FROM s9_publications WHERE job_id=?',(${JSON.stringify(id)},)).fetchone()[0]))`);if(publications!==1)throw Error('duplicate publication');
 sql("c.execute('DELETE FROM s9_pair_results');c.execute('DELETE FROM deterministic_cache');c.commit();print('{}')");
 browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(base);await page.getByRole('row').filter({hasText:'S9 恢复验证'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();await page.locator('.project-nav [data-view=investigation]').click();await page.locator('#screen-job-status').getByText('初筛已完成',{exact:true}).waitFor();await sleep(100);await page.locator('#run-screen').click({noWaitAfter:true});await page.locator('#screen-job-cancel').waitFor();await page.screenshot({path:join(output,'running.png')});
 const cancelStart=Date.now();await page.locator('#screen-job-cancel').click();await page.locator('#screen-job-resume').waitFor();const cancelMs=Date.now()-cancelStart;if(cancelMs>2000)throw Error('cancel too slow');
 await page.reload();await page.getByRole('row').filter({hasText:'S9 恢复验证'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();await page.locator('.project-nav [data-view=investigation]').click();await page.locator('#screen-job-resume').waitFor();await page.screenshot({path:join(output,'cancelled-reload.png')});await page.locator('#screen-job-resume').click();
 await page.locator('#screen-job-status').getByText('初筛已完成',{exact:true}).waitFor({timeout:60000});await page.screenshot({path:join(output,'completed.png')});if(errors.length)throw Error(errors.join(';'));
 writeFileSync(join(output,'process-browser.json'),JSON.stringify({result:'passed',creationMs,checkpointsPreserved:Object.keys(before).length,recoveryMs,completedBatches:final.completed_batches,totalBatches:final.total_batches,textComparisons:21,publicationCount:publications,restartEqualsUninterrupted:true,cancelMs,reloadResume:true,browserErrors:errors},null,2));console.log('S9 process restart and browser passed');
}catch(error){if(page){writeFileSync(join(output,'failure.html'),await page.content());await page.screenshot({path:join(output,'failure.png')});try{writeFileSync(join(output,'failure-job.json'),JSON.stringify(await(await api.get('/api/cases')).json()))}catch{}}throw error}finally{if(browser)await browser.close();if(api)await api.dispose();await stop('SIGTERM');rmSync(root,{recursive:true,force:true})}
