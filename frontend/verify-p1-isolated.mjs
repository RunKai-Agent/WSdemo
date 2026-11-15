import { chromium } from 'playwright-core';
import fs from 'node:fs';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu','--disable-dev-shm-usage']});
const page=await browser.newPage({viewport:{width:1440,height:900}});let errors=[];page.on('pageerror',e=>errors.push(e.message));
try {
 await page.goto('http://127.0.0.1:18765/',{waitUntil:'networkidle'});
 await page.getByRole('button',{name:'＋ 新建项目'}).click();
 await page.locator('#case-name').fill('P1 隔离验收');
 await page.locator('#case-form').getByRole('button',{name:'创建'}).click();
 await page.getByText('材料管理',{exact:true}).last().waitFor();
 await page.locator('#upload').setInputFiles({name:'测试.pdf',mimeType:'application/pdf',buffer:fs.readFileSync('../work/p1-preview.pdf')});
 await page.getByText('测试.pdf',{exact:true}).waitFor();
 await page.getByText('未提取到文本',{exact:true}).waitFor();
 await page.locator('[data-file]').first().click();
 await page.locator('#reader canvas').waitFor({timeout:15000});
 await page.waitForFunction(()=>document.querySelector('#page-number')?.textContent==='1 / 1');
 await page.screenshot({path:'../artifacts/acceptance/p1-real-upload.png',fullPage:true});
 await page.locator('#upload').setInputFiles({name:'损坏.pdf',mimeType:'application/pdf',buffer:Buffer.from('not a pdf')});
 await page.getByText('导入失败',{exact:true}).waitFor();
 await page.reload({waitUntil:'networkidle'});
 await page.locator('#reader-title').waitFor();
 await page.getByText('未提取到文本',{exact:true}).waitFor();
 await page.getByText('导入失败',{exact:true}).waitFor();
 for(const selector of ['.project-nav [data-view=investigation]','.investigation-tabs [data-view=relations]','.project-nav [data-view=reports]','.back-to-projects']){await page.locator(selector).first().click();await page.waitForTimeout(50)}
 if(errors.length)throw Error(errors.join('; '));
 console.log('通过：隔离数据库，浏览器真实创建项目、上传PDF、PDF.js渲染、损坏文件失败提示及刷新后状态持久化、五视图导航。');
} finally {await browser.close()}
