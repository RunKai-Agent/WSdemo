import {execFileSync} from 'node:child_process';
import {createServer} from 'node:http';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {resolve,extname} from 'node:path';
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';
const root=resolve(import.meta.dirname,'..'),out=resolve(root,'artifacts/shared-design');mkdirSync(out,{recursive:true});
// The standalone fixture is regenerated on each run with the real renderer.
execFileSync(resolve(root,'.venv/bin/python'),['-c',`
from pathlib import Path
from backend.reports.reading import render_html,render_pdf
s={'synthetic':True,'case':{'name':'南山产业园综合楼项目','id':'synthetic'},'created_at':'2026-11-15T08:30:00+00:00','material_revision':3,'screen':{'results':[]},'files':[{'id':'a','name':'甲材料.txt','bidder_id':'东海建设','role':'bid'}],'evidence':{'e1':{'file_id':'a','source_location':{'page':3},'excerpt':'质量管理计划采用特殊工序编号，在每周三下午实施交叉检查和记录。'}},'run':None,'findings':[{'kind':'compare_documents','status':'candidate','detail':{'text':'质量管理计划采用特殊工序编号，在每周三下午实施交叉检查和记录。','length':34},'evidence_ids':['e1'],'reviews':[{'decision':'needs_more','note':'请补充施工组织方案形成过程记录。'}]}]}
out=Path('artifacts/shared-design');h=render_html(s,'hash','synthetic');p=render_pdf(s,'hash')
assert h==render_html(s,'hash','synthetic') and p==render_pdf(s,'hash')
(out/'reading.html').write_bytes(h);(out/'reading.pdf').write_bytes(p)
import pypdfium2
pdf=pypdfium2.PdfDocument(p);pdf[0].render(scale=1.5).to_pil().save(out/'reading-pdf.png');pdf.close()
`],{cwd:root,env:{...process.env,PYTHONPATH:root,BIAOZHENG_TESTING:'1',PYTHON_DOTENV_DISABLED:'1'}});
const allowed=new Map(['/static/index.html','/static/style.css','/static/app.js','/static/design-tokens.css','/static/vendor/tabler/tabler.min.css'].map(path=>[path,resolve(root,path.slice(1))]));allowed.set('/reading.html',resolve(out,'reading.html'));
let mode='empty',runFail=false,reviewed=false,created=false;
const project={id:'fixture',name:'南山产业园综合楼项目'};
const detail=()=>({case:project,model_ready:false,files:mode==='populated'?[{name:'东海建设投标文件.pdf',sha:'a'.repeat(64)}]:[],findings:mode==='populated'?[{id:'f1',status:reviewed?'已确认':'待核实',title:'两份材料存在相同正文',detail:'质量管理计划采用相同的特殊工序编号。',evidence:[{file_id:'a',name:'东海建设投标文件.pdf',location:'第3页',excerpt:'质量管理计划采用特殊工序编号，在每周三下午实施交叉检查和记录。'}]}]:[],runs:mode==='populated'?[{status:'已完成',trace:[{step:'文本比较',detail:'已保存可定位的材料片段。'}]}]:[]});
const server=createServer(async(req,res)=>{
 if(req.url.startsWith('/api/')){let value;
  if(req.url==='/api/cases'&&req.method==='POST'){created=true;value=project}
  else if(req.url==='/api/cases')value=mode==='empty'&&!created?[]:[project];
  else if(req.url==='/api/cases/fixture/run'){if(runFail){res.statusCode=500;value={detail:'测试注入：模型服务暂不可用'}}else{mode='populated';value={status:'已完成',count:1}}}
  else if(req.url==='/api/findings/f1'){reviewed=true;value={status:'ok'}}
  else if(req.url==='/api/cases/fixture/files'){mode='populated';value=[{name:'补充.txt'}]}
  else if(req.url==='/api/cases/fixture')value=detail();
  else{res.statusCode=404;value={detail:'测试路径不存在'}}
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify(value));return
 }
 try{const path=allowed.get(req.url);if(!path){res.statusCode=404;res.end('not found');return}res.setHeader('Content-Type',({'.html':'text/html','.js':'text/javascript','.css':'text/css'})[extname(path)]||'application/octet-stream');res.end(readFileSync(path))}catch{res.statusCode=404;res.end('not found')}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;
const browser=await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
const errors=[],checks=[];
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});page.on('pageerror',e=>errors.push(e.message));page.on('dialog',dialog=>{errors.push('Unexpected browser dialog '+dialog.type());dialog.dismiss()});
 assert.equal((await fetch(base+'/.env')).status,404);assert.equal((await fetch(base+'/backend/config.py')).status,404);checks.push('static asset allowlist');
 await page.goto(base+'/static/index.html');await page.getByText('暂无项目',{exact:true}).waitFor();await page.screenshot({path:resolve(out,'diagnostics-empty.png'),fullPage:true});checks.push('empty');
 await page.locator('#create').click();await page.locator('#project-name').fill('南山产业园综合楼项目');await page.locator('#cancel-create').click();assert.equal(created,false);
 await page.locator('#create').click();await page.locator('#project-name').fill(project.name);await page.locator('#create-form button[type=submit]').click();await page.locator('#name').getByText(project.name).waitFor();checks.push('create/cancel');
 await page.locator('#files').setInputFiles({name:'补充.txt',mimeType:'text/plain',buffer:Buffer.from('合成材料')});await page.locator('.finding').waitFor();assert.match(await page.locator('#diagnostic-status').innerText(),/导入成功/);checks.push('upload/populated');
 await page.locator('.finding').focus();await page.keyboard.press('Enter');assert.equal(await page.locator('#detail').isVisible(),true);await page.locator('[data-review="已确认"]').click();await page.getByText('复核意见已保存',{exact:true}).waitFor();checks.push('keyboard/review/source');
 runFail=true;await page.locator('#run').click();await page.getByText('测试注入：模型服务暂不可用',{exact:true}).waitFor();assert.equal(await page.locator('#run').isEnabled(),true);checks.push('failure');
 runFail=false;await page.locator('#run').click();await page.getByText('已完成，发现 1 条线索',{exact:true}).waitFor();checks.push('success');
 for(const width of [1440,768,390]){await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'diagnostic overflow '+width);await page.screenshot({path:resolve(out,'diagnostics-'+width+'.png'),fullPage:true});await page.locator('.finding').click();assert.equal(await page.evaluate(()=>document.querySelector('#detail').scrollWidth>document.querySelector('#detail').clientWidth),false);await page.screenshot({path:resolve(out,'diagnostics-review-'+width+'.png'),fullPage:true});await page.locator('#close-detail').click()}
 await page.goto(base+'/reading.html');for(const width of [1440,390]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'reading overflow '+width);await page.locator('details summary').click();await page.screenshot({path:resolve(out,'reading-'+width+'.png'),fullPage:true});await page.locator('details summary').click()}
 await page.emulateMedia({media:'print'});assert.equal(await page.locator('details p').isVisible(),true,'closed evidence must print');assert.equal(await page.locator('nav').isVisible(),false);await page.pdf({path:resolve(out,'browser-print.pdf'),format:'A4',printBackground:true});checks.push('HTML desktop/mobile/details/closed-details-print');
 assert.deepEqual(errors,[]);writeFileSync(resolve(out,'browser-verification.json'),JSON.stringify({fixture:'synthetic UI host; real report renderer; no business DB or model',checks,widths:[1440,768,390],errors},null,2));console.log(JSON.stringify({checks,errors,out}));
}finally{await browser.close();await new Promise(r=>server.close(r))}
