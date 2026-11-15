import {chromium,request} from 'playwright-core';import {spawn} from 'node:child_process';import {mkdtempSync,rmSync,mkdirSync,writeFileSync} from 'node:fs';import {join,resolve,dirname} from 'node:path';import {fileURLToPath} from 'node:url';
const project=resolve(dirname(fileURLToPath(import.meta.url)),'..'),root=mkdtempSync(join(project,'work/s9-5/browser-')),base='http://127.0.0.1:18769',sleep=ms=>new Promise(r=>setTimeout(r,ms)),output=join(project,'artifacts/s9-5');mkdirSync(output,{recursive:true});let browser,api,page;
const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.s9_test_server'],{cwd:project,env:{...process.env,S9_TEST_ROOT:root,S9_TEST_PORT:'18769',OMP_NUM_THREADS:'1',OPENBLAS_NUM_THREADS:'1'},stdio:'ignore'});
try{
 for(let i=0;i<150;i++){try{if((await fetch(base+'/api/health')).ok)break}catch{}if(i===149)throw Error('server');await sleep(100)}
 api=await request.newContext({baseURL:base});const cid=(await(await api.post('/api/cases',{data:{name:'S9 报价诊断合成验证'}})).json()).id;await api.put(`/api/cases/${cid}/lot-scope`,{data:{mode:'single'}});
 for(const name of ['甲','乙']){
  const csv='清单编码,名称,规格,单位,数量,报价,币种,税口径\n'+Array.from({length:8},(_,i)=>`${i},路面工程${i},规格,项,1,${100+i},CNY,含税`).join('\n');
  await api.post(`/api/cases/${cid}/files`,{multipart:{files:{name:name+'.csv',mimeType:'text/csv',buffer:Buffer.from(csv)}}});const file=(await(await api.get(`/api/cases/${cid}`)).json()).files.find(f=>f.name===name+'.csv');await api.put(`/api/cases/${cid}/files/${file.id}/role`,{data:{role:'quote',bidder_id:name}});
 }
 const result=await api.post(`/api/cases/${cid}/screen`);if(!result.ok())throw Error(await result.text());
 browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 async function open(){await page.goto(base);await page.getByRole('row').filter({hasText:'S9 报价诊断合成验证'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();await page.locator('.project-nav [data-view=investigation]').click();const card=page.locator('.evidence').filter({has:page.locator('strong').filter({hasText:'报价规律'})}).first();await card.locator('summary').filter({hasText:'查看核查详情'}).click();return card.locator('[data-quote-diagnostic]')}
 let diagnostic=await open();await diagnostic.getByText('匹配明细 8 条；有效明细 0 条；排除诊断明细 8 条；涉及双方原始行 16 行。',{exact:true}).waitFor();await diagnostic.getByText('报价口径未明确：8 条',{exact:true}).waitFor();await diagnostic.evaluate(el=>el.scrollIntoView({block:'start'}));await diagnostic.screenshot({path:join(output,'before.png')});
 await diagnostic.getByRole('button',{name:'查看原文'}).first().click();await page.getByRole('heading',{name:'证据来源'}).waitFor();await page.locator('#evidence-close').click();
 for(let i=0;i<2;i++){
  if(i)diagnostic=await open();
  await diagnostic.getByRole('button',{name:`修改标注：${['甲','乙'][i]}.csv（报价口径）`}).click();await page.locator('#quote-basis').selectOption('unit_price');await page.locator('#role-form').getByRole('button',{name:'保存',exact:true}).click();await page.locator('#role-dialog').waitFor({state:'hidden'});
 }
 const res=await api.post(`/api/cases/${cid}/screen`);if(!res.ok())throw Error(await res.text());diagnostic=await open();await diagnostic.getByText('匹配明细 8 条；有效明细 8 条；排除诊断明细 0 条；涉及双方原始行 0 行。',{exact:true}).waitFor();if(await diagnostic.locator('tbody tr').count()!==8)throw Error('valid rows missing');await diagnostic.evaluate(el=>el.scrollIntoView({block:'start'}));await diagnostic.screenshot({path:join(output,'after.png')});
 const report=await api.post(`/api/cases/${cid}/reports`,{data:{synthetic:true}});if(!report.ok())throw Error(await report.text());const html=await(await api.get(`/api/reports/${(await report.json()).id}/html`)).text();if(!html.includes('匹配 8 条；有效 8 条；排除诊断明细 0 条')||!html.includes('s9-quote-v5')||!html.includes('路面工程0'))throw Error('report mismatch');
 if(errors.length)throw Error(errors.join(';'));writeFileSync(join(output,'browser.json'),JSON.stringify({result:'passed',counts:true,missingBasisSides:true,sourceNavigation:true,explicitSyntheticAnnotation:true,revisionRecomputed:true,validRowsVisible:true,reportSameDiagnostics:true,errors},null,2));console.log('S9-5 quote diagnosis browser passed');
}catch(error){if(page){await page.screenshot({path:join(output,'failure.png')});writeFileSync(join(output,'failure.html'),await page.content())}throw error}
finally{if(browser)await browser.close();if(api)await api.dispose();if(server.exitCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r))}rmSync(root,{recursive:true,force:true})}
