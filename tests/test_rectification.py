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
