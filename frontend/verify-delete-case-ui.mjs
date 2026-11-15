import {chromium,request} from 'playwright-core';
import {spawn} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=mkdtempSync(join(tmpdir(),'delete-case-ui-')),project=resolve(dirname(fileURLToPath(import.meta.url)),'..'),base='http://127.0.0.1:18766',sleep=ms=>new Promise(r=>setTimeout(r,ms));
let browser,api;const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.p4_restart_test_server'],{cwd:project,env:{...process.env,BIAOZHENG_RESTART_TEST_ROOT:root},stdio:'ignore'});
try{
 for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break}catch{}if(i===99)throw Error('server startup');await sleep(100)}
 api=await request.newContext({baseURL:base});const deleted=(await (await api.post('/api/cases',{data:{name:'待删除合成项目'}})).json()).id;await api.post('/api/cases',{data:{name:'保留合成项目'}});
 browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.goto(base);await page.locator('.workspace-brand').getByText('标证').waitFor();if(await page.locator('.project-nav').count()!==0)throw Error('project navigation visible before selecting a project');await page.locator('.workspace-brand').getByText('标证').waitFor();if(!(await page.locator('.workspace-brand img').evaluate(img=>img.complete&&img.naturalWidth>0)))throw Error('brand logo missing');if(!(await page.getByText('WS-0001',{exact:true}).count()))throw Error('display number missing');
 const row=page.getByRole('row').filter({hasText:'待删除合成项目'});await row.getByRole('button',{name:'删除项目：待删除合成项目'}).click();const dialog=page.locator('#delete-case-dialog');await dialog.getByText('材料和调查记录仍保存在本机',{exact:false}).waitFor();await dialog.getByRole('button',{name:'取消'}).click();if(await row.count()!==1)throw Error('cancel removed project');
 await row.getByRole('button',{name:'删除项目：待删除合成项目'}).click();await dialog.getByRole('button',{name:'删除项目',exact:true}).click();await page.getByText('项目已从列表移除').waitFor();if(await row.count())throw Error('deleted project still present');if(await page.getByRole('row').filter({hasText:'保留合成项目'}).count()!==1)throw Error('other project missing');await page.reload();if(await page.getByRole('row').filter({hasText:'待删除合成项目'}).count())throw Error('deletion not persisted');if((await api.get(`/api/cases/${deleted}`)).status()!==404)throw Error('deleted project accessible');if(errors.length)throw Error(errors.join(';'));console.log('delete UI passed');
}finally{if(browser)await browser.close();if(api)await api.dispose();if(server.exitCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r))}rmSync(root,{recursive:true,force:true})}
