import {chromium,request} from 'playwright-core';
import {spawn} from 'node:child_process';
import {mkdtempSync,rmSync,mkdirSync,writeFileSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';import {join,resolve,dirname} from 'node:path';import {fileURLToPath} from 'node:url';
const project=resolve(dirname(fileURLToPath(import.meta.url)),'..'),root=mkdtempSync(join(tmpdir(),'personnel-ui-')),base='http://127.0.0.1:18766',out=process.env.BIAOZHENG_TEST_OUTPUT_DIR||join(project,'artifacts/personnel-review');mkdirSync(out,{recursive:true});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));let browser,api;
const server=spawn(join(project,'.venv/bin/python'),['-m','scripts.p4_restart_test_server'],{cwd:project,env:{...process.env,BIAOZHENG_RESTART_TEST_ROOT:root},stdio:'ignore'});
try{
 for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break}catch{}if(i===99)throw Error('server startup');await sleep(100)}
 api=await request.newContext({baseURL:base});const cid=(await (await api.post('/api/cases',{data:{name:'人员核对交互验收（合成）'}})).json()).id;
 await api.put(`/api/cases/${cid}/lot-scope`,{data:{mode:'single',lot_id:'L01'}});
 async function add(caseId,name,text,bidder){const r=await api.post(`/api/cases/${caseId}/files`,{multipart:{files:{name,mimeType:'text/plain',buffer:Buffer.from(text)}}});if(!r.ok()||(await r.json())[0].error)throw Error('upload');const files=(await (await api.get(`/api/cases/${caseId}`)).json()).files;const fid=files.find(f=>f.name===name).id;const role=await api.put(`/api/cases/${caseId}/files/${fid}/role`,{data:{role:'bid',bidder_id:bidder}});if(!role.ok())throw Error('role');return fid}
 const a=await add(cid,'甲人员表.txt','项目经理：张三\n授权代理人：王五','甲');
 const attachment=await add(cid,'甲身份证附件.txt','证件类型：身份证\n证件编号：110101199001011237\n发证机关：公安机关','甲');
 await add(cid,'乙人员表.txt','项目经理：张三','乙');
 const initial=await api.post(`/api/cases/${cid}/screen`);if(!initial.ok())throw Error('screen '+await initial.text());
 browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(10000);
 await page.goto(base);await page.getByRole('row').filter({hasText:'人员核对交互验收（合成）'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();await page.locator('nav.project-nav [data-view=investigation]').click();
 if(await page.locator('#s8-person-form').count())throw Error('默认仍有完整表单');
 await page.locator('#personnel-panel > summary').click();await page.getByRole('button',{name:'从材料补充人员信息'}).click();const form=page.locator('#s8-person-form');await form.locator('[name=file_id]').selectOption(a);
 await page.waitForFunction(()=>document.querySelector('#s8-person-form [name=name]')?.value==='张三');
 if(!await form.locator('[data-person-owner]').innerText().then(x=>x.includes('甲')&&x.includes('L01')))throw Error('归属未自动关联');
 if(await form.locator('input[name$="_id"]:visible').count())throw Error('要求手填内部编号');
 const baseInputs=await form.locator('input:visible,select:visible').count();if(baseInputs>6)throw Error('基本核对字段过多 '+baseInputs);
 await form.locator('[name=role]').selectOption('authorization_agent');await form.locator('[name=principal]').waitFor({state:'visible'});await form.locator('[name=role]').selectOption('project_manager');if(await form.locator('[name=principal]').isVisible())throw Error('授权字段没有按岗位收起');
 await page.screenshot({path:join(out,'editor-desktop.png')});
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:join(out,'editor-mobile.png')});const overflow=await page.locator('#personnel-dialog').evaluate(d=>d.scrollWidth>d.clientWidth+1);if(overflow)throw Error('窄屏弹窗横向溢出');await page.setViewportSize({width:1440,height:900});
 await form.locator('.person-identity > summary').click();await form.locator('[name=identifier_type]').fill('身份证');await form.locator('[name=identifier_value]').fill('110101199001011237');await form.locator('[name=issuer]').fill('公安机关');
 await form.locator('[data-field-sources] > summary').click();
 for(const [field,text] of [['identifier_type','证件类型'],['identifier_value','证件编号'],['issuer','发证机关']]){
  await form.locator(`[data-pick-field=${field}]`).click();const picker=page.locator('#personnel-source-picker');const choices=await picker.locator('[data-picker-file] option').count();if(choices!==2)throw Error('跨材料选择包含其他投标人');await picker.locator('[data-picker-file]').selectOption(attachment);await picker.locator('[data-picker-use]').filter({hasText:text}).click();await picker.waitFor({state:'detached'});
 }
 await form.locator('[name=confirmed]').check();await form.locator('[data-person-save]').click();await page.locator('#personnel-dialog').waitFor({state:'detached'});await page.locator('#personnel-update').waitFor({state:'visible'});
 if(!await page.locator('#personnel-update').innerText().then(x=>x.includes('深入核查')&&x.includes('重新检查')))throw Error('保存后缺少联动说明');
 const latest=await (await api.get(`/api/cases/${cid}/screen/latest`)).json();if(!latest.stale)throw Error('旧检查未失效');
 const records=(await (await api.get(`/api/cases/${cid}/s8-records?current_only=true`)).json()).records;if(records.length!==1||Object.keys(records[0].field_sources).length!==3)throw Error('跨材料字段来源未保存');
 const receipt=records[0];if(receipt.bidder_id!=='甲'||receipt.lot_id!=='L01'||receipt.verification_status!=='confirmed')throw Error('保存了错误归属或确认状态');
 await page.locator('#personnel-update [data-person-results]').click();if(await page.locator('[data-group-filter]').inputValue()!=='screen_management_members')throw Error('未定位相关检查');
 await page.locator('#personnel-update [data-person-rerun]').click();await page.locator('#screen-job-status strong').filter({hasText:'检查已完成'}).waitFor();await page.locator('#personnel-update').waitFor({state:'hidden'});
 await page.locator('#personnel-panel > summary').click();await page.locator('[data-person-correct]').first().click();await page.locator('#personnel-dialog [name=name]').waitFor({state:'visible'});if(await page.locator('#personnel-dialog [name=identifier_value]').inputValue())throw Error('列表回传了完整证件号码');
 await page.locator('#personnel-dialog [data-person-cancel]').click();await page.screenshot({path:join(out,'linked-results.png')});
 const report=await api.post(`/api/cases/${cid}/reports`,{data:{synthetic:true}});if(!report.ok())throw Error('report '+await report.text());
 const unknown=(await (await api.post('/api/cases',{data:{name:'标段未确认（合成）'}})).json()).id;await add(unknown,'待确认.txt','项目经理：李四','丙');
 await page.goto(base+'#/projects');await page.reload({waitUntil:'networkidle'});await page.getByRole('row').filter({hasText:'标段未确认（合成）'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();await page.locator('nav.project-nav [data-view=investigation]').click();await page.locator('#personnel-panel > summary').click();await page.getByRole('button',{name:'从材料补充人员信息'}).click();await page.getByRole('button',{name:'前往材料管理'}).waitFor();if(!await page.locator('[data-person-save]').isDisabled())throw Error('标段未确认仍能保存');await page.getByRole('button',{name:'前往材料管理'}).click();await page.locator('#edit-scope').waitFor();
 const ocrCase=(await (await api.post('/api/cases',{data:{name:'OCR人员校正（合成）'}})).json()).id;await api.put(`/api/cases/${ocrCase}/lot-scope`,{data:{mode:'single',lot_id:'L01'}});
 const image=await api.post(`/api/cases/${ocrCase}/files`,{multipart:{files:{name:'合成扫描.png',mimeType:'image/png',buffer:readFileSync(join(project,'fixtures/demo/s8/合成扫描.png'))}}});if(!image.ok()||(await image.json())[0].error)throw Error('OCR上传失败');const ocrFile=(await (await api.get(`/api/cases/${ocrCase}`)).json()).files[0];await api.put(`/api/cases/${ocrCase}/files/${ocrFile.id}/role`,{data:{role:'bid',bidder_id:'合成甲方建设有限公司'}});
 await page.goto(base+'#/projects');await page.reload({waitUntil:'networkidle'});await page.getByRole('row').filter({hasText:'OCR人员校正（合成）'}).getByRole('button',{name:'打开项目'}).click();await page.locator('#reader-title').waitFor();await page.locator('nav.project-nav [data-view=investigation]').click();await page.locator('#personnel-panel > summary').click();await page.getByRole('button',{name:'从材料补充人员信息'}).click();await page.locator('#personnel-dialog [data-person-ocr]').waitFor({state:'visible'});if(await page.locator('[name=correction_note]').isVisible())throw Error('OCR校正字段默认未收起');await page.locator('[name=manual_ocr_correction]').check();await page.locator('[name=correction_note]').waitFor({state:'visible'});await page.locator('#personnel-dialog [data-person-cancel]').click();
 // Alert-style investigation regression uses real deterministic APIs and the production dist.
 const alertCase=(await (await api.post('/api/cases',{data:{name:'整页线索复核验收（合成）'}})).json()).id;
 await api.put(`/api/cases/${alertCase}/lot-scope`,{data:{mode:'single',lot_id:'L01'}});
 for(const bidder of ['甲','乙'])await add(alertCase,bidder+'联系表.txt','联系电话：13812345678\n联系电话：13987654321',bidder);
 const screened=await api.post(`/api/cases/${alertCase}/screen`);if(!screened.ok())throw Error('alert screen '+await screened.text());
 await page.goto(`${base}/#/projects/${alertCase}/investigation`);await page.locator('[data-group-filter]').waitFor();
 if(await page.locator('.investigation-detail').count())throw Error('清单默认打开了详情');
 await page.locator('[data-group-filter]').selectOption('extract_and_link_entities');
 const phone=page.locator('[data-investigation-select]').filter({hasText:'138****5678'});await phone.waitFor();
 const firstKey=await phone.getAttribute('data-investigation-select');await phone.click();
 await page.locator('[data-investigation-heading]').waitFor();if(await page.locator('[data-investigation-list]').count())throw Error('详情仍显示并排清单');
 const originalRoute=await page.evaluate(()=>location.hash);if(!originalRoute.includes('/results/'))throw Error('详情缺少可刷新路由');
 const review=page.locator('.investigation-detail [data-version-review]').first();await review.click();
 const versionId=await page.locator('.investigation-detail [data-inline-review]').first().getAttribute('data-inline-review');
 await page.locator('#version-decision').selectOption('needs_more');await page.locator('#version-note').fill('隔离验收：核对号码归属');
 const saved=page.waitForResponse(r=>r.url().includes(`/api/finding-versions/${versionId}/reviews`)&&r.request().method()==='POST');
 await page.locator('#version-review-form button').click();if(!(await saved).ok())throw Error('复核API未成功');
 await page.locator('.investigation-detail').getByText('最近复核：需补充 · 隔离验收：核对号码归属',{exact:true}).waitFor();
 const receipts=(await (await api.get(`/api/cases/${alertCase}/findings`)).json()).findings;
 if(!receipts.find(f=>f.id===versionId)?.reviews.some(r=>r.note==='隔离验收：核对号码归属'&&r.decision==='needs_more'))throw Error('复核未保存到真实API');
 await page.reload();await page.locator('.investigation-detail').getByText('最近复核：需补充 · 隔离验收：核对号码归属',{exact:true}).waitFor();
 if(await page.evaluate(()=>location.hash)!==originalRoute)throw Error('刷新丢失详情路由');
 await page.locator('[data-investigation-back]').click();await page.locator('[data-group-filter]').waitFor();
 if(await page.locator('[data-group-filter]').inputValue()!=='extract_and_link_entities')throw Error('返回丢失筛选');
 if(await page.locator(`[data-investigation-select="${firstKey}"]`).evaluate(el=>el!==document.activeElement))throw Error('返回没有恢复线索焦点');
 await page.locator('[data-investigation-select]').filter({hasText:'139****4321'}).click();
 await page.locator('.investigation-detail').getByText(/139\*\*\*\*4321/).first().waitFor();
 if((await page.locator('.investigation-detail').innerText()).includes('138****5678'))throw Error('切换线索混入前项号码');
 if(await page.locator('.investigation-detail').getByText('最近复核：需补充 · 隔离验收：核对号码归属',{exact:true}).count())throw Error('切换线索混入前项复核');
 await page.screenshot({path:join(out,'alert-detail.png')});
 if(errors.length)throw Error(errors.join(';'));const result={result:'pass',panelOnDemand:true,formOnlyOnDemand:true,baseVisibleControls:baseInputs,automaticOwnership:true,conditionalFields:true,crossDocumentSources:true,staleAndRerun:true,relatedChecks:true,report:true,unknownLotBlocked:true,realOcrConditional:true,alertListDetail:true,realApiReviewReceipt:true,refreshReview:true,returnFilterAndFocus:true,isolatedCandidateSwitch:true,mobileOverflow:false,pageErrors:errors};writeFileSync(join(out,'browser.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{if(browser)await browser.close();if(api)await api.dispose();if(server.exitCode===null){server.kill('SIGTERM');await new Promise(r=>server.once('exit',r))}rmSync(root,{recursive:true,force:true})}
