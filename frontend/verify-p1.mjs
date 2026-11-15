import { chromium } from 'playwright-core';
import fs from 'node:fs';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu','--disable-dev-shm-usage']});
const page=await browser.newPage({viewport:{width:1440,height:900}});let errors=[];page.on('pageerror',e=>errors.push(e.message));
try {
 const response=await page.goto('http://127.0.0.1:8765/',{waitUntil:'networkidle'});
 if(response.status()!==200)throw Error('首页状态异常');
 await page.getByText('调查项目',{exact:true}).first().waitFor();
 await page.screenshot({path:'../artifacts/acceptance/p1-projects.png',fullPage:true});
 const realCount=await page.locator('[data-open]').count();if(!realCount)throw Error('实际项目列表为空，无法核验数据');
 await page.locator('[data-open]').first().click();await page.locator('[data-file]').first().waitFor();
 await page.screenshot({path:'../artifacts/acceptance/p1-materials.png',fullPage:true});
 for(const selector of ['.project-nav [data-view=investigation]','.investigation-tabs [data-view=relations]','.project-nav [data-view=reports]','.back-to-projects']){await page.locator(selector).first().click();await page.waitForTimeout(100)}
 await page.route('**/api/cases/demo',route=>route.fulfill({json:{case:{id:'demo',name:'测试项目',created:'2026-01-01'},files:[{id:'abcdef123456',name:'测试.pdf',sha:'0000000000000000',kind:'.pdf'}],findings:[],runs:[],model_ready:false}}));
 await page.route('**/api/files/abcdef123456',route=>route.fulfill({status:200,contentType:'application/pdf',body:fs.readFileSync('../work/p1-preview.pdf')}));
 await page.evaluate(()=>{const el=document.querySelector('[data-open]');el?.setAttribute('data-open','demo')});
 await page.locator('[data-open]').first().click();await page.locator('[data-file]').first().click();
 await page.locator('#reader canvas').waitFor({timeout:15000});
 await page.waitForFunction(()=>document.querySelector('#page-number')?.textContent==='1 / 1');
 await page.screenshot({path:'../artifacts/acceptance/p1-pdf.png',fullPage:true});
 await page.setViewportSize({width:800,height:900});await page.screenshot({path:'../artifacts/acceptance/p1-narrow.png',fullPage:true});
 if(errors.length)throw Error('页面异常: '+errors.join('; '));
 console.log('通过：实际项目及材料接口、五个视图导航、PDF.js预览、截图、页面异常检查。');
} finally {await browser.close()}
