import {chromium,request} from 'playwright-core';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=mkdtempSync(join(tmpdir(),'p5-pdf-')),project=resolve(dirname(fileURLToPath(import.meta.url)),'..'),base='http://127.0.0.1:18766',sleep=ms=>new Promise(r=>setTimeout(r,ms));let browser;
const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.p4_restart_test_server'],{cwd:project,env:{...process.env,BIAOZHENG_RESTART_TEST_ROOT:root},stdio:'ignore'});
try{
 for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break}catch{}if(i===99)throw Error('server startup');await sleep(100)}
 execFileSync(join(project,'.venv/bin/python'),['-c',`from reportlab.pdfgen import canvas\nimport sys\nfor name in ('a','b'):\n c=canvas.Canvas(sys.argv[1]+'/'+name+'.pdf');c.drawString(40,700,'Special shared engineering plan uses carefully documented equipment and inspection sequence each week.');c.save()`,root]);
 const api=await request.newContext({baseURL:base}),id=(await (await api.post('/api/cases',{data:{name:'双PDF定位验收'}})).json()).id;
 for(const [name,role,bidder,buffer] of [['template.txt','tender_template','',Buffer.from('This is an unrelated tender template for a different work section.')],['a.pdf','bid','甲',readFileSync(join(root,'a.pdf'))],['b.pdf','bid','乙',readFileSync(join(root,'b.pdf'))]]){
  const upload=await api.post(`/api/cases/${id}/files`,{multipart:{files:{name,mimeType:name.endsWith('pdf')?'application/pdf':'text/plain',buffer}}});const result=await upload.json();if(result[0].error)throw Error(JSON.stringify(result));const files=(await (await api.get(`/api/cases/${id}`)).json()).files;await api.put(`/api/cases/${id}/files/${files.find(f=>f.name===name).id}/role`,{data:{role,bidder_id:bidder}})
 }
 const screen=await (await api.post(`/api/cases/${id}/screen`)).json();if(!screen.results.some(x=>x.tool==='compare_documents'&&x.findings_candidates.length))throw Error('no PDF candidate');browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.goto(base,{waitUntil:'networkidle'});await page.getByRole('row').filter({hasText:'双PDF定位验收'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#upload').waitFor({state:'attached'});await page.locator('.project-nav [data-view=investigation]').click();await page.getByRole('button',{name:'并排查看来源'}).first().click();await page.locator('#evidence-dialog .pdf-highlight').first().waitFor({timeout:15000});if(await page.locator('#evidence-dialog .pdf-highlight').count()!==2||await page.locator('#evidence-dialog canvas').count()!==2||errors.length)throw Error(JSON.stringify(errors));console.log(JSON.stringify({result:'pass',case:'two synthetic text PDFs',pages:2,highlighted:2,errors}));await api.dispose();
}finally{if(browser)await browser.close();server.kill('SIGTERM');await new Promise(r=>server.once('exit',r));rmSync(root,{recursive:true,force:true})}
