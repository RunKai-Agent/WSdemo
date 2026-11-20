"""Local synthetic 300-page / near-100-MiB text PDF import benchmark."""
import json,os,sys,time,threading
from pathlib import Path
os.environ['BIAOZHENG_TESTING']='1'
os.environ['BIAOZHENG_MATERIAL_ANALYSIS']='0'
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'tests'))
from tests.test_rectification import RectificationTests
from backend.ingestion import upload_jobs


def make_pdf(path,pages=300,megabytes=99):
    # Real PDF content streams with text and ignored PDF comments. This stresses
    # the byte/page limits and disk ingest, not the scan/OCR workload.
    offsets=[0]
    padding=(b'%'+b'x'*78+b'\n')*(megabytes*1024*1024//pages//80)
    with path.open('wb') as stream:
        stream.write(b'%PDF-1.4\n')
        def obj(number,text):
            assert number==len(offsets)
            offsets.append(stream.tell());stream.write(f'{number} 0 obj\n'.encode()+text+b'\nendobj\n')
        obj(1,b'<< /Type /Catalog /Pages 2 0 R >>')
        children=' '.join(f'{4+i*2} 0 R' for i in range(pages))
        obj(2,f'<< /Type /Pages /Count {pages} /Kids [{children}] >>'.encode())
        obj(3,b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
        for i in range(pages):
            number=4+i*2
            obj(number,f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 3 0 R >> >> /Contents {number+1} 0 R >>'.encode())
            body=f'BT /F1 12 Tf 72 700 Td (Synthetic page {i+1}) Tj ET\n'.encode()+padding
            obj(number+1,f'<< /Length {len(body)} >>\nstream\n'.encode()+body+b'endstream')
        xref=stream.tell()
        stream.write(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
        for offset in offsets[1:]:stream.write(f'{offset:010} 00000 n \n'.encode())
        stream.write(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())


def run():
    fixture=RectificationTests()
    fixture.setUp()
    try:
        path=fixture.root/'capacity.pdf';make_pdf(path)
        results=[];latencies=[]
        for i in range(3):
            def chunks():
                with path.open('rb') as stream:
                    for chunk in iter(lambda:stream.read(1024*1024),b''):yield chunk
            start=time.perf_counter()
            response=fixture.client.post(f'/api/cases/{fixture.cid}/files/stream?name=capacity-{i+1}.pdf',content=chunks(),headers={'Content-Type':'application/octet-stream'})
            assert response.status_code==202,response.status_code
            queued=response.json();assert 'task_id' in queued,queued
            upload_seconds=time.perf_counter()-start;job=queued['task_id']
            worker=threading.Thread(target=upload_jobs.process,args=(job,));start=time.perf_counter();worker.start()
            while worker.is_alive():
                t=time.perf_counter();status=fixture.client.get(f'/api/cases/{fixture.cid}/parse-jobs/{job}')
                assert status.status_code==200
                latencies.append((time.perf_counter()-t)*1000);time.sleep(.1)
            worker.join();state=upload_jobs.status(fixture.cid,job)
            assert state['status']=='completed',state
            assert state['result']['pages']==300
            assert not upload_jobs._path(job).exists()
            results.append({'file':i+1,'bytes':path.stat().st_size,'pages':300,'upload_seconds':round(upload_seconds,3),'parse_seconds':round(time.perf_counter()-start,3)})
            print(json.dumps(results[-1]),flush=True)
        detail=fixture.client.get(f'/api/cases/{fixture.cid}').json()
        assert sum(f['page_count'] for f in detail['files'])==900
        assert len(detail['files'])==3
        sorted_times=sorted(latencies)
        return {'status':'pass','scope':'synthetic text PDF, local TestClient, no OCR/index/deployment verification','files':results,'progress_samples':len(latencies),'progress_p95_ms':round(sorted_times[max(0,int(.95*len(sorted_times))-1)],2)}
    finally:
        fixture.tearDown()

if __name__=='__main__':
    result=run()
    output=Path('artifacts/rectification');output.mkdir(parents=True,exist_ok=True)
    (output/'capacity.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
