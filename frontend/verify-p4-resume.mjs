import {chromium} from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1440,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
try{
 await page.goto('http://127.0.0.1:18765/',{waitUntil:'networkidle'});
 await page.getByRole('button',{name:'＋ 新建项目'}).click();await page.locator('#case-name').fill('P4 暂停恢复验收');await page.locator('#case-form').getByRole('button',{name:'创建'}).click();
 await page.locator('.project-nav [data-view=investigation]').click();await page.getByRole('button',{name:'开始 Agent 调查'}).click();
 await page.getByRole('button',{name:'继续调查'}).waitFor({timeout:20000});await page.getByRole('button',{name:'继续调查'}).click();await page.locator('#agent-note').fill('确认当前没有更多材料');await page.locator('#agent-form').getByRole('button',{name:'继续',exact:true}).click();
 await page.getByText('Agent 调查结果').waitFor({timeout:20000});await page.getByText('调查完成',{exact:true}).first().waitFor();
 if(errors.length)throw Error(errors.join('; '));console.log('通过：隔离UI的暂停、用户确认、恢复与完成；模型为测试模拟。');
}finally{await browser.close()}
