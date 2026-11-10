import { chromium } from 'playwright-core';
import fs from 'node:fs';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1440,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
try{
 await page.goto('http://127.0.0.1:18765/',{waitUntil:'networkidle'});
 await page.getByRole('button',{name:'＋ 新建项目'}).click();await page.locator('#case-name').fill('P2 扫描件验收');await page.locator('#case-form').getByRole('button',{name:'创建'}).click();
 await page.locator('#upload').setInputFiles({name:'扫描材料.pdf',mimeType:'application/pdf',buffer:fs.readFileSync('../work/p2/frozen-scan.pdf')});
 await page.getByText('扫描材料.pdf',{exact:true}).waitFor({timeout:30000});await page.locator('[data-file]').first().click();
 await page.locator('[data-block]').first().waitFor({timeout:15000});await page.waitForFunction(()=>document.querySelector('#page-number')?.textContent==='1 / 1');const count=await page.locator('[data-block]').count();if(count!==10)throw Error('块数不为10: '+count);
 const shots=[];for(let i=0;i<10;i++){await page.locator('[data-block]').nth(i).click();await page.locator('.pdf-highlight').waitFor();const bounds=await page.locator('.pdf-highlight').evaluate(e=>({top:parseFloat(e.style.top)}));if(Math.abs(bounds.top-(3+i*9))>3.5)throw Error('第'+i+'个框位置错误: '+bounds.top);shots.push((await page.locator('.pdf-page').screenshot()).toString('base64'));}
 await page.screenshot({path:'../artifacts/acceptance/p2-scanned-highlight.png',fullPage:true});const sheet=await browser.newPage({viewport:{width:1500,height:800}});await sheet.setContent('<style>body{margin:0;display:grid;grid-template-columns:repeat(5,1fr);background:#ccd4dc}img{width:100%;height:390px;object-fit:contain}</style>'+shots.map((s,i)=>`<div><b>${i+1}</b><img src="data:image/png;base64,${s}"></div>`).join(''));await sheet.screenshot({path:'../artifacts/acceptance/p2-contact-sheet.png',fullPage:true});await sheet.close();if(errors.length)throw Error(errors.join('; '));console.log('通过：真实上传中文扫描PDF，10个片段逐个定位，高亮区域校验。');
}finally{await browser.close()}
