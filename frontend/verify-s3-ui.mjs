import {chromium} from 'playwright-core';
import {spawn} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=mkdtempSync(join(tmpdir(),'s3-ui-')),project=resolve(dirname(fileURLToPath(import.meta.url)),'..'),base='http://127.0.0.1:18766',sleep=ms=>new Promise(r=>setTimeout(r,ms));let browser;
const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.p4_restart_test_server'],{cwd:project,env:{...process.env,BIAOZHENG_RESTART_TEST_ROOT:root},stdio:'ignore'});
try{
 for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break}catch{}if(i===99)throw Error('server startup');await sleep(100)}
 browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(base,{waitUntil:'networkidle'});await page.getByRole('button',{name:'＋ 新建项目'}).click();await page.locator('#case-name').fill('S3 照片验收');await page.locator('#case-form').getByRole('button',{name:'创建'}).click();await page.locator('#upload').setInputFiles(join(project,'fixtures/demo/s3/frozen-photo.png'));await page.getByText('frozen-photo.png',{exact:true}).waitFor({timeout:30000});await page.locator('[data-file]').first().click();await page.locator('[data-block]').first().waitFor({timeout:15000});const count=await page.locator('[data-block]').count();if(count!==10)throw Error('识别片段数 '+count);await page.getByText('图片识别结果需核验',{exact:false}).waitFor();
 for(let i=0;i<count;i++){await page.locator('[data-block]').nth(i).click();const h=page.locator('#reader .pdf-highlight');await h.waitFor();const top=await h.evaluate(e=>parseFloat(e.style.top));if(Math.abs(top-(3+i*9))>3.5)throw Error('区域位置错误 '+i+': '+top)}
 await page.getByLabel('图片缩放').fill('150');if(await page.locator('#reader .pdf-page').evaluate(e=>e.style.width)!=='150%')throw Error('缩放未生效');if(errors.length)throw Error(errors.join('; '));console.log(JSON.stringify({result:'pass',blocks:count,highlight_positions:10,zoom:true,errors}));
}finally{if(browser)await browser.close();server.kill('SIGTERM');await new Promise(r=>server.once('exit',r));rmSync(root,{recursive:true,force:true})}
