import {chromium,request} from 'playwright-core';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=mkdtempSync(join(tmpdir(),'p4-restart-')), project=resolve(dirname(fileURLToPath(import.meta.url)),'..'), base='http://127.0.0.1:18766';
let server,browser;const errors=[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function start(){server=spawn(join(project,'.venv/bin/python'),['-m','scripts.p4_restart_test_server'],{cwd:project,env:{...process.env,BIAOZHENG_RESTART_TEST_ROOT:root},stdio:'ignore'});for(let i=0;i<100;i++){try{if((await fetch(base)).ok)return}catch{}if(server.exitCode!==null)throw Error('server exited');await sleep(100)}throw Error('server startup timeout')}
async function stop(){const s=server;if(!s||s.exitCode!==null)return;s.kill('SIGTERM');await new Promise((ok,fail)=>{s.once('exit',ok);setTimeout(()=>fail(Error('server shutdown timeout')),10000).unref()})}
function counts(){return JSON.parse(execFileSync(join(project,'.venv/bin/python'),['-c',`import sqlite3,json,sys\nc=sqlite3.connect(sys.argv[1])\nprint(json.dumps({t:c.execute('select count(*) from '+t).fetchone()[0] for t in ('evidence_records','agent_tool_receipts')}))`,join(root,'cases.db')],{encoding:'utf8'}))}
try{
 await start();const api=await request.newContext({baseURL:base});let r=await api.post('/api/cases',{data:{name:'重启恢复隔离测试'}});if(!r.ok())throw Error('create');const id=(await r.json()).id;await api.put(`/api/cases/${id}/lot-scope`,{data:{mode:'single'}});
 for(const [name,role,bidder] of [['招标模板.txt','tender_template',''],['甲投标文件.txt','bid','甲'],['乙投标文件.txt','bid','乙']]){
  r=await api.post(`/api/cases/${id}/files`,{multipart:{files:{name,mimeType:'text/plain',buffer:readFileSync(join(project,'fixtures/demo/p3',name))}}});if(!r.ok())throw Error('upload');let files=(await (await api.get(`/api/cases/${id}`)).json()).files;const fid=files.find(x=>x.name===name).id;
  r=await api.put(`/api/cases/${id}/files/${fid}/role`,{data:{role,bidder_id:bidder}});if(!r.ok())throw Error('role');
 }
 r=await api.post(`/api/cases/${id}/runs`);const run=(await r.json()).run_id;
 for(let i=0;i<200;i++){const state=await (await api.get(`/api/runs/${run}`)).json();if(state.status==='waiting_input')break;if(['failed','partial'].includes(state.status))throw Error('before restart '+JSON.stringify(state));if(i===199)throw Error('no interrupt');await sleep(100)}
 const before=counts();if(!before.evidence_records||!before.agent_tool_receipts)throw Error('missing pre-restart records');await stop();await start();
 const after=counts();if(JSON.stringify(before)!==JSON.stringify(after))throw Error('records changed on restart');
 browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage();page.on('pageerror',e=>errors.push(e.message));await page.goto(base,{waitUntil:'networkidle'});
 await page.getByRole('row').filter({hasText:'重启恢复隔离测试'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#upload').waitFor({state:'attached'});await page.locator('.project-nav [data-view=investigation]').click();await page.getByRole('button',{name:'继续调查'}).waitFor({timeout:10000});await page.getByRole('button',{name:'继续调查'}).click();await page.locator('#agent-note').fill('测试确认：同一材料快照');await page.locator('#agent-form').getByRole('button',{name:'继续',exact:true}).click();
 await page.getByText('部分完成',{exact:true}).first().waitFor({timeout:20000});const final=await (await api.get(`/api/runs/${run}`)).json();const end=counts();if(final.status!=='partial'||!final.final?.hypotheses?.some(h=>h.status==='incomplete')||end.evidence_records!==before.evidence_records||errors.length)throw Error(JSON.stringify({final,end,errors}));
 console.log(JSON.stringify({result:'pass',model:'mock',before,after,end,final_status:final.status,service_restart:true,ui_resume:true}));await api.dispose();
}finally{if(browser)await browser.close();await stop();rmSync(root,{recursive:true,force:true})}
