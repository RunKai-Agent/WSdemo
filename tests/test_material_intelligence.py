"""Real ONNX/CV + cross-module API, human review and report acceptance."""
import io,json,os
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image,ImageDraw
from test_p4_agent import AgentTests
from test_p3_api import P3ApiTests
from backend.db import db
from backend.material_analysis import store,jobs,index,semantic,visual
from backend.agent import store as runs,graph

MODEL_DIR='/Users/mike_cheng/Desktop/bid-investigation-agent/data/analysis-models'
class IntelligenceTests(P3ApiTests):
 def setUp(self):
  super().setUp();runs.initialize_agent();g=patch.object(graph,'DATA_DIR',self.root/'data');g.start();self.addCleanup(g.stop);p=patch.dict(os.environ,{'BIAOZHENG_MATERIAL_ANALYSIS':'1','BIAOZHENG_ANALYSIS_MODEL_DIR':MODEL_DIR});p.start();self.addCleanup(p.stop);store.install()
 def analyze(self):
  ident=jobs.create(self.cid);jobs.work(ident);value=jobs.get(self.cid,ident);self.assertEqual(value['status'],'completed',value);return value
 def test_real_semantics_paraphrase_reorder_and_unrelated_negative(self):
  self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。\n施工完成后组织项目人员验收。','bid','甲');self.add('乙.txt','工作结束后安排工程验收。\n为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙')
  value=self.analyze();items=store.current(self.cid,value['input_key']);self.assertTrue(any(x['kind']=='semantic' for x in items),items)
  v=semantic.embeddings(['施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','合同约定付款期限三十天，违约依约处理。']);self.assertGreater(float(v[0]@v[1]),float(v[0]@v[2]))
 def test_template_semantic_matching_is_explained_not_issue(self):
  text='项目施工现场采用喷雾装置抑制扬尘，并对运料车辆实行覆盖管理。';self.add('招标.txt',text,'tender_template');self.add('甲.txt',text,'bid','甲');self.add('乙.txt',text,'bid','乙');value=self.analyze();items=store.current(self.cid,value['input_key']);self.assertTrue(items);self.assertTrue(all(x['state']=='explained' for x in items if x['kind']=='semantic'))
 def test_common_calculation_requires_real_mismatch_and_excludes_template(self):
  self.add('甲.txt','运输费计算记录：17×23=398。另行确认计价单位。','bid','甲');self.add('乙.txt','运输费计算记录：17×23=398。另行确认计价单位。','bid','乙');value=self.analyze();self.assertTrue(any(x['kind']=='special' for x in store.current(self.cid,value['input_key'])))
  self.add('模板.txt','运输费计算记录：17×23=398。另行确认计价单位。','tender_template');value=self.analyze();self.assertFalse(any(x['kind']=='special' for x in store.current(self.cid,value['input_key'])))
 def pattern(self):
  image=Image.new('RGB',(420,300),'white');draw=ImageDraw.Draw(image);random=np.random.default_rng(123)
  for x,y,r in random.integers([10,10,3],[400,280,18],size=(90,3)):draw.ellipse((int(x-r),int(y-r),int(x+r),int(y+r)),outline=(20,30,80),width=2)
  return image
 def register_region(self,file,image):
  from backend.material_analysis.index import _region
  with db() as c:r=dict(c.execute('SELECT id,name,sha,kind FROM files WHERE id=?',(file,)).fetchone());rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.cid,)).fetchone()[0]
  return _region(self.cid,rev,r,image,1,[.1,.1,.8,.8],[])
 def test_real_cv_crop_rotation_region_validation_and_source_api(self):
  a=self.add('图件甲.txt','图件对应说明属于甲方','bid','甲');b=self.add('图件乙.txt','图件对应说明属于乙方','bid','乙');image=self.pattern();first=self.register_region(a,image);second=self.register_region(b,image.crop((40,20,400,280)).rotate(7,expand=True,fillcolor='white'))
  va=store.read_source(self.cid,first);vb=store.read_source(self.cid,second);match=visual.compare(va['payload']['image_hash'],vb['payload']['image_hash'],force=True);self.assertTrue(match['matched'],match)
  r=self.client.get(f'/api/cases/{self.cid}/evidence/{first}');self.assertEqual(r.status_code,200);region=self.client.get(r.json()['region_url']);self.assertEqual(region.status_code,200);self.assertTrue(region.content.startswith(b'\x89PNG'))
  (index.regions_dir()/va['payload']['image_hash']).write_bytes(b'broken');self.assertEqual(self.client.get(r.json()['region_url']).status_code,404)
 def test_append_publication_same_revision_review_and_report(self):
  self.add('甲.txt','施工费用：17×23=398。','bid','甲');self.add('乙.txt','施工费用：17×23=398。','bid','乙');self.client.post(f'/api/cases/{self.cid}/screen');value=self.analyze();rows=store.current(self.cid,value['input_key']);row=rows[0]
  response=self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'needs_more','note':'请核对模板来源'});self.assertEqual(response.status_code,201,response.text)
  p={**row['payload'],'reason':'已根据新增核查结果解释对应范围。'};new=store.publish(self.cid,row['revision'],row['input_key'],row['kind'],p,row['evidence_ids'],state='explained',origin='agent',stable_key=row['stable_key'])
  self.assertNotEqual(row['id'],new);self.assertEqual(len(store.current(self.cid,row['input_key'])),len(rows))
  self.assertEqual(self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'confirmed'}).status_code,409)
  self.assertEqual(self.client.post(f'/api/finding-versions/{new}/reviews',json={'decision':'excluded','note':'已核对原文'}).status_code,201)
  versions=self.client.get('/api/findings/'+row['stable_key']+'/versions');self.assertEqual(len(versions.json()['versions']),2)
  from backend.reports.service import snapshot
  report=snapshot(self.cid,True);self.assertTrue(report['risk_summary']['reviewed_exclusions']);from backend.reports.reading import render_html
  html=render_html(report,'test').decode();self.assertIn('调查结论',html);self.assertIn('已核对原文',html)
 def test_original_source_tamper_blocks_review_and_cross_case(self):
  a=self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙');value=self.analyze();row=store.current(self.cid,value['input_key'])[0];eid=row['evidence_ids'][0]
  self.assertFalse(store.verify('different-case',eid));(self.root/'data'/a).write_text('tampered')
  self.assertEqual(self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'confirmed'}).status_code,409)
 def discovery_model(self,rid,instruction,context):
  if '下一步要检索' in instruction:return {'query':'人员 别名 职责','question':'核对人员别名与本次编制职责的跨附件对应'}
  if '提出至多2个' in instruction:
   refs=[s['source'] for s in context['sources']];return {'hypotheses':[{'statement':'核对附件明示别名与本次编制职责是否指向同一人员','evidence_ids':refs[:2],'normal_explanations':['同名异人','历史职责或不同项目']}]} if len(refs)>=2 else {'hypotheses':[]}
  if context.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in context['tasks']]}
  if context.get('phase')=='conclusion':
   refs=list(context['source_excerpts']);q=[{'evidence_id':eid,'quote':context['source_excerpts'][eid]} for eid in refs[:2]]
   return {'outcomes':[{'hypothesis_id':h['id'],'status':'supported','reason':'合成材料中的人员、别名和本次职责存在明示对应，只核对材料记载事实。','facts':q,'normal_checks':q,'remaining':[]} for h in context['hypotheses']]}
  return {'tool':'finish','reason':'已有原文可供独立复核'}
 def test_zero_initial_clue_autonomous_discovery_publish_review_report(self):
  self.add('附件一.txt','姓名：合成甲明；别名：合成乙名。','supplement');self.add('附件二.txt','人员：合成乙名；本次职责：为甲方和乙方准备本次投标文件。','supplement');screen=self.client.post(f'/api/cases/{self.cid}/screen').json();self.assertEqual(screen['presentation']['clue_count'],0)
  rid=runs.create(self.cid)
  with patch.object(__import__('backend.agent.model',fromlist=['call_json']),'call_json',side_effect=self.discovery_model),patch.object(graph,'call_json',side_effect=self.discovery_model):result=graph.run_graph(rid)
  self.assertEqual(runs.run_row(rid)['status'],'completed');self.assertEqual(result['material_discovery']['new_hypotheses'],1);rows=store.current(self.cid);self.assertTrue(any(r['kind']=='discovery' for r in rows));self.assertFalse(self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['items']);self.assertTrue(any(h['status']=='closed' for h in result['hypotheses']))
  response=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(response.status_code,201,response.text);html=self.client.get('/api/reports/'+response.json()['id']+'/html').text;self.assertIn('调查结论',html)
 def test_common_deviation_has_reference_and_normal_typo_is_not_issue(self):
  template='本项目施工组织采用双层防护围栏，夜间施工设置连续警示照明，并安排专人检查安全措施。'
  changed=template.replace('连续警示','连序警示')
  self.add('招标要求.txt',template,'tender_template');self.add('甲.txt',changed,'bid','甲');self.add('乙.txt',changed,'bid','乙');value=self.analyze();special=[r for r in store.current(self.cid,value['input_key']) if r['kind']=='special'];self.assertFalse(special);self.assertEqual(self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['active_count'],0)
 def test_image_template_and_low_texture_negative(self):
  f1=self.add('甲.txt','甲图示附件','bid','甲');f2=self.add('乙.txt','乙图示附件','bid','乙');f3=self.add('模板.txt','共同厂家提供的标准图示','tender_template');image=self.pattern()
  a=self.register_region(f1,image);self.register_region(f2,image);self.register_region(f3,image)
  row=store.read_source(self.cid,a);white=self.register_region(f1,Image.new('RGB',(420,300),'white'));self.assertFalse(visual.compare(store.read_source(self.cid,white)['payload']['image_hash'],store.read_source(self.cid,white)['payload']['image_hash'])['matched'])
  from backend.material_analysis import checks
  job={'case_id':self.cid,'revision':row['revision'],'input_key':store.digest(store.manifest(self.cid))};checks.visual_checks(job,lambda:None);self.assertTrue(all(r['state']=='explained' for r in store.current(self.cid) if r['kind']=='visual'))
 def test_relation_exact_identity_alias_and_no_same_name_merge(self):
  self.add('甲人员.txt','人员：王明；证件编号：110101199001011237；本次职责：编制。','supplement');self.add('乙人员.txt','人员：王明；证件编号：110101199002021237；本次职责：编制。','supplement');v=self.analyze();self.assertFalse(index.relations(self.cid,v['revision'])['items'])
  self.add('别名附件.txt','姓名：李月；别名：王明；本次职责：历史项目咨询。','supplement');v=self.analyze();relations=index.relations(self.cid,v['revision']);self.assertTrue(relations['items']);r=store.read_source(self.cid,relations['items'][0]['source']);self.assertFalse(r['payload']['identifier_equal']);self.assertTrue(r['payload']['declared_alias_equal']);self.assertTrue(store.verify(self.cid,r['id']));self.assertEqual(len(self.client.get(f"/api/cases/{self.cid}/evidence/{r['id']}").json()['parent_sources']),2)
 def test_cancel_checkpoint_resume_vector_cache_and_stale_reviews(self):
  self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙');v=self.analyze();ident=v['id'];row=store.current(self.cid,v['input_key'])[0]
  with db() as c:n=c.execute('SELECT COUNT(*) FROM material_vectors').fetchone()[0]
  self.assertEqual(jobs.create(self.cid),ident)
  self.assertEqual(self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'needs_more','note':'旧版本意见保留'}).status_code,201)
  self.add('补充.txt','已补充本轮方案核对说明。','supplement');self.assertTrue(jobs.get(self.cid)['stale']);self.assertEqual(self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'confirmed'}).status_code,409)
  ident2=jobs.create(self.cid);self.assertNotEqual(ident2,ident);self.client.post(f'/api/cases/{self.cid}/material-analysis/cancel');self.assertEqual(jobs.get(self.cid)['status'],'cancelled');self.assertEqual(jobs.create(self.cid),ident2);jobs.work(ident2);self.assertEqual(jobs.get(self.cid)['status'],'completed')
  current=store.current(self.cid);self.assertTrue(current);self.assertTrue(all(not r['reviews'] for r in current));self.assertTrue(any(r['reviews'] for r in store.current(self.cid,include_history=True)))
  with db() as c:self.assertGreaterEqual(c.execute('SELECT COUNT(*) FROM material_vectors').fetchone()[0],n)
 def test_unified_counts_review_readback_and_business_copy(self):
  self.add('甲.txt','施工费用：17×23=398。','bid','甲');self.add('乙.txt','施工费用：17×23=398。','bid','乙');self.client.post(f'/api/cases/{self.cid}/screen');v=self.analyze();row=store.current(self.cid,v['input_key'])[0]
  p={**row['payload'],'reason':'见材料（material:'+('a'*32)+'），双方上传内容存在对应。'};new=store.publish(self.cid,row['revision'],row['input_key'],row['kind'],p,row['evidence_ids'],stable_key=row['stable_key']);view=self.client.get(f'/api/cases/{self.cid}/material-analysis').json();self.assertNotIn('material:',view['items'][0]['reason']);overview=self.client.get(f'/api/cases/{self.cid}/overview').json();self.assertEqual(overview['unified_active_count'],view['active_count']);self.assertEqual(view['active_count'],1)
  response=self.client.post(f'/api/finding-versions/{new}/reviews',json={'decision':'excluded','note':'模板解释'});self.assertEqual(response.status_code,201,response.text);self.assertEqual(self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['active_count'],0)
 def test_docx_embedded_image_extract_and_no_page_guess(self):
  import zipfile
  image=self.pattern();raw=io.BytesIO();image.save(raw,'PNG');data=io.BytesIO()
  with zipfile.ZipFile(data,'w') as archive:
   archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>施工现场使用雾炮设备降尘，运输车辆覆盖篷布。</w:t></w:r></w:p></w:body></w:document>')
   archive.writestr('word/media/image1.png',raw.getvalue())
  response=self.client.post('/api/cases/'+self.cid+'/files',files={'files':('自定义图件.docx',data.getvalue(),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});self.assertEqual(response.status_code,200);self.assertNotIn('error',response.json()[0]);file=self.client.get(f'/api/cases/{self.cid}').json()['files'][0];self.client.put(f"/api/cases/{self.cid}/files/{file['id']}/role",json={'role':'bid','bidder_id':'甲'});v=self.analyze();regions=index.items(self.cid,v['revision'],'region');self.assertEqual(len(regions),1);self.assertIsNone(regions[0]['payload']['page']);self.assertTrue(regions[0]['payload']['quality'])
 def test_missing_model_is_explicit_no_network_and_prior_results_preserved(self):
  self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙');v=self.analyze();before=store.current(self.cid)
  self.add('新增.txt','新增范围字段。','supplement');ident=jobs.create(self.cid)
  with patch.dict(os.environ,{'BIAOZHENG_ANALYSIS_MODEL_DIR':str(self.root/'missing-model')}),patch('urllib.request.urlopen',side_effect=AssertionError('implicit network')):jobs.work(ident)
  self.assertEqual(jobs.get(self.cid)['error'],'semantic_model_not_ready');self.assertEqual(len(store.current(self.cid,include_history=True)),len(before));self.assertIn('语义核查暂不可用',self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['notice'])

 def test_agent_supplement_resume_uses_new_source_and_keeps_old_report(self):
  file=self.add('付款记录.txt','合成付款记录：本页未列明付款方名称。','supplement')
  self.client.post(f'/api/cases/{self.cid}/screen')
  with db() as c:eid=c.execute('SELECT id FROM evidence_records WHERE file_id=?',(file,)).fetchone()[0]
  focus='核对上传付款记录的付款方名称字段；缺失时列出具体缺项。';rid=runs.create(self.cid,focus,[eid])
  def model(rid,instruction,ctx):
   if '下一步要检索' in instruction:return {'query':'付款方','question':'仅检查记录字段'}
   if '提出至多2个' in instruction:return {'hypotheses':[]}
   if ctx.get('phase')=='planning':return {'tool':'finish','reason':'当前指定原文已完整读取'}
   if ctx.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in ctx['tasks']]}
   refs=ctx['source_excerpts'];found=next(((k,v) for k,v in refs.items() if '付款方名称：合成甲公司' in v),None)
   chosen=[{'evidence_id':k,'quote':v} for k,v in refs.items()]
   return {'outcomes':[{'hypothesis_id':h['id'],'status':'explained' if found else 'needs_materials','reason':'补充说明已列明付款方为合成甲公司，仅核对上传字段。' if found else '上传付款记录未列明付款方名称。','facts':chosen,'normal_checks':chosen,'remaining':[] if found else ['请补充付款记录对应的付款方名称']} for h in ctx['hypotheses']]}
  patches=[patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model)]
  for p in patches:p.start()
  try:
   graph.run_graph(rid);self.assertEqual(runs.run_row(rid)['status'],'waiting_input')
   response=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(response.status_code,201,response.text);report=response.json()['id'];old=self.client.get('/api/reports/'+report+'/pdf').content
   self.add('补充说明.txt','对应合成付款记录，付款方名称：合成甲公司。','supplement')
   with patch('backend.api.agent.submit'):r=self.client.post('/api/runs/'+rid+'/resume',json={'note':'已补充付款方名称'})
   self.assertEqual(r.status_code,202,r.text);new=r.json()['run_id'];self.assertNotEqual(new,rid);result=graph.run_graph(new);self.assertEqual(runs.run_row(new)['status'],'completed',result);self.assertTrue(any(h['status']=='explained' for h in result['hypotheses']));self.assertEqual(self.client.get('/api/reports/'+report+'/pdf').content,old)
   response=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(response.status_code,201,response.text);html=self.client.get('/api/reports/'+response.json()['id']+'/html').text;self.assertIn('合成甲公司',html)
  finally:
   for p in reversed(patches):p.stop()

 def test_pagination_snapshot_rejects_publication_change_and_worker_stop_recovers(self):
  self.add('甲.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙');ident=jobs.create(self.cid)
  import threading
  stop=threading.Event();stop.set();jobs.work(ident,stop);self.assertEqual(jobs.get(self.cid)['status'],'queued');stop.clear();jobs.work(ident,stop);v=jobs.get(self.cid);self.assertEqual(v['status'],'completed')
  before=self.client.get(f'/api/cases/{self.cid}/material-analysis').json();row=store.current(self.cid)[0];store.publish(self.cid,row['revision'],row['input_key'],row['kind'],{**row['payload'],'reason':'新的解释'},row['evidence_ids'],stable_key=row['stable_key'],state='explained')
  response=self.client.get(f'/api/cases/{self.cid}/material-analysis',params={'offset':10,'snapshot_ref':before['snapshot_ref']});self.assertEqual(response.status_code,409)
 def test_visual_candidate_agent_publication_review_report_full_path(self):
  import zipfile
  for name,bidder,image in [('甲图件.docx','甲',self.pattern()),('乙图件.docx','乙',self.pattern().crop((20,10,410,290)).rotate(5,expand=True,fillcolor='white'))]:
   image_bytes=io.BytesIO();image.save(image_bytes,'PNG');raw=io.BytesIO()
   with zipfile.ZipFile(raw,'w') as archive:
    archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>本次自定义施工图件说明</w:t></w:r></w:p></w:body></w:document>');archive.writestr('word/media/image1.png',image_bytes.getvalue())
   self.client.post(f'/api/cases/{self.cid}/files',files={'files':(name,raw.getvalue(),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')});file=next(f for f in self.client.get(f'/api/cases/{self.cid}').json()['files'] if f['name']==name);self.client.put(f"/api/cases/{self.cid}/files/{file['id']}/role",json={'role':'bid','bidder_id':bidder})
  def model(rid,instruction,ctx):
   if '下一步要检索' in instruction:return {'query':'图件来源','question':'检查图件用途'}
   if '提出至多2个' in instruction:return {'hypotheses':[]}
   if ctx.get('phase')=='planning':return {'tool':'finish','reason':'已有区域工具记录'}
   if ctx.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in ctx['tasks']]}
   quote=[{'evidence_id':k,'quote':v} for k,v in ctx['source_excerpts'].items() if k.startswith('material:') and '图像区域' in v]
   return {'outcomes':[{'hypothesis_id':h['id'],'status':'needs_materials','reason':'工具记录支持区域对应；仍需核对图件是否有共同公开来源。','facts':quote,'normal_checks':quote,'remaining':['请补充双方施工图件的来源或合法共同使用说明']} for h in ctx['hypotheses']]}
  rid=runs.create(self.cid)
  with patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model):graph.run_graph(rid)
  self.assertEqual(runs.run_row(rid)['status'],'completed');rows=store.current(self.cid);row=next(r for r in rows if r['kind']=='visual');self.assertEqual(row['state'],'candidate');self.assertEqual(self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['active_count'],0)
  self.assertEqual(self.client.post(f"/api/finding-versions/{row['id']}/reviews",json={'decision':'needs_more','note':'核对图件来源'}).status_code,201)
  r=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(r.status_code,201,r.text);html=self.client.get('/api/reports/'+r.json()['id']+'/html').text;self.assertNotIn('请补充双方施工图件',html);self.assertNotIn('material:',__import__('re').sub(r'data-evidence-ids="[^"]*"','',html))
 def test_real_semantic_candidate_enters_agent_and_report_with_sources(self):
  self.add('甲方案.txt','施工现场使用雾炮设备降尘，运输车辆覆盖篷布。','bid','甲');self.add('乙方案.txt','为控制扬尘采用喷雾装置，运料车辆采取遮盖措施。','bid','乙')
  def model(rid,instruction,ctx):
   if '下一步要检索' in instruction:return {'query':'扬尘方案共同来源','question':'核对共同要求'}
   if '提出至多2个' in instruction:return {'hypotheses':[]}
   if ctx.get('phase')=='planning':return {'tool':'finish','reason':'双方来源已读，需补充共同要求'}
   if ctx.get('phase')=='independent_review':return {'reviews':[{'hypothesis_id':h['id'],'valid':True,'remaining':[]} for h in ctx['tasks']]}
   quote=[{'evidence_id':k,'quote':v} for k,v in ctx['source_excerpts'].items()]
   return {'outcomes':[{'hypothesis_id':h['id'],'status':'needs_materials','reason':'双方描述涉及扬尘控制和运输遮盖，现有原文不足以排除共同技术要求。','facts':quote,'normal_checks':quote,'remaining':['请补充对应扬尘控制措施的招标技术要求以核对共同来源']} for h in ctx['hypotheses']]}
  rid=runs.create(self.cid)
  with patch.object(graph,'call_json',side_effect=model),patch('backend.agent.model.call_json',side_effect=model):graph.run_graph(rid)
  row=next(r for r in store.current(self.cid) if r['kind']=='semantic');self.assertEqual(row['origin'],'screen');self.assertIn(row['state'],('candidate','explained'));self.assertEqual(self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['material_count'],0);self.assertTrue(all(store.verify(self.cid,e) for e in row['evidence_ids']))
  report=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True});self.assertEqual(report.status_code,201,report.text);self.assertNotIn('请补充对应扬尘控制措施',self.client.get('/api/reports/'+report.json()['id']+'/html').text)

 def test_different_chunks_in_same_original_block_keep_distinct_publications(self):
  self.add('甲长文.txt','本项目独立施工组织说明。'*45,'bid','甲');self.add('乙长文.txt','本项目独立施工组织说明。'*45,'bid','乙');index.build(self.cid)
  with db() as c:rev=c.execute('SELECT revision FROM case_revisions WHERE case_id=?',(self.cid,)).fetchone()[0]
  chunks=index.items(self.cid,rev,'text');left=[r for r in chunks if r['bidder_id']=='甲'];right=[r for r in chunks if r['bidder_id']=='乙'];self.assertGreaterEqual(len(left),2);key=store.digest(store.manifest(self.cid));payload={'title':'片段对应','reason':'不同位置的对应候选'}
  for a,b in zip(left[:2],right[:2]):store.publish(self.cid,rev,key,'semantic',payload,[a['id'],b['id']])
  rows=store.current(self.cid,key);self.assertEqual(len(rows),2);self.assertEqual(len({r['stable_key'] for r in rows}),2)
