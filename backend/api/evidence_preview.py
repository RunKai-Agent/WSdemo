"""On-demand, bounded previews for individual case-scoped evidence anchors."""
import io
import json
import math
from pathlib import Path
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from PIL import Image
from backend.db import db, database

router = APIRouter()
_preview_slot = BoundedSemaphore(1)
MAX_PREVIEW_SIDE = 1600


class SourceIndex(BaseModel):
    ids: list[str] = Field(max_length=100)


def descriptors(case_id, ids, include_excerpt=False):
    """Read lightweight labels only; do not resolve or render parents."""
    from backend.tools.redaction import redact_identifiers
    result = []
    with db() as connection:
        for ident in dict.fromkeys(ids):
            record = None
            location = {}
            excerpt = ''
            kind = 'original'
            revision=None
            if ident.startswith('material:'):
                record = connection.execute(
                    'SELECT file_id,revision,kind,payload_json FROM material_sources WHERE case_id=? AND id=?',
                    (case_id, ident)).fetchone()
                if record:
                    kind=record['kind'];revision=record['revision']
                    payload = json.loads(record['payload_json'])
                    location = {**(payload.get('location') or {'page': payload.get('page')}), **payload.get('layout', {})}
                    excerpt = payload.get('text', payload.get('record',''))
            else:
                record = connection.execute(
                    'SELECT file_id,source_location,excerpt FROM evidence_records WHERE case_id=? AND id=?',
                    (case_id, ident)).fetchone()
                if record:
                    location = json.loads(record['source_location'])
                    excerpt = record['excerpt']
            file_id = record['file_id'] if record else (
                ident.split(':')[1] if ident.startswith('metadata:') and len(ident.split(':')) == 4 else '')
            file = connection.execute(
                'SELECT f.id,f.name,f.kind,f.sha,m.bidder_id,m.role,v.revision FROM files f '
                'LEFT JOIN document_metadata m ON m.file_id=f.id LEFT JOIN document_versions v ON v.file_id=f.id WHERE f.case_id=? AND f.id=?',
                (case_id, file_id)).fetchone() if file_id else None
            result.append({'id': ident, 'kind':kind, 'file_id': file_id if file else None,
                           'name': file['name'] if file else '业务或计算记录',
                           'material_revision': revision if revision is not None else file['revision'] if file else None,
                           'sha256':file['sha'] if file else None,
                           'bidder_id': file['bidder_id'] if file else None,
                           'role': file['role'] if file else None,
                           'location': {k: location.get(k) for k in ('page','line','sheet','address','table_id','table_row','table_column','flow_section') if location.get(k) is not None},
                           **({'excerpt': redact_identifiers(excerpt[:320])} if include_excerpt else {})})
    return result


@router.post('/api/cases/{case_id}/evidence-index')
def evidence_index(case_id: str, body: SourceIndex):
    with db() as c:
        if not c.execute('SELECT 1 FROM cases WHERE id=?',(case_id,)).fetchone():
            raise HTTPException(404,'项目不存在')
    if any(len(ident)>256 for ident in body.ids):
        raise HTTPException(422,'来源编号无效')
    return {'sources': descriptors(case_id, body.ids)}


def _valid_box(box):
    return (isinstance(box, (list, tuple)) and len(box) == 4 and
            all(isinstance(v, (float, int)) and math.isfinite(v) and 0 <= v <= 1 for v in box)
            and box[0] < box[2] and box[1] < box[3])


def _anchor(case_id, ident, start, end):
    from backend.api.p3 import get_evidence
    source = get_evidence(case_id, ident)
    location = source.get('source_location') or {}
    text = source.get('excerpt', '')
    full_text = text
    if ident.startswith('material:'):
        from backend.material_analysis.store import read_source
        item = read_source(case_id, ident)
        payload = item['payload']
        if item['kind'] != 'text':
            raise HTTPException(422, '该来源没有可核验的文字区域')
        text = payload['text']
        parent = payload.get('parent')
        if parent:
            with db() as c:
                row = c.execute('SELECT excerpt FROM evidence_records WHERE case_id=? AND id=?',
                                (case_id, parent)).fetchone()
            if row:
                full_text = row['excerpt']
    if start is not None or end is not None:
        if start is None or end is None or not 0 <= start < end <= len(text):
            raise HTTPException(422, '命中区间无效')
        text = text[start:end]
    if not text.strip() or len(text) > 2000:
        raise HTTPException(422, '该来源无法可靠限定命中区域，请打开原件核对')
    return source, location, text, text == full_text


def _pdf_boxes(page, location, text, whole):
    """Only use an exact, unique text match inside the original anchor.

    OCR supplies line-level rectangles. A substring of an OCR line is not a
    reliable word-level rectangle and is intentionally left unpictured.
    """
    width, height = page.get_size()
    box = location.get('bbox')
    if page.get_rotation() or not _valid_box(box) or (box[2]-box[0])*(box[3]-box[1])>.65:
        return []
    if any('rotation' in str(f) or 'unlocated' in str(f) for f in location.get('quality_flags', [])):
        return []
    if location.get('method') == 'ocr':
        return [(box[0]*width, (1-box[3])*height, box[2]*width, (1-box[1])*height)] if whole else []
    anchor = (box[0]*width, (1-box[3])*height, box[2]*width, (1-box[1])*height)
    textpage = page.get_textpage()
    try:
        hits = []
        search = textpage.search(text, match_case=True)
        try:
            while (hit := search.get_next()) is not None:
                index, count = hit
                if count > 2000:
                    return []
                chars = [textpage.get_charbox(i) for i in range(index, index+count)]
                chars = [r for r in chars if r[0] < r[2] and r[1] < r[3]]
                if chars and all(anchor[0]-1 <= r[0] and anchor[1]-1 <= r[1]
                                 and r[2] <= anchor[2]+1 and r[3] <= anchor[3]+1 for r in chars):
                    hits.append(chars)
                    if len(hits) > 1:
                        return []
        finally:
            search.close()
        if len(hits) != 1:
            return []
        lines = []
        for rect in hits[0]:
            if lines and min(lines[-1][3], rect[3])-max(lines[-1][1],rect[1]) > .4*min(lines[-1][3]-lines[-1][1],rect[3]-rect[1]):
                old = lines[-1]
                lines[-1] = (min(old[0],rect[0]),min(old[1],rect[1]),max(old[2],rect[2]),max(old[3],rect[3]))
            else:
                lines.append(tuple(rect))
        return lines if len(lines) <= 24 else []
    finally:
        textpage.close()


def _render_pdf(path, page_number, location, text, whole):
    import pypdfium2 as pdfium
    document = pdfium.PdfDocument(path)
    try:
        if not 1 <= page_number <= len(document):
            return None
        page = document[page_number-1]
        try:
            width, height = page.get_size()
            boxes = _pdf_boxes(page, location, text, whole)
            if not boxes:
                return None
            pictures = []
            total = 0
            for left,bottom,right,top in boxes:
                if right-left <= 0 or top-bottom <= 0:
                    continue
                scale = min(2.0, MAX_PREVIEW_SIDE/(right-left), 600/(top-bottom))
                bitmap = page.render(scale=scale, crop=(left,bottom,width-right,height-top), limit_image_cache=True)
                try:
                    picture = bitmap.to_pil().convert('RGB').copy()
                    total += picture.height+4
                    if total > MAX_PREVIEW_SIDE:
                        picture.close()
                        for previous in pictures: previous.close()
                        return None
                    pictures.append(picture)
                finally:
                    bitmap.close()
            if not pictures:
                return None
            total = sum(p.height for p in pictures)+4*(len(pictures)-1)
            if total > MAX_PREVIEW_SIDE:
                return None
            image = Image.new('RGB',(max(p.width for p in pictures),total),'white')
            y = 0
            for picture in pictures:
                image.paste(picture,(0,y))
                y += picture.height+4
                picture.close()
            return image
        finally:
            page.close()
    finally:
        document.close()


@router.get('/api/cases/{case_id}/evidence/{evidence_id}/preview')
def preview(case_id: str, evidence_id: str, start: int | None = Query(None, ge=0), end: int | None = Query(None, ge=1)):
    if not _preview_slot.acquire(blocking=False):
        raise HTTPException(429, '正在生成另一处预览，请重试')
    try:
        source, location, text, whole = _anchor(case_id,evidence_id,start,end)
        file_id = source.get('file_id')
        with db() as c:
            file = c.execute('SELECT kind FROM files WHERE case_id=? AND id=?',(case_id,file_id)).fetchone()
        path = Path(database.DATA_DIR)/str(file_id)
        if not file or not path.is_file() or path.is_symlink():
            raise HTTPException(404,'原件不存在')
        image = None
        if file['kind'] == '.pdf' and location.get('page'):
            from backend.ingestion.pdf_gate import PDFIUM_LOCK
            if not PDFIUM_LOCK.acquire(blocking=False):
                raise HTTPException(429,'正在解析材料，请稍后重试预览')
            try:image = _render_pdf(path,int(location['page']),location,text,whole)
            finally:PDFIUM_LOCK.release()
        elif file['kind'] in ('.png','.jpg','.jpeg') and whole and _valid_box(location.get('bbox')):
            from backend.ingestion.structured import normalized_image
            original,_ = normalized_image(path.read_bytes(),file['kind'])
            try:
                x0,y0,x1,y1=location['bbox']
                image=original.crop((int(x0*original.width),int(y0*original.height),math.ceil(x1*original.width),math.ceil(y1*original.height)))
                image.thumbnail((MAX_PREVIEW_SIDE,MAX_PREVIEW_SIDE))
            finally:
                original.close()
        if image is None:
            raise HTTPException(422,'当前来源无可靠的精确框选坐标，请核对摘录及原件位置')
        try:
            output=io.BytesIO()
            image.save(output,format='PNG')
            return Response(content=output.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})
        finally:
            image.close()
    except HTTPException:
        raise
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(422,'来源区域无法可靠渲染，请核对原件')
    finally:
        _preview_slot.release()
