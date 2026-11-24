"""Remediation regressions: original anchors, declarations and resumable imports."""
import io
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from reportlab.pdfgen.canvas import Canvas
from pypdf import PdfWriter
from pypdf.xmp import XmpInformation

from tests.test_p2_api import P2ApiTests
from backend.db import database,db
from backend.ingestion import upload_jobs
from backend.ingestion.file_metadata import extract_file_metadata,author_key
from backend.ingestion.segments import segments,retrieval_text,token_upper_bound,contextual_blocks


def pdf_text(pages=1):
    buffer=io.BytesIO()
    canvas=Canvas(buffer,pagesize=(600,800))
    for number in range(pages):
        canvas.drawString(70,700,'Source formula 17 x 23 = 398; separate note')
        canvas.drawString(70,650,'Unrelated line on the same page')
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


class RectificationTests(unittest.TestCase):
    def setUp(self):
        P2ApiTests.setUp(self)
        for target in ('backend.agent.graph.DATA_DIR','backend.config.DATA_DIR'):
            handle=patch(target,self.root/'data')
            handle.start();self.addCleanup(handle.stop)
        handle=patch('backend.tools.service.ROOT',self.root)
        handle.start();self.addCleanup(handle.stop)
        from backend.agent.store import initialize_agent
        from backend.material_analysis.store import install
        initialize_agent();install()
        self.cid=self.client.post('/api/cases',json={'name':'整改合成验收'}).json()['id']

    def tearDown(self):
        P2ApiTests.tearDown(self)

    def enqueue(self,raw,name='source.pdf'):
        response=self.client.post(f'/api/cases/{self.cid}/files?background=true',
            files={'files':(name,raw,'application/pdf')})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()[0]

    @unittest.skipUnless(Path('/usr/bin/textutil').is_file(),'macOS Word 97 文件生成器不可用')
    def test_legacy_word_utf8_author(self):
        import subprocess
        source=self.root/'author.txt';source.write_text('Declared author fixture')
        original=self.root/'author.doc'
        subprocess.run(['/usr/bin/textutil','-convert','doc','-author','整改核验作者 A',
                        '-output',str(original),str(source)],check=True)
        result=extract_file_metadata(original.read_bytes(),'.doc')
        self.assertEqual(result['author_status'],'valid')
        self.assertEqual(result['fields']['author']['value'],'整改核验作者 A')
        self.assertIn('PIDSI_AUTHOR',result['fields']['author']['location'])

    def test_workbench_header_and_record_pagination(self):
        self.client.post(f'/api/cases/{self.cid}/files',
                         files={'files':('材料.txt','招标正文内容'.encode(),'text/plain')})
        snapshot=self.client.post(f'/api/cases/{self.cid}/screen').json()
        base=f'/api/cases/{self.cid}/screen/'
        with patch('backend.api.p3.loads_snapshot',side_effect=AssertionError('large snapshot read')):
            header=self.client.get(base+'workbench').json()['result']
        self.assertEqual(header['snapshot_key'],snapshot['snapshot_key'])
        self.assertNotIn('results',header)
        first=self.client.get(base+'records',params={'snapshot_key':header['snapshot_key']}).json()
        second=self.client.get(base+'records',params={'snapshot_key':header['snapshot_key'],'offset':6}).json()
        self.assertEqual(first['total'],len(snapshot['results']))
        self.assertEqual(len(first['items']),min(6,first['total']))
        self.assertEqual([x['original_group_index'] for x in second['items']],
                         list(range(6,min(12,first['total']))))
        self.assertEqual(self.client.get(base+'records',params={'snapshot_key':'old'}).status_code,409)

    def test_formula_retained_at_segment_boundary(self):
        expression='68.5 × 37.2 = 2548.70'
        document='无缝正文'*10+expression+'其余条款不适用。'
        values=list(segments(document,limit=45))
        self.assertEqual(''.join(value for _,value in values),document)
        self.assertTrue(any(expression in value for _,value in values))

    def test_pdf_preview_exact_hit_and_case_scope(self):
        from backend.tools.service import load_case,set_metadata
        value=self.enqueue(pdf_text())
        upload_jobs.process(value['task_id'])
        result=upload_jobs.status(self.cid,value['task_id'])
        self.assertEqual(result['status'],'completed',result)
        fid=result['result']['file_id']
        set_metadata(self.cid,fid,'bid','合成甲方有限公司')
        _,documents=load_case(self.cid)
        block=next(b for b in documents[0]['blocks'] if 'Source formula' in b['text'])
        ref=block['source'];text=block['text']
        start=text.index('17 x 23');end=text.index(';')
        index=self.client.post(f'/api/cases/{self.cid}/evidence-index',json={'ids':[ref]}).json()['sources'][0]
        self.assertEqual(index['bidder_id'],'合成甲方有限公司')
        response=self.client.get(f'/api/cases/{self.cid}/evidence/{ref}/preview?start={start}&end={end}')
        self.assertEqual(response.status_code,200,response.text[:200])
        from PIL import Image
        image=Image.open(io.BytesIO(response.content))
        self.assertLess(image.width,300);self.assertLess(image.height,50)
        self.assertEqual(self.client.get(f'/api/cases/{self.cid}/evidence/{ref}/preview?start=0&end=999').status_code,422)
        other=self.client.post('/api/cases',json={'name':'隔离'}).json()['id']
        self.assertEqual(self.client.get(f'/api/cases/{other}/evidence/{ref}/preview').status_code,404)
        range_response=self.client.get(f'/api/files/{fid}',headers={'Range':'bytes=0-99'})
        self.assertEqual(range_response.status_code,206)
        self.assertEqual(len(range_response.content),100)

    def test_background_resume_cancel_and_purge(self):
        raw=pdf_text(5);value=self.enqueue(raw);job=value['task_id']
        stop=threading.Event()
        original=upload_jobs.parse_pdf
        def interrupted(path,**kwargs):
            callback=kwargs['checkpoint']
            def checkpoint(number,*args):
                callback(number,*args)
                if number==2:stop.set()
            kwargs['checkpoint']=checkpoint
            return original(path,**kwargs)
        with patch.object(upload_jobs,'parse_pdf',side_effect=interrupted):
            upload_jobs.process(job,stop)
        state=upload_jobs.status(self.cid,job)
        self.assertEqual((state['status'],state['pages_done']),('queued',2))
        with db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM parse_page_checkpoints WHERE job_id=?',(job,)).fetchone()[0],2)
        upload_jobs.process(job)
        state=upload_jobs.status(self.cid,job)
        self.assertEqual(state['status'],'completed',state)
        parsed=self.client.get(f'/api/files/{job}/parse').json()
        self.assertEqual({b['page'] for b in parsed['blocks']},set(range(1,6)))
        self.assertEqual(len([b for b in parsed['blocks'] if 'Source formula' in b['text']]),5)
        self.assertFalse(upload_jobs._path(job).exists())
        second=self.enqueue(raw,'cancelled.pdf')['task_id']
        self.assertEqual(self.client.delete(f'/api/cases/{self.cid}/parse-jobs/{second}').json()['status'],'cancelled')
        self.assertFalse(upload_jobs._path(second).exists())
        third=self.enqueue(raw,'purge.pdf')['task_id']
        self.assertEqual(self.client.delete(f'/api/cases/{self.cid}').status_code,200)
        self.assertFalse(upload_jobs._path(third).exists())
        self.assertFalse((self.root/'data'/job).exists())

    def test_transient_failure_can_resume_without_reupload(self):
        raw=pdf_text(4);job=self.enqueue(raw)['task_id']
        from backend.ingestion.structured import parse_pdf
        def temporary(path,**kwargs):
            callback=kwargs['checkpoint']
            def checkpoint(number,*args):
                callback(number,*args)
                if number==2:raise RuntimeError('synthetic interruption')
            kwargs['checkpoint']=checkpoint
            return parse_pdf(path,**kwargs)
        with patch.object(upload_jobs,'parse_pdf',side_effect=temporary):upload_jobs.process(job)
        self.assertEqual(upload_jobs.status(self.cid,job)['status'],'interrupted')
        self.assertTrue(upload_jobs._path(job).exists())
        self.assertEqual(self.client.post(f'/api/cases/{self.cid}/parse-jobs/{job}/resume').json()['status'],'queued')
        upload_jobs.process(job)
        self.assertEqual(upload_jobs.status(self.cid,job)['result']['pages'],4)

    def test_rotated_pdf_uses_text_fallback(self):
        from pypdf import PdfReader
        from backend.tools.service import load_case,set_metadata
        original=PdfReader(io.BytesIO(pdf_text()));writer=PdfWriter()
        writer.add_page(original.pages[0].rotate(90));raw=io.BytesIO();writer.write(raw)
        job=self.enqueue(raw.getvalue())['task_id'];upload_jobs.process(job)
        self.assertEqual(upload_jobs.status(self.cid,job)['status'],'completed')
        set_metadata(self.cid,job,'bid','合成验证公司')
        _,docs=load_case(self.cid);block=docs[0]['blocks'][0]
        self.assertEqual(self.client.get(f"/api/cases/{self.cid}/evidence/{block['source']}/preview").status_code,422)

    def test_author_source_conflict_and_normalization(self):
        def make(info=None,xmp=None):
            w=PdfWriter();w.add_blank_page(width=100,height=100)
            if info:w.add_metadata({'/Author':info})
            if xmp:
                metadata=XmpInformation.create();metadata.dc_creator=[xmp];w.xmp_metadata=metadata
            raw=io.BytesIO();w.write(raw);return raw.getvalue()
        xmp=extract_file_metadata(make(xmp='合成作者'),'.pdf')
        self.assertEqual(xmp['fields']['author']['location'],'PDF XMP dc:creator')
        self.assertEqual(xmp['author_status'],'valid')
        self.assertEqual(extract_file_metadata(make('Alice',' Bob '),'.pdf')['author_status'],'conflict')
        self.assertEqual(extract_file_metadata(make('Microsoft Office User'),'.pdf')['author_status'],'default')
        self.assertEqual(author_key('  ALICE   Li  '),author_key('Alice Li'))

    def test_three_company_calculation_and_single_company(self):
        from backend.material_analysis.adjudication import calculation_groups,calculation_decision
        docs=[{'ref':b,'file_id':b,'bidder':b,'lot':'L','role':'bid','text':'费用测算 17×23=398。另一条 5×2=10。'} for b in ('甲','乙','丙')]
        groups=calculation_groups(docs,[])
        verdict=calculation_decision(next(iter(groups.values())),[])
        self.assertEqual(verdict['subjects'],['丙','乙','甲'])
        self.assertEqual(len(verdict['source_facts']),3)
        self.assertTrue(all(x['value']=='17×23=398' for x in verdict['source_facts']))
        single=calculation_decision(next(iter(calculation_groups(docs[:1],[]).values())),[])
        self.assertEqual(single['decision'],'insufficient')
        self.assertIn('391',single['reason'])
        self.assertFalse(calculation_groups(docs,[{'text':'17×23=398'}]))

    def test_cross_format_author_pending_and_names(self):
        from tests.test_auto_docx import docx,para
        from backend.tools.service import set_metadata
        self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single','lot_id':'L01'})
        writer=PdfWriter();writer.add_blank_page(width=100,height=100);writer.add_metadata({'/Author':'合成作者'});raw=io.BytesIO();writer.write(raw)
        payloads=[('a.pdf',raw.getvalue(),'合成甲方建设有限公司'),('b.docx',docx(para('合成投标材料')),'合成乙方建设有限公司')]
        for name,data,bidder in payloads:
            response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':(name,data,'application/octet-stream')})
            self.assertNotIn('error',response.json()[0])
            set_metadata(self.cid,response.json()[0]['file_id'],'bid',bidder)
        screen=self.client.post(f'/api/cases/{self.cid}/screen')
        self.assertEqual(screen.status_code,200,screen.text)
        group=next(g for g in screen.json()['results'] if g['tool']=='compare_file_metadata')
        candidate=next(x for x in group['findings_candidates'] if x.get('manual_author_review'))
        self.assertEqual(len(candidate['facts']),2)
        self.assertEqual({f['location'] for f in candidate['facts']},{'PDF Info /Author','docProps/core.xml author'})
        view=self.client.get(f'/api/cases/{self.cid}/material-analysis').json()
        pending=next(x for x in view['pending_items'] if x.get('manual_author_review'))
        self.assertEqual({f['bidder_id'] for f in pending['source_facts']},{row[2] for row in payloads})
        with patch.dict('os.environ',{'BIAOZHENG_MATERIAL_ANALYSIS':'1'}):
            response=self.client.post(f'/api/cases/{self.cid}/reports',json={'synthetic':True})
            self.assertEqual(response.status_code,201,response.text)
            html=self.client.get('/api/reports/'+response.json()['id']+'/html').text
            self.assertIn('文件声明作者一致',html)
            self.assertIn('待人工复核',html)
        review=self.client.post('/api/finding-versions/'+pending['id']+'/reviews',json={'decision':'excluded','note':'合成测试模板来源已人工核对'})
        self.assertEqual(review.status_code,201,review.text)
        self.assertFalse(any(x.get('manual_author_review') for x in self.client.get(f'/api/cases/{self.cid}/material-analysis').json()['pending_items']))

    def test_segmentation_profiles_keep_old_sources(self):
        from backend.material_analysis import index,store
        from backend.tools.service import set_metadata,load_case
        response=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('a.txt',('第一条 工程范围。'+'合成条款。'*60+'其余部分除外。').encode(),'text/plain')})
        set_metadata(self.cid,response.json()[0]['file_id'],'bid','合成公司')
        revision,_=load_case(self.cid)
        with patch.dict('os.environ',{'BIAOZHENG_SEGMENTATION':'legacy'}):
            index.build(self.cid)
            old=index.items(self.cid,revision,'text')
            self.assertTrue(old)
        with patch.dict('os.environ',{'BIAOZHENG_SEGMENTATION':'structure'}):
            index.build(self.cid)
            current=index.items(self.cid,revision,'text')
            self.assertTrue(all(v['payload'].get('index_version')==store.VERSION for v in current))
            self.assertTrue(all(store.verify(self.cid,v['id']) for v in old))
        with patch.dict('os.environ',{'BIAOZHENG_SEGMENTATION':'legacy'}):
            self.assertEqual([v['id'] for v in index.items(self.cid,revision,'text')],[v['id'] for v in old])

    def test_structure_token_bound_and_table_context(self):
        text='章节一。'+'工程范围。'*100+'但仅限本标段，其他部分除外。'
        chunks=list(segments(text))
        self.assertEqual(''.join(value for _,value in chunks),text)
        for start,value in chunks:
            self.assertEqual(text[start:start+len(value)],value)
            self.assertLessEqual(token_upper_bound(retrieval_text(value,['其余部分除外。'])),254)
        blocks=[{'text':value,'source':str(i),'location':{},'layout':{'table_id':'表1','table_row':row,'table_column':col}} for i,(value,row,col) in enumerate([('项目',1,1),('金额（元）',1,2),('路面修复',2,1),('1250',2,2)])]
        cell,context,refs=list(contextual_blocks({'blocks':blocks,'cells':[]}))[-1]
        self.assertEqual(cell['text'],'1250')
        self.assertIn('金额（元）',context)
        self.assertIn('项目：路面修复',context)
        self.assertEqual(refs,['2','3'])

    def test_pdf_300mb_limit_contract_and_metadata(self):
        from backend.ingestion.limits import PDF_BYTES,OTHER_BYTES
        self.assertEqual(PDF_BYTES,300*1024*1024)
        self.assertEqual(OTHER_BYTES,15*1024*1024)
        # Reject over 300 MiB without allocating 300 MiB in RAM.
        import asyncio
        async def oversize_chunks():
            block=b'0'*(1024*1024)
            for _ in range(301):
                yield block
        result=asyncio.run(upload_jobs.enqueue_stream(self.cid,'oversize.pdf',oversize_chunks()))
        self.assertEqual(result.get('error'),'文件超过 300 MiB')
        # Metadata extractor uses shared PDF_BYTES limit (accepts 150 MiB, rejects 301 MiB).
        class FakeStat:
            def __init__(self,size):self.st_size=size
        fake_over=self.root/'fake-over.pdf';fake_over.write_bytes(b'%PDF-1.4\n')
        with patch.object(Path,'stat',return_value=FakeStat(301*1024*1024)):
            with self.assertRaises(ValueError):
                extract_file_metadata(fake_over,'.pdf')
        writer=PdfWriter();writer.add_blank_page(width=100,height=100);writer.add_metadata({'/Author':'扩容核验作者'})
        sample=self.root/'meta-150.pdf'
        with sample.open('wb') as f:writer.write(f)
        with patch.object(Path,'stat',return_value=FakeStat(150*1024*1024)):
            meta=extract_file_metadata(sample,'.pdf')
        self.assertEqual(meta['author_status'],'valid')
        self.assertEqual(meta['fields']['author']['value'],'扩容核验作者')

    def test_index_skips_text_only_pdf_pages_but_keeps_embedded_images(self):
        from backend.material_analysis import index
        from backend.tools.service import set_metadata
        from PIL import Image
        # 1) Pure text PDF: index.build should produce text chunks and 0 regions without opening PDFium.
        job_text=self.enqueue(pdf_text(2),'text-only.pdf')['task_id']
        upload_jobs.process(job_text)
        set_metadata(self.cid,job_text,'bid','合成纯文本公司')
        with patch('pypdfium2.PdfDocument',side_effect=AssertionError('should not reopen image-free PDF')):
            cov=index.build(self.cid)
        self.assertGreater(cov['text_chunks'],0)
        self.assertEqual(cov['regions'],0)
        # 2) Mixed PDF (text + embedded image): index.build must still extract the visual region.
        img_path=self.root/'embed.png'
        Image.new('RGB',(120,120),(40,120,200)).save(img_path)
        buf=io.BytesIO();c=Canvas(buf,pagesize=(600,800))
        c.drawString(70,700,'Mixed page header text')
        c.drawImage(str(img_path),70,400,width=120,height=120)
        c.showPage();c.save()
        job_mixed=self.enqueue(buf.getvalue(),'mixed.pdf')['task_id']
        upload_jobs.process(job_mixed)
        set_metadata(self.cid,job_mixed,'bid','合成图文公司')
        cov_mixed=index.build(self.cid)
        self.assertGreaterEqual(cov_mixed['regions'],1)

    def test_mixed_pdf_embedded_image_ocr_populates_effective_text(self):
        # Package B: mixed PDF (text header + embedded Chinese scan image) extracts OCR text with mapped page bbox.
        import pypdfium2 as pdfium
        from reportlab.lib.utils import ImageReader
        doc=pdfium.PdfDocument(str(Path('fixtures/demo/p2/frozen-scan.pdf')))
        page=doc[0];bitmap=page.render(scale=2);img_buf=io.BytesIO()
        bitmap.to_pil().save(img_buf,format='PNG');bitmap.close();page.close();doc.close()
        img_buf.seek(0)
        out=io.BytesIO();c=Canvas(out,pagesize=(600,800))
        c.drawString(50,760,'Header page 1')
        c.drawImage(ImageReader(img_buf),50,150,width=500,height=550)
        c.showPage();c.save()
        job=self.enqueue(out.getvalue(),'mixed-ocr.pdf')['task_id']
        upload_jobs.process(job)
        state=upload_jobs.status(self.cid,job)
        self.assertEqual(state['status'],'completed',state)
        parsed=self.client.get(f'/api/files/{job}/parse').json()
        ocr_blocks=[b for b in parsed['blocks'] if 'pdf_embedded_image_ocr' in b.get('quality_flags',[])]
        self.assertGreaterEqual(len(ocr_blocks),5)
        self.assertTrue(all(len(b['bbox'])==4 and all(0<=v<=1 for v in b['bbox']) for b in ocr_blocks))
        self.assertIn('Header page 1',' '.join(b['text'] for b in parsed['blocks']))

    def test_generalized_rules_sum_error_ocr_candidate_and_discovery(self):
        # Package C & D: natural-language R01/R03/R06, sum calculation error, OCR candidate retention, wider discovery & dynamic steps.
        from backend.material_analysis.adjudication import judge,needs_investigation
        from backend.material_analysis.investigation import discovery_sources
        from backend.agent.graph import route_after_tool
        # 1) Sum calculation error across 2 bidders
        sum_docs=[
            {'ref':'a1','file_id':'fa','bidder':'甲公司','lot':'L1','role':'bid','text':'分项汇总：120 + 230 + 150 = 520 元。'},
            {'ref':'b1','file_id':'fb','bidder':'乙公司','lot':'L1','role':'bid','text':'分项汇总：120 + 230 + 150 = 520 元。'},
        ]
        verdict_sum=judge(sum_docs)
        self.assertEqual(verdict_sum['decision'],'risk')
        self.assertEqual(verdict_sum['rule_id'],'R04')
        # 2) Natural-language authorization ID match (R01)
        nat_docs=[
            {'ref':'a2','file_id':'fa','bidder':'甲公司','lot':'L1','role':'bid','text':'兹委托张某参与本项目投标，身份证号：11010519491231002X。'},
            {'ref':'b2','file_id':'fb','bidder':'乙公司','lot':'L1','role':'bid','text':'本项目委托代理人张某，身份证号：11010519491231002X。'},
        ]
        verdict_id=judge(nat_docs)
        self.assertEqual(verdict_id['decision'],'risk')
        self.assertEqual(verdict_id['rule_id'],'R01')
        # 3) OCR candidate is kept as non-risk but flagged ocr_candidate=True for investigation/review
        ocr_docs=[
            {'ref':'a3','file_id':'fa','bidder':'甲公司','lot':'L1','role':'bid','quality':['verify_ocr'],'text':'工程量测算 17 × 23 = 398 元，项目施工方案特殊约定。'},
            {'ref':'b3','file_id':'fb','bidder':'乙公司','lot':'L1','role':'bid','quality':['verify_ocr'],'text':'工程量测算 17 × 23 = 398 元，项目施工方案特殊约定。'},
        ]
        verdict_ocr=judge(ocr_docs)
        self.assertEqual(verdict_ocr['decision'],'insufficient')
        self.assertTrue(verdict_ocr.get('ocr_candidate'))
        # 4) Discovery sources now cover bid/quote materials, not only supplement
        srcs=[{'id':'m1','role':'bid','name':'甲标书.pdf','file_id':'f1','payload':{'text':'本标段报价安排按保底方案执行，投标总价 1280000.00 元'}}]
        found=discovery_sources(srcs,'报价',[],[])
        self.assertEqual([x['source'] for x in found],['m1'])
        # 5) Dynamic Agent step budget scales with active tasks
        state_many={'tool_history':[{'status':'ok'}],'steps':7,'hypotheses':[{'id':f'h{i}','status':'pending'} for i in range(4)],'active_ids':[f'h{i}' for i in range(4)]}
        self.assertEqual(route_after_tool(state_many),'plan')
        state_done={**state_many,'steps':12}
        self.assertEqual(route_after_tool(state_done),'counter')

    def test_evidence_validation_diagnostics_and_multi_item_isolation(self):
        # Acceptance criteria: distinguish empty_facts / facts_not_relevant / incomplete_subject_coverage,
        # degrade only the failing item to incomplete, and still publish valid items in the same run.
        from backend.agent.graph import _validate_supported_references,final_node,finish_queue
        from backend.agent import store as agent_store
        from backend.tools.service import set_metadata,load_case
        self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single','lot_id':'L01'})
        fa=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('a.txt','投标人名称：甲公司\n分项费用：120 + 230 + 150 = 520 元。\n'.encode(),'text/plain')}).json()[0]['file_id']
        fb=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('b.txt','投标人名称：乙公司\n分项费用：120 + 230 + 150 = 520 元。\n'.encode(),'text/plain')}).json()[0]['file_id']
        set_metadata(self.cid,fa,'bid','甲公司');set_metadata(self.cid,fb,'bid','乙公司')
        rev,docs=load_case(self.cid)
        eid_a=next(b['source'] for d in docs if d['id']==fa for b in d['blocks'] if '520' in b['text'])
        eid_b=next(b['source'] for d in docs if d['id']==fb for b in d['blocks'] if '520' in b['text'])
        task_cmp={'id':'t-cmp','tool':'compare_documents','task_kind':'clue','subjects':['甲公司','乙公司'],'evidence_ids':[eid_a,eid_b]}
        # 1) empty_facts
        err_empty=_validate_supported_references(self.cid,task_cmp,{'facts':[]},{'support_ids':[]},{'source_roles':{}})
        self.assertEqual(err_empty['reason_code'],'empty_facts')
        # 2) facts_not_relevant
        err_irrel=_validate_supported_references(self.cid,{**task_cmp,'evidence_ids':[eid_a]},{'facts':[{'evidence_id':eid_b}]},{'support_ids':[],'tool_history':[]},{'source_roles':{}})
        self.assertEqual(err_irrel['reason_code'],'facts_not_relevant')
        # 3) incomplete_subject_coverage (resolved via DB fallback even when source_roles is empty!)
        err_subj=_validate_supported_references(self.cid,task_cmp,{'facts':[{'evidence_id':eid_a}]},{'support_ids':[],'tool_history':[]},{'source_roles':{}})
        self.assertEqual(err_subj['reason_code'],'incomplete_subject_coverage')
        self.assertEqual(err_subj['missing_subjects'],['乙公司'])
        # 4) Valid both-party coverage passes via DB fallback even if source_roles was truncated
        self.assertIsNone(_validate_supported_references(self.cid,task_cmp,{'facts':[{'evidence_id':eid_a},{'evidence_id':eid_b}]},{'support_ids':[],'tool_history':[]},{'source_roles':{}}))
        # 5) Multi-item final_node + finish_queue: 1 valid supported + 1 incomplete_subject_coverage -> partial publish!
        screen=self.client.post(f'/api/cases/{self.cid}/screen').json()
        run_id='run-multi-iso'
        with db() as c:
            c.execute("INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status,screen_json) VALUES(?,?,?,?,?,?)",
                      (run_id,self.cid,rev,run_id,'running',json.dumps(screen,ensure_ascii=False)))
        t_valid={'id':'t-valid','observation_id':'o1','case_id':self.cid,'lot_id':'L01','subjects':['甲公司','乙公司'],'statement':'核查共同求和算错','scope':'business_anomaly','normal_explanations':['招标模板'],'unresolved':['核对原文'],'support':[],'counterevidence':[],'actions':[],'status':'pending','stop_reason':'','material_revision':rev,'rule_version':'v','tool':'compare_documents','inputs':{},'evidence_ids':[eid_a,eid_b],'task_kind':'clue','risk':{}}
        t_bad={**t_valid,'id':'t-bad','observation_id':'o2','statement':'核查另一项跨主体比对'}
        state={'run_id':run_id,'hypotheses':[t_valid,t_bad],'active_ids':['t-valid','t-bad'],'evidence_ids':[eid_a,eid_b],'support_ids':[eid_a,eid_b],'documents':[{'id':fa,'name':'a.txt','role':'bid','bidder_id':'甲公司'},{'id':fb,'name':'b.txt','role':'bid','bidder_id':'乙公司'}],'summary':[],'case_summary':[],'tool_history':[],'tool_summary':{},'read_ranges':{}}
        model_replies=[
            # Attempt 1: t-valid cites both, t-bad cites only 甲公司 -> triggers 1-shot repair
            {'outcomes':[
                {'hypothesis_id':'t-valid','status':'supported','reason':'双方均写错为520','facts':[{'evidence_id':eid_a,'quote':'120 + 230 + 150 = 520'},{'evidence_id':eid_b,'quote':'120 + 230 + 150 = 520'}],'normal_checks':[{'evidence_id':eid_a,'quote':'分项费用：120 + 230 + 150 = 520 元。'}],'remaining':[]},
                {'hypothesis_id':'t-bad','status':'supported','reason':'仅引单家','facts':[{'evidence_id':eid_a,'quote':'120 + 230 + 150 = 520'}],'normal_checks':[{'evidence_id':eid_a,'quote':'分项费用：120 + 230 + 150 = 520 元。'}],'remaining':[]},
            ]},
            # Attempt 2 (repair still fails on t-bad): must degrade ONLY t-bad, not crash the run!
            {'outcomes':[
                {'hypothesis_id':'t-valid','status':'supported','reason':'双方均写错为520','facts':[{'evidence_id':eid_a,'quote':'120 + 230 + 150 = 520'},{'evidence_id':eid_b,'quote':'120 + 230 + 150 = 520'}],'normal_checks':[{'evidence_id':eid_a,'quote':'分项费用：120 + 230 + 150 = 520 元。'}],'remaining':[]},
                {'hypothesis_id':'t-bad','status':'supported','reason':'仍仅引单家','facts':[{'evidence_id':eid_a,'quote':'120 + 230 + 150 = 520'}],'normal_checks':[{'evidence_id':eid_a,'quote':'分项费用：120 + 230 + 150 = 520 元。'}],'remaining':[]},
            ]},
            # Independent review
            {'reviews':[
                {'hypothesis_id':'t-valid','valid':True,'remaining':[],'reason':'双方原文齐全'},
                {'hypothesis_id':'t-bad','valid':True,'remaining':[],'reason':'单家原文'},
            ]},
        ]
        with patch('backend.agent.graph.call_json',side_effect=model_replies):
            out=final_node(state)
        by_id={h['id']:h for h in out['hypotheses']}
        self.assertEqual(by_id['t-valid']['status'],'supported')
        self.assertEqual(by_id['t-bad']['status'],'incomplete')
        self.assertTrue(any('缺少：乙公司' in msg for msg in by_id['t-bad']['unresolved']))
        # Check diagnostic event was emitted
        with db() as c:
            ev=c.execute("SELECT payload FROM agent_events WHERE run_id=? AND type='evidence_validation_failed' ORDER BY seq DESC LIMIT 1",(run_id,)).fetchone()
        self.assertIsNotNone(ev)
        ev_data=json.loads(ev[0])
        self.assertEqual(ev_data['reason_code'],'incomplete_subject_coverage')
        self.assertEqual(ev_data['hypothesis_id'],'t-bad')
        self.assertEqual(ev_data['missing_subjects'],['乙公司'])
        # finish_queue publishes valid claim and marks run partial (not failed with 0 claims)
        finish_queue({**state,'hypotheses':out['hypotheses']})
        with db() as c:
            saved=c.execute('SELECT status,final_json FROM agent_runs WHERE id=?',(run_id,)).fetchone()
        self.assertEqual(saved['status'],'partial')
        final_data=json.loads(saved['final_json'])
        self.assertTrue(final_data['result_published'])
        self.assertEqual(len(final_data['claims']),1)
        self.assertEqual(set(final_data['claims'][0]['evidence_ids']),{eid_a,eid_b})

    def test_tool_node_does_not_pollute_evidence_ids_and_polluted_checkpoint_recovers(self):
        # Regression: inspect_material_relations returns status=ok with evidence_ids=[], while model passed
        # action.evidence_id='material-task:...' (a task ID). tool_node must NOT write it into evidence_ids,
        # and an existing failed checkpoint that already has 'material-task:...' in tool_history must still recover.
        from backend.agent.graph import tool_node
        from backend.agent.context import request_context
        from backend.tools.service import set_metadata,load_case
        self.client.put(f'/api/cases/{self.cid}/lot-scope',json={'mode':'single','lot_id':'L01'})
        fa=self.client.post(f'/api/cases/{self.cid}/files',files={'files':('a.txt','投标人名称：甲公司\n分项费用：120 + 230 + 150 = 520 元。\n'.encode(),'text/plain')}).json()[0]['file_id']
        set_metadata(self.cid,fa,'bid','甲公司')
        rev,docs=load_case(self.cid)
        valid_eid=docs[0]['blocks'][0]['source']
        run_id='run-tool-pollute'
        with db() as c:
            c.execute("INSERT INTO agent_runs(id,case_id,material_revision,thread_id,status,screen_json) VALUES(?,?,?,?,?,?)",
                      (run_id,self.cid,rev,run_id,'running','{}'))
        task_id='material-task:deadbeef12345678'
        base_state={'run_id':run_id,'hypotheses':[{'id':task_id,'statement':'核查共同计算错误','status':'pending','evidence_ids':[valid_eid],'task_kind':'material_analysis','actions':[]}],'active_ids':[task_id],'evidence_ids':[valid_eid],'support_ids':[valid_eid],'documents':[{'id':fa,'name':'a.txt','role':'bid','bidder_id':'甲公司'}],'summary':[],'case_summary':[],'tool_history':[],'tool_summary':{},'read_ranges':{},'steps':0,'action':{'tool':'inspect_material_relations','evidence_id':task_id,'hypothesis_id':task_id,'query':'计算错误','reason':'查询关联'}}
        with patch('backend.agent.graph.execute',return_value={'status':'ok','items':[],'total':0,'next_offset':None,'evidence_ids':[]}):
            updated=tool_node(base_state)
        self.assertEqual(updated['tool_history'][-1]['evidence_ids'],[])
        ctx_clean=request_context({**base_state,**updated},phase='planning')
        self.assertIn(valid_eid,ctx_clean['source_excerpts'])
        self.assertNotIn(task_id,ctx_clean['source_excerpts'])
        # Simulate resuming a previously failed checkpoint whose tool_history ALREADY contains 'material-task:...'
        polluted_state={**base_state,'tool_history':[{'tool':'inspect_material_relations','status':'ok','evidence_ids':[task_id],'inputs':{'evidence_id':task_id}}]}
        ctx_recovered=request_context(polluted_state,phase='planning')
        self.assertIn(valid_eid,ctx_recovered['source_excerpts'])
        self.assertNotIn(task_id,ctx_recovered['source_excerpts'])
