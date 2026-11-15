import {chromium,request} from 'playwright-core';
import {spawn} from 'node:child_process';
import {mkdtempSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=mkdtempSync(join(tmpdir(),'p6-ui-')),project=resolve(dirname(fileURLToPath(import.meta.url)),'..'),base='http://127.0.0.1:18766',sleep=ms=>new Promise(r=>setTimeout(r,ms));let browser;
const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.p4_restart_test_server'],{cwd:project,env:{...process.env,BIAOZHENG_RESTART_TEST_ROOT:root},stdio:'ignore'});
try{
 for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break}catch{}if(i===99)throw Error('server startup');await sleep(100)}
 const api=await request.newContext({baseURL:base}),caseid=(await (await api.post('/api/cases',{data:{name:'P6 合成报告验收'}})).json()).id;
 for(const [name,role,bidder] of [['招标模板.txt','tender_template',''],['甲投标文件.txt','bid','甲'],['乙投标文件.txt','bid','乙']]){
  await api.post(`/api/cases/${caseid}/files`,{multipart:{files:{name,mimeType:'text/plain',buffer:readFileSync(join(project,'fixtures/demo/p3',name))}}});const files=(await (await api.get(`/api/cases/${caseid}`)).json()).files;await api.put(`/api/cases/${caseid}/files/${files.find(f=>f.name===name).id}/role`,{data:{role,bidder_id:bidder}})
 }
 await api.post(`/api/cases/${caseid}/screen`);browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.goto(base,{waitUntil:'networkidle'});await page.getByRole('row').filter({hasText:'P6 合成报告验收'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#upload').waitFor({state:'attached'});await page.locator('.project-nav [data-view=reports]').click();await page.locator('#report-synthetic').check();await page.getByRole('button',{name:'生成报告快照'}).click();await page.getByText('报告快照已生成').waitFor({timeout:20000});const link=await page.getByRole('link',{name:'查看 HTML'}).getAttribute('href'),pdf=await page.getByRole('link',{name:'打开 PDF'}).getAttribute('href');const html=await api.get(link),pdfResp=await api.get(pdf);if(!(await html.text()).includes('【合成演示】')||pdfResp.headers()['content-type']!=='application/pdf')throw Error('report formats');await page.reload({waitUntil:'networkidle'});await page.getByRole('row').filter({hasText:'P6 合成报告验收'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#upload').waitFor({state:'attached'});await page.locator('.project-nav [data-view=reports]').click();await page.getByRole('link',{name:'打开 PDF'}).waitFor();if(errors.length)throw Error(errors.join('; '));console.log(JSON.stringify({result:'pass',ui:'report generate/html/pdf/reload',errors}));await api.dispose();
}finally{if(browser)await browser.close();server.kill('SIGTERM');await new Promise(r=>server.once('exit',r));rmSync(root,{recursive:true,force:true})}
