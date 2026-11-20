import {chromium} from 'playwright-core';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,mkdirSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve,join,sep} from 'node:path';
import assert from 'node:assert/strict';
const project=resolve(import.meta.dirname,'..'),output=join(project,'artifacts','rectification');
const root=mkdtempSync(join(tmpdir(),'biaozheng-rectification-'));mkdirSync(output,{recursive:true});
const python=process.env.PYTHON||resolve(project,'../../.venv/Scripts/python.exe'),chrome=process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe';
const port=18791,base='http://127.0.0.1:'+port,pause=ms=>new Promise(r=>setTimeout(r,ms));
const env={...process.env,PYTHONUTF8:'1',RECTIFICATION_ROOT:root,RECTIFICATION_PORT:String(port)};delete env.OPENAI_API_KEY;
execFileSync(python,['-c',`
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
import sys
for n in range(3):
 c=Canvas(str(Path(sys.argv[1])/f"bid-{n}.pdf"),pagesize=(600,800))
 c.setAuthor("Synthetic Author")
 c.drawString(70,700,"Project cost calculation 17 × 23 = 398. Independent measurement.")
 c.drawString(70,650,"A separate issue is recorded on this line.")
 c.save()
`,root],{cwd:project,env});
const server=spawn(python,['-m','scripts.rectification_browser_server'],{cwd:project,env,stdio:'inherit',windowsHide:true});
let browser;
const errors=[],timings=[],requests=new Set();let maxPreviewRequests=0;
try {
 for(let n=0;n<100;n++){try{if((await fetch(base)).ok)break}catch{}if(n===99)throw Error('server startup');await pause(200)}
 browser=await chromium.launch({headless:true,executablePath:chrome,args:['--disable-gpu']});
 const page=await browser.newPage({viewport:{width:1440,height:960}});page.setDefaultTimeout(30000);
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(/\/preview(?:\?|$)/.test(r.url())){requests.add(r);maxPreviewRequests=Math.max(maxPreviewRequests,requests.size)}});
 page.on('requestfinished',r=>requests.delete(r));page.on('requestfailed',r=>requests.delete(r));
 await page.goto(base);
 await page.locator('#login-user').fill('acceptance');await page.locator('#login-password').fill('acceptance-local-only-123');
 await page.getByRole('button',{name:'登录',exact:true}).click();await page.locator('#new-case').waitFor();
 const session=await(await page.request.get(base+'/api/auth/session')).json(),headers={'Origin':base,'X-CSRF-Token':session.csrf_token};
 const api=async(path,method='GET',data)=>{const r=await page.request.fetch(base+path,{method,headers,data});if(!r.ok())throw Error(path+' '+r.status()+' '+await r.text());return r.json()};
 const cid=(await api('/api/cases','POST',{name:'合成整改浏览器验收'})).id,other=(await api('/api/cases','POST',{name:'另一隔离项目'})).id;
 await api('/api/cases/'+cid+'/lot-scope','PUT',{mode:'single',lot_id:'L01'});
 await page.goto(base+'/#/projects/'+cid+'/documents');await page.locator('#upload').waitFor({state:'attached'});
 await page.locator('#upload').setInputFiles([0,1,2].map(n=>join(root,'bid-'+n+'.pdf')));
 let detail;
 for(let n=0;n<100;n++){detail=await api('/api/cases/'+cid);if(detail.files.length===3&&!detail.parse_jobs.length)break;if(n===99)throw Error('imports '+JSON.stringify(detail.parse_jobs));await pause(300)}
 const companies=['合成甲方建设有限公司','合成乙方建设有限公司','合成丙方建设有限公司'];
 for(const file of detail.files)await api('/api/cases/'+cid+'/files/'+file.id+'/role','PUT',{role:'bid',bidder_id:companies[Number(file.name.match(/\d/)[0])]});
 await page.reload();await page.locator('#reader-title').waitFor();await page.locator('[data-file]').first().click();
 await page.getByText('文件声明作者',{exact:true}).waitFor();await page.screenshot({path:join(output,'materials-author.png')});
 await page.locator('[data-view=investigation]').first().click();await page.locator('#run-screen').click();
 const card=page.locator('#material-analysis-panel article').filter({hasText:'共同计算错误'}).first();await card.waitFor({timeout:120000});
 const view=await api('/api/cases/'+cid+'/material-analysis'),item=view.items.find(v=>v.title.includes('共同计算错误'));
 assert.ok(item);assert.equal(new Set(item.source_facts.map(f=>f.bidder_id)).size,3);assert.ok(view.pending_items.some(v=>v.manual_author_review));
 assert.match(await page.locator('[data-result-counts]').innerText(),new RegExp('线索 '+view.active_count+' 项'));
 for(const company of companies)assert.match(await card.innerText(),new RegExp(company));
 const button=card.locator('[data-material-sources]'),dialog=page.locator('dialog.evidence-viewer'),picker=dialog.locator('select');
 const open=async()=>{const start=performance.now();await button.click();await picker.waitFor();await dialog.locator('img[alt="命中区域"]').waitFor();timings.push(performance.now()-start)};
 for(let i=0;i<20;i++){
  await open();const options=await picker.locator('option').evaluateAll(rows=>rows.map(r=>r.value));assert.equal(options.length,3);
  for(const id of options){await picker.selectOption(id);await dialog.locator('img[alt="命中区域"]').waitFor();assert.equal(await dialog.locator('img').count(),1);assert.match(await dialog.innerText(),/17\s*×\s*23\s*=\s*398/)}
  if(i===0){const zoom=dialog.getByRole('slider',{name:'命中区域缩放'});await zoom.focus();await zoom.press('End');assert.equal(await zoom.inputValue(),'300');await zoom.press('Home');await page.screenshot({path:join(output,'three-company-source.png')})}
  await dialog.getByRole('button',{name:'关闭',exact:true}).click();await dialog.waitFor({state:'detached'});
 }
 await open();const failId=await picker.locator('option').nth(1).getAttribute('value');let failed=false;
 await page.route('**/api/cases/*/evidence/*',route=>{if(!failed&&route.request().url().endsWith(encodeURIComponent(failId))){failed=true;return route.fulfill({status:503,json:{detail:'synthetic temporary error'}})}return route.continue()});
 await picker.selectOption(failId);await dialog.getByRole('button',{name:'重试',exact:true}).waitFor();await dialog.getByRole('button',{name:'重试',exact:true}).click();await dialog.locator('img[alt="命中区域"]').waitFor();await page.unroute('**/api/cases/*/evidence/*');
 await page.screenshot({path:join(output,'retry-recovered.png')});
 const dwell=Number(process.env.RECTIFICATION_DWELL_MS||300000);await pause(dwell);assert.equal(await dialog.locator('img').count(),1);
 await page.evaluate(cid=>{location.hash='#/projects/'+cid+'/documents'},other);await dialog.waitFor({state:'detached'});assert.deepEqual(errors,[]);assert.equal(maxPreviewRequests,1);
 const sorted=[...timings].sort((a,b)=>a-b),report={status:'pass',browser:browser.version(),rounds:20,dwell_ms:dwell,local_http:true,p95_visible_preview_ms:sorted[Math.ceil(sorted.length*.95)-1],maxPreviewRequests,errors,sourceCount:item.source_facts.length,authorPending:view.pending_items.some(v=>v.manual_author_review),retry:true,crossProjectIsolation:true};
 writeFileSync(join(output,dwell>=300000?'browser.json':'browser-final-smoke.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
} finally {
 if(browser)await browser.close();
 if(server.exitCode===null){server.kill();await new Promise(r=>server.once('exit',r))}
 if(resolve(root).startsWith(resolve(tmpdir())+sep))rmSync(root,{recursive:true,force:true});
}
