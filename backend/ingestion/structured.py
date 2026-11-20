"""Structured PDF/CSV/XLSX extraction with page and cell provenance."""
import csv, io, threading, zipfile, os
from decimal import Decimal
from pathlib import Path
from typing import Any
import pypdfium2 as pdfium
from .pdf_gate import PDFIUM_LOCK
from openpyxl import load_workbook
from PIL import Image, ImageOps, UnidentifiedImageError
import warnings

_ocr_lock = threading.Lock()
_ocr = None

def _recognize(image):
    global _ocr
    with _ocr_lock:
        if _ocr is None:
            from rapidocr import RapidOCR
            model_dir=os.getenv('BIAOZHENG_OCR_MODEL_DIR')
            if model_dir:Path(model_dir).mkdir(parents=True,exist_ok=True)
            _ocr=RapidOCR(params={'Global.model_root_dir':model_dir}) if model_dir else RapidOCR()
        return _ocr(image)

def _bbox(rect, width, height):
    left,bottom,right,top=rect
    return [max(0,min(1,left/width)),max(0,min(1,1-top/height)),max(0,min(1,right/width)),max(0,min(1,1-bottom/height))]

def _merge_adjacent_pdf_fragments(blocks):
    """Join only adjacent text-layer rectangles on the same baseline.

    Existing stored parses are never rewritten; provenance for new blocks uses
    their combined page bounding box and exact concatenated text.
    """
    merged=[]
    for block in blocks:
        if merged and block.get('bbox') and merged[-1].get('bbox'):
            previous=merged[-1];a=previous['bbox'];b=block['bbox']
            h1=a[3]-a[1];h2=b[3]-b[1];overlap=max(0,min(a[3],b[3])-max(a[1],b[1]))
            gap=b[0]-a[2]
            if h1>0 and h2>0 and overlap>=.7*min(h1,h2) and -.002<=gap<=.005 and len(previous['text'])+len(block['text'])<=2000:
                previous['text']+=block['text'];previous['bbox']=[min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])]
                continue
        merged.append(dict(block))
    return merged

def parse_pdf(raw:bytes|Path, progress=None, *, committed=(), checkpoint=None) -> dict[str,Any]:
    with PDFIUM_LOCK:
        doc=pdfium.PdfDocument(raw)
        total=len(doc)
    from .limits import PDF_PAGES
    pages=[item['page'] for item in committed];blocks=[block for item in committed for block in item['blocks']]
    try:
        if total>PDF_PAGES: raise ValueError('PDF 超过 300 页')
        if len(pages)>total:raise ValueError('解析检查点无效')
        for i in range(len(pages),total):
            with PDFIUM_LOCK:
                page=doc[i]; textpage=None
                try:
                    w,h=page.get_size(); textpage=page.get_textpage(); text=textpage.get_text_bounded()
                    page_blocks=[]
                    if text.strip():
                        # Text-layer pages may also contain raster images (e.g. a header plus a scan).
                        # We do not assume the embedded image was covered by text extraction.
                        has_images=any(getattr(obj,"type",None)==pdfium.raw.FPDF_PAGEOBJ_IMAGE for obj in page.get_objects())
                        for k in range(textpage.count_rects()):
                            rect=textpage.get_rect(k); value=textpage.get_text_bounded(*rect).strip()
                            if value: page_blocks.append({'page':i+1,'bbox':_bbox(rect,w,h),'text':value,'method':'pdf_text','quality_flags':[]})
                        page_blocks=_merge_adjacent_pdf_fragments(page_blocks)
                        if not page_blocks:page_blocks.append({'page':i+1,'bbox':None,'text':text,'method':'pdf_text','quality_flags':['no_coordinates']})
                    else:
                        if w<=0 or h<=0 or w*h*4>25000000: raise ValueError('扫描页面尺寸过大，无法安全识别')
                        bitmap=page.render(scale=2,limit_image_cache=True)
                        try:
                            result=_recognize(bitmap.to_pil()); texts=result.txts or ();boxes=result.boxes
                            for j,value in enumerate(texts):
                                box=boxes[j]; xs=[float(pt[0])/(w*2) for pt in box];ys=[float(pt[1])/(h*2) for pt in box]
                                box_norm=[max(0,min(1,min(xs))),max(0,min(1,min(ys))),max(0,min(1,max(xs))),max(0,min(1,max(ys)))]
                                page_blocks.append({'page':i+1,'bbox':box_norm,'text':value,'method':'ocr','quality_flags':['verify_ocr']})
                        finally: bitmap.close()
                        text='\n'.join(x['text'] for x in page_blocks)
                    rotation=page.get_rotation()
                    if rotation:
                        for block in page_blocks:
                            block['bbox']=None
                            block['quality_flags'].append('rotated_page_coordinates_unverified')
                    mixed=bool(text.strip() and any(b['method']=='pdf_text' for b in page_blocks) and has_images)
                    if mixed:
                        for block in page_blocks:block['quality_flags'].append('mixed_pdf_image_unchecked')
                    pages.append({'location':f'第 {i+1} 页','text':text,'width':w,'height':h,'rotation':rotation,'status':'partial' if mixed else ('ok' if text.strip() else 'no_text')})
                    blocks.extend(page_blocks)
                    if checkpoint: checkpoint(i+1,total,pages[-1],page_blocks)
                    if progress: progress(i+1,total)
                finally:
                    if textpage is not None: textpage.close()
                    page.close()
    finally:
        with PDFIUM_LOCK:doc.close()
    return {'pages':pages,'blocks':blocks,'cells':[],'quality_flags':(['ocr_requires_review'] if any(b['method']=='ocr' for b in blocks) else [])+(['mixed_pdf_image_unchecked'] if any(p['status']=='partial' for p in pages) else [])}


MAX_IMAGE_PIXELS=25_000_000

def normalized_image(raw:bytes, ext:str):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            img=Image.open(io.BytesIO(raw))
            if img.format not in ('JPEG','PNG') or (ext=='.png') != (img.format=='PNG'):
                img.close(); raise ValueError('图片格式与扩展名不一致，仅支持 JPEG 和 PNG')
            if img.width<=0 or img.height<=0 or img.width*img.height>MAX_IMAGE_PIXELS:
                img.close(); raise ValueError('图片像素超过安全上限')
            orientation=img.getexif().get(274,1)
            oriented=ImageOps.exif_transpose(img).convert('RGB')
            img.close()
            return oriented,orientation
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError('图片损坏或尺寸超过安全上限') from exc

def parse_image(raw:bytes,ext:str,progress=None):
    image,orientation=normalized_image(raw,ext)
    try:
        w,h=image.size; result=_recognize(image);blocks=[]
        for text,box in zip(result.txts or (),result.boxes if result.boxes is not None else ()):
            xs=[float(p[0])/w for p in box];ys=[float(p[1])/h for p in box]
            bbox=[max(0,min(1,min(xs))),max(0,min(1,min(ys))),max(0,min(1,max(xs))),max(0,min(1,max(ys)))]
            blocks.append({'page':1,'bbox':bbox,'text':text,'method':'ocr','quality_flags':['verify_ocr','image_quality_unverified']})
        text='\n'.join(b['text'] for b in blocks)
        if progress:progress(1,1)
        return {'pages':[{'location':'图片','text':text,'width':w,'height':h,'exif_orientation':orientation,'status':'review' if text else 'no_text'}],'blocks':blocks,'cells':[],'quality_flags':['ocr_requires_review','image_quality_unverified']+(['no_text'] if not text else [])}
    finally:image.close()

def parse_table(raw:bytes,ext:str) -> dict[str,Any]:
    cells=[];pages=[]
    if ext=='.csv':
        reader=csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline=''))
        sheets=[('CSV',reader)]
        for sheet,rows in sheets:
            text=[]
            for i,row in enumerate(rows,1):
                if i>5000 or len(row)>100:raise ValueError('表格超过 5000 行或 100 列')
                text.append(' | '.join(row))
                for j,value in enumerate(row,1):
                    if value!='':cells.append({'sheet':sheet,'row':i,'column':j,'address':f'{i}:{j}','raw':value,'value':value,'quality_flags':[]})
            pages.append({'location':sheet,'text':'\n'.join(text)})
    else:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(x.file_size for x in archive.infolist())>100*1024*1024:raise ValueError('表格解压后超过 100 MB')
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
        try:
            for ws in wb:
                text=[]
                for i,row in enumerate(ws.iter_rows(),1):
                    if i>5000 or len(row)>100:raise ValueError('表格超过 5000 行或 100 列')
                    values=[]
                    for cell in row:
                        value=cell.value;values.append(str(value) if value is not None else '')
                        if value is not None:
                            formula=cell.data_type=='f';cells.append({'sheet':ws.title,'row':cell.row,'column':cell.column,'address':cell.coordinate,'raw':str(value),'value':None if formula else str(value),'quality_flags':['formula_requires_verification'] if formula else []})
                    text.append(' | '.join(values))
                pages.append({'location':ws.title,'text':'\n'.join(text)})
        finally:wb.close()
    return {'pages':pages,'blocks':[],'cells':cells,'quality_flags':[]}

def parse_structured(raw:bytes,ext:str,progress=None)->dict[str,Any]:
    if ext=='.pdf':return parse_pdf(raw,progress)
    if ext=='.docx':
        from .docx_parser import parse_docx
        return parse_docx(raw,progress)
    if ext=='.doc':
        from .legacy_doc import convert_legacy_doc
        from .docx_parser import parse_docx
        result=parse_docx(convert_legacy_doc(raw),progress);result['quality_flags'].append('legacy_doc_converted');return result
    if ext in ('.jpg','.jpeg','.png'):return parse_image(raw,ext,progress)
    if ext in ('.xlsx','.csv'):return parse_table(raw,ext)
    if ext=='.txt':
        text=raw.decode('utf-8-sig');lines=text.splitlines()
        return {'pages':[{'location':'全文','text':text}],'blocks':[{'line':i,'text':line,'method':'text','quality_flags':[]} for i,line in enumerate(lines,1)],'cells':[],'quality_flags':[]}
    raise ValueError('仅支持 DOCX、PDF、XLSX、CSV、TXT、JPG、JPEG、PNG')
