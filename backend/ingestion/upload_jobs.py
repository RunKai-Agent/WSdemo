"""Durable single-file import, with bounded streaming and PDF page checkpoints."""
import asyncio
import hashlib
import json
import os
import shutil
import threading
import uuid
from pathlib import Path

from backend.db import db, database
from .limits import CHUNK_BYTES, OTHER_BYTES, PDF_BYTES, PDF_PAGES, PROJECT_PDF_PAGES, file_hash, file_valid
from .structured import parse_pdf, parse_structured

_worker = None

def staging():
    root = Path(database.DATA_DIR) / 'parse-staging'
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise ValueError('暂存目录无效')
    return root

def _path(job):
    return staging() / (job + '.part')

def _count_pages(path):
    import pypdfium2 as pdfium
    from .pdf_gate import PDFIUM_LOCK
    try:
        with PDFIUM_LOCK:
            document = pdfium.PdfDocument(path)
            try:
                return len(document)
            finally:
                document.close()
    except Exception as exc:
        raise ValueError('PDF 无法读取或已加密') from exc

def _existing_pages(connection, cid):
    return sum(len(json.loads(row[0])) for row in connection.execute(
        "SELECT content FROM files WHERE case_id=? AND kind='.pdf'", (cid,)))

def _fail(cid, name, reason):
    with db() as c:
        c.execute('INSERT INTO upload_failures(id,case_id,name,reason) VALUES(?,?,?,?)',
                  (uuid.uuid4().hex[:12],cid,name[:200],reason))
    return {'name':name,'error':reason}

async def enqueue(cid,upload):
    async def chunks():
        while chunk := await upload.read(CHUNK_BYTES):
            yield chunk
    try:
        return await enqueue_stream(cid,upload.filename,chunks())
    finally:
        await upload.close()

async def enqueue_stream(cid,filename,chunks):
    name = (filename or '未命名材料')[:200]
    ext = Path(name).suffix.lower()
    limit = PDF_BYTES if ext == '.pdf' else OTHER_BYTES
    job = uuid.uuid4().hex[:12]
    digest = hashlib.sha256()
    path = _path(job)
    size = 0
    committed = False
    try:
        if shutil.disk_usage(path.parent).free < limit+128*1024*1024:
            raise ValueError('服务器暂存空间不足，请清理空间后重试')
        with path.open('xb') as stream:
            async for chunk in chunks:
                size += len(chunk)
                if size > limit:
                    raise ValueError('文件超过 '+(f'{PDF_BYTES//(1024*1024)} MiB' if ext=='.pdf' else f'{OTHER_BYTES//(1024*1024)} MB'))
                stream.write(chunk)
                digest.update(chunk)
            stream.flush()
            await asyncio.to_thread(os.fsync,stream.fileno())
        if size == 0:
            raise ValueError('文件为空')
        pages = await asyncio.to_thread(_count_pages,path) if ext=='.pdf' else 0
        sha_hex = digest.hexdigest()
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM cases WHERE id=?',(cid,)).fetchone() or c.execute('SELECT 1 FROM deleted_cases WHERE case_id=?',(cid,)).fetchone():
                raise ValueError('项目不存在')
            if c.execute('SELECT 1 FROM files WHERE case_id=? AND sha=? AND name=? LIMIT 1',(cid,sha_hex,name)).fetchone() or c.execute("""SELECT 1 FROM parse_jobs j JOIN parse_uploads u ON u.id=j.id WHERE j.case_id=? AND u.sha=? AND j.name=? AND j.status IN ('queued','running','interrupted') LIMIT 1""",(cid,sha_hex,name)).fetchone():
                raise ValueError('该文件已导入，请勿重复上传')
            c.execute('INSERT INTO parse_jobs(id,case_id,name,status,pages_total) VALUES(?,?,?,?,?)',
                (job,cid,name,'queued',pages))
            c.execute('INSERT INTO parse_uploads(id,case_id,kind,sha,bytes) VALUES(?,?,?,?,?)',
                (job,cid,ext,sha_hex,size))
        committed = True
        return {'name':name,'task_id':job,'status':'queued','pages_total':pages}
    except ValueError as exc:
        return _fail(cid,name,str(exc))
    except OSError:
        return _fail(cid,name,'上传暂存失败，请重试')
    finally:
        if not committed:
            path.unlink(missing_ok=True)

def status(cid, job):
    with db() as c:
        row=c.execute("""SELECT j.*,u.result_json,u.cancel_requested
            FROM parse_jobs j JOIN parse_uploads u ON u.id=j.id
            WHERE j.case_id=? AND j.id=?""",(cid,job)).fetchone()
    if not row:
        raise LookupError('解析任务不存在')
    value=dict(row)
    value['result']=json.loads(value.pop('result_json') or 'null')
    return value

def _finish(cid,job,state,result):
    with db() as c:
        c.execute('UPDATE parse_uploads SET result_json=? WHERE id=?',(json.dumps(result,ensure_ascii=False),job))
        c.execute('UPDATE parse_jobs SET status=? WHERE id=?',(state,job))
        c.execute('DELETE FROM parse_page_checkpoints WHERE job_id=?',(job,))
        if state=='failed':
            c.execute('INSERT INTO upload_failures(id,case_id,name,reason) VALUES(?,?,?,?)',
                      (uuid.uuid4().hex[:12],cid,result['name'],result['error']))
    _path(job).unlink(missing_ok=True)

def cancel(cid,job):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute("""SELECT status,name FROM parse_jobs j JOIN parse_uploads u ON j.id=u.id
              WHERE j.id=? AND j.case_id=?""",(job,cid)).fetchone()
        if not row:raise LookupError('解析任务不存在')
        if row['status'] in ('queued','running','interrupted') and not c.execute('SELECT 1 FROM files WHERE id=?',(job,)).fetchone():
            c.execute('UPDATE parse_uploads SET cancel_requested=1 WHERE id=?',(job,))
            queued=row['status'] in ('queued','interrupted')
            if queued:
                c.execute("UPDATE parse_jobs SET status='cancelled' WHERE id=?",(job,))
        else:queued=False
    if queued:
        _finish(cid,job,'cancelled',{'name':row['name'],'error':'已取消'})
    return status(cid,job)

def cancel_case(cid):
    with db() as c:
        jobs=[r[0] for r in c.execute("""SELECT j.id FROM parse_jobs j JOIN parse_uploads u ON u.id=j.id
            WHERE j.case_id=? AND j.status IN ('queued','running','interrupted')""",(cid,))]
    for job in jobs:cancel(cid,job)

def resume(cid,job):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT j.status,u.kind,j.pages_total FROM parse_jobs j JOIN parse_uploads u ON u.id=j.id WHERE j.case_id=? AND j.id=?',(cid,job)).fetchone()
        if not row:raise LookupError('解析任务不存在')
        if row['status']!='interrupted':raise ValueError('仅中断的任务可以继续')
        if not _path(job).is_file():raise ValueError('暂存原件不存在，请重新导入')
        if row['kind']=='.pdf':
            reserved=c.execute("SELECT COALESCE(SUM(j.pages_total),0) FROM parse_jobs j JOIN parse_uploads u ON j.id=u.id WHERE j.case_id=? AND u.kind='.pdf' AND j.status IN ('queued','running') AND NOT EXISTS (SELECT 1 FROM files f WHERE f.id=j.id)",(cid,)).fetchone()[0]
            if PROJECT_PDF_PAGES is not None and _existing_pages(c,cid)+reserved+row['pages_total']>PROJECT_PDF_PAGES:raise ValueError('项目 PDF 总页数超过 900 页')
        c.execute("UPDATE parse_jobs SET status='queued' WHERE id=?",(job,))
        c.execute('UPDATE parse_uploads SET cancel_requested=0,result_json=NULL WHERE id=?',(job,))
    return status(cid,job)

def process(job,stop=None):
    from backend.s9.jobs import _compute_lock
    from backend.api.routes import parse_semaphore
    with _compute_lock,parse_semaphore.lock:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("""SELECT j.*,u.kind,u.sha,u.cancel_requested FROM parse_jobs j
                JOIN parse_uploads u ON j.id=u.id WHERE j.id=? AND j.status='queued'""",(job,)).fetchone()
            if not row:return
            cid,name,kind,sha=row['case_id'],row['name'],row['kind'],row['sha']
            c.execute("UPDATE parse_jobs SET status='running' WHERE id=?",(job,))
        path=_path(job)
        destination=Path(database.DATA_DIR)/job
        published=False
        # Reuse one SQLite connection for per-page checkpoints to avoid hundreds
        # of connection opens and PRAGMA/rule-state checks on large PDFs.
        cp_conn=db()
        last_commit=[0.0]
        def _check_on(c):
            if stop and stop.is_set():raise InterruptedError('service_stopped')
            cancelled=c.execute('SELECT cancel_requested FROM parse_uploads WHERE id=?',(job,)).fetchone()
            if not cancelled or cancelled[0] or c.execute('SELECT 1 FROM deleted_cases WHERE case_id=?',(cid,)).fetchone():
                raise InterruptedError('cancelled')
        def check():
            _check_on(cp_conn)
        def checkpoint(number,total,page,blocks):
            _check_on(cp_conn)
            cp_conn.execute('INSERT OR REPLACE INTO parse_page_checkpoints VALUES(?,?,?,?)',
                 (cid,job,number,json.dumps({'page':page,'blocks':blocks},ensure_ascii=False)))
            cp_conn.execute('UPDATE parse_jobs SET pages_done=?,pages_total=? WHERE id=?',(number,total,job))
            import time as _time
            now=_time.monotonic()
            if total<=50 or number==total or number%5==0 or now-last_commit[0]>=0.5:
                cp_conn.commit();last_commit[0]=now
        def progress(number,total):
            _check_on(cp_conn)
            cp_conn.execute('UPDATE parse_jobs SET pages_done=?,pages_total=? WHERE id=?',(number,total,job))
            cp_conn.commit()
        try:
            with db() as c:
                existing=c.execute('SELECT f.content,p.blocks_json,p.cells_json,p.quality_json,u.result_json FROM files f JOIN document_parses p ON p.file_id=f.id JOIN parse_uploads u ON u.id=f.id WHERE f.id=? AND f.case_id=? AND f.sha=?',(job,cid,sha)).fetchone()
            if existing:
                published=True
                if not file_valid(destination,sha):raise ValueError('已发布原件校验失败')
                parsed={'pages':json.loads(existing['content']),'blocks':json.loads(existing['blocks_json']),'cells':json.loads(existing['cells_json']),'quality_flags':json.loads(existing['quality_json'])}
                result=json.loads(existing['result_json'])
                from backend.ingestion.auto_label import apply_labels,record_failure
                try:annotation=apply_labels(cid,job,name,parsed)
                except Exception:annotation=record_failure(cid,job)
                result['auto_annotation']=annotation
                _finish(cid,job,'completed',result)
                return
            check()
            if not file_valid(path,sha):
                raise ValueError('暂存文件完整性校验失败')
            if kind=='.pdf':
                with db() as c:
                    records=c.execute('SELECT page,payload_json FROM parse_page_checkpoints WHERE job_id=? ORDER BY page',(job,)).fetchall()
                if [r['page'] for r in records]!=list(range(1,len(records)+1)):
                    raise ValueError('解析检查点不完整')
                parsed=parse_pdf(path,committed=[json.loads(r['payload_json']) for r in records],checkpoint=checkpoint)
            else:
                parsed=parse_structured(path.read_bytes(),kind,progress)
            check()
            pages=parsed['pages']
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                if c.execute('SELECT cancel_requested FROM parse_uploads WHERE id=?',(job,)).fetchone()[0]:
                    raise InterruptedError('cancelled')
                if not destination.exists():
                    duplicate=c.execute('SELECT id FROM files WHERE sha=? LIMIT 1',(sha,)).fetchone()
                    previous=Path(database.DATA_DIR)/duplicate['id'] if duplicate else None
                    original=previous if previous and file_valid(previous,sha) else path
                    os.link(original,destination)
                elif not file_valid(destination,sha):
                    raise ValueError('发布文件完整性校验失败')
                c.execute('INSERT INTO files VALUES(?,?,?,?,?,?)',(job,cid,name,sha,json.dumps(pages,ensure_ascii=False),kind))
                c.execute('INSERT INTO document_parses VALUES(?,?,?,?,?)',(job,'p2-structured-2-sourceboundaries',
                      json.dumps(parsed['blocks'],ensure_ascii=False),json.dumps(parsed['cells'],ensure_ascii=False),json.dumps(parsed['quality_flags'],ensure_ascii=False)))
                c.execute("UPDATE parse_jobs SET pages_done=pages_total WHERE id=?",(job,))
                result={'name':name,'pages':len(pages),'file_id':job,'warning':'未识别到文本，请检查扫描清晰度' if not any(p['text'].strip() for p in pages) else None}
                c.execute('UPDATE parse_uploads SET result_json=? WHERE id=?',(json.dumps(result,ensure_ascii=False),job))
                c.execute('DELETE FROM parse_page_checkpoints WHERE job_id=?',(job,))
            published=True
            from backend.ingestion.auto_label import apply_labels,record_failure
            try:annotation=apply_labels(cid,job,name,parsed)
            except Exception:annotation=record_failure(cid,job)
            result['auto_annotation']=annotation
            _finish(cid,job,'completed',result)
        except InterruptedError as exc:
            cp_conn.commit()
            if str(exc)=='service_stopped':
                with db() as c:c.execute("UPDATE parse_jobs SET status='queued' WHERE id=?",(job,))
            else:
                if not published:
                    with db() as c:owns_file=c.execute('SELECT 1 FROM files WHERE id=?',(job,)).fetchone()
                    if not owns_file:destination.unlink(missing_ok=True)
                _finish(cid,job,'cancelled',{'name':name,'error':'已取消'})
        except Exception as exc:
            cp_conn.commit()
            if not published:
                with db() as c:owns_file=c.execute('SELECT 1 FROM files WHERE id=?',(job,)).fetchone()
                if not owns_file:destination.unlink(missing_ok=True)
            if published:
                _finish(cid,job,'failed',{'name':name,'file_id':job,'error':'原件已保存，自动标注尚未完成，请在材料管理中重试。'})
            elif not isinstance(exc,ValueError) and path.is_file():
                with db() as c:
                    done=c.execute('SELECT pages_done FROM parse_jobs WHERE id=?',(job,)).fetchone()[0]
                    message={'name':name,'task_id':job,'error':f'解析中断，已保存前 {done} 页，可继续解析。'}
                    c.execute("UPDATE parse_jobs SET status='interrupted' WHERE id=?",(job,))
                    c.execute('UPDATE parse_uploads SET result_json=? WHERE id=?',(json.dumps(message,ensure_ascii=False),job))
            else:
                _finish(cid,job,'failed',{'name':name,'error':str(exc) if isinstance(exc,ValueError) else '文件解析失败，请检查文件格式'})
        finally:
            cp_conn.close()

def start_worker():
    global _worker
    if _worker:return
    with db() as c:
        c.execute("UPDATE parse_jobs SET status='queued' WHERE status='running' AND id IN (SELECT id FROM parse_uploads)")
        active={r[0] for r in c.execute("SELECT id FROM parse_jobs WHERE status IN ('queued','running','interrupted')")}
    for path in staging().glob('*.part'):
        if path.stem not in active:path.unlink(missing_ok=True)
    stop=threading.Event()
    def loop():
        while not stop.wait(.3):
            try:
                with db() as c:row=c.execute("SELECT j.id FROM parse_jobs j JOIN parse_uploads u ON j.id=u.id WHERE j.status='queued' ORDER BY j.created_at,j.rowid LIMIT 1").fetchone()
                if row:process(row[0],stop)
            except Exception:stop.wait(1)
    thread=threading.Thread(target=loop,daemon=True,name='parse-uploads')
    _worker=(stop,thread);thread.start()

def stop_worker():
    global _worker
    if _worker:
        stop,thread=_worker;stop.set();thread.join(30)
        if thread.is_alive():raise RuntimeError('材料解析任务尚未停止')
        _worker=None
