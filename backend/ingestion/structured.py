"""Structured PDF/CSV/XLSX extraction with page and cell provenance."""
import csv, io, threading, zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any
import pypdfium2 as pdfium
from openpyxl import load_workbook

_ocr_lock = threading.Lock()
_ocr = None

def _recognize(image):
    global _ocr
    with _ocr_lock:
        if _ocr is None:
            from rapidocr import RapidOCR
            _ocr=RapidOCR()
        return _ocr(image)

def _bbox(rect, width, height):
    left,bottom,right,top=rect
    return [max(0,min(1,left/width)),max(0,min(1,1-top/height)),max(0,min(1,right/width)),max(0,min(1,1-bottom/height))]

def parse_pdf(raw:bytes, progress=None) -> dict[str,Any]:
    doc=pdfium.PdfDocument(raw)
    if len(doc)>150: raise ValueError('PDF 超过 150 页')
    pages=[];blocks=[]
    try:
        for i in range(len(doc)):
            page=doc[i]; textpage=None
            try:
                w,h=page.get_size(); textpage=page.get_textpage(); text=textpage.get_text_bounded()
                page_blocks=[]
                if text.strip():
                    for k in range(textpage.count_rects()):
                        rect=textpage.get_rect(k); value=textpage.get_text_bounded(*rect).strip()
                        if value: page_blocks.append({'page':i+1,'bbox':_bbox(rect,w,h),'text':value,'method':'pdf_text','quality_flags':[]})
                    if not page_blocks:page_blocks.append({'page':i+1,'bbox':None,'text':text,'method':'pdf_text','quality_flags':['no_coordinates']})
                else:
                    if w<=0 or h<=0 or w*h*4>25000000: raise ValueError('扫描页面尺寸过大，无法安全识别')
                    bitmap=page.render(scale=2)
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
                pages.append({'location':f'第 {i+1} 页','text':text,'width':w,'height':h,'rotation':rotation,'status':'ok' if text.strip() else 'no_text'})
                blocks.extend(page_blocks)
                if progress: progress(i+1,len(doc))
            finally:
                if textpage is not None: textpage.close()
                page.close()
    finally:doc.close()
    return {'pages':pages,'blocks':blocks,'cells':[],'quality_flags':['ocr_requires_review'] if any(b['method']=='ocr' for b in blocks) else []}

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
    if ext in ('.xlsx','.csv'):return parse_table(raw,ext)
    if ext=='.txt':
        text=raw.decode('utf-8-sig');lines=text.splitlines()
        return {'pages':[{'location':'全文','text':text}],'blocks':[{'line':i,'text':line,'method':'text','quality_flags':[]} for i,line in enumerate(lines,1)],'cells':[],'quality_flags':[]}
    raise ValueError('仅支持 PDF、XLSX、CSV、TXT')
