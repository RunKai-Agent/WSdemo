"""Structured PDF/CSV/XLSX extraction with page and cell provenance."""
import csv, hashlib, io, re, threading, zipfile, os
from decimal import Decimal
from pathlib import Path
from typing import Any
import pypdfium2 as pdfium
from .pdf_gate import PDFIUM_LOCK
from openpyxl import load_workbook
from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError
import warnings

_EFFECTIVE_IMAGE_TEXT = re.compile(
    r'有限公司|集团|研究院|事务所|工程局|建设|投标人|招标人|委托人|受托人|授权代表|法定代表人|'
    r'项目经理|技术负责人|办理人|编制人|联系人|项目名称|项目编号|标段|保证金|开户行|付款账户|账号|'
    r'身份证|证件号|统一社会信用代码|单价|合价|总价|报价|金额|万元|元|[×*＋+].*[=＝]|'
    r'[0-9A-HJ-NPQRTUWXY]{18}|\b1[3-9]\d{9}\b|\b\d{17}[0-9Xx]\b|\b\d{10,32}\b|'
    r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
)

def _effective_image_ocr_lines(lines):
    """Retain OCR lines from embedded PDF images that serve auto-labeling or rule screening."""
    alnum_count = lambda s: len(re.findall(r'[\u4e00-\u9fffA-Za-z0-9]', s))
    total_chars = sum(alnum_count(v) for v, _ in lines)
    kept = []
    for value, box in lines:
        cleaned = value.strip()
        if not cleaned:
            continue
        useful = alnum_count(cleaned)
        if useful == 0:
            continue
        ratio = useful / max(1, len(re.sub(r'\s+', '', cleaned)))
        if _EFFECTIVE_IMAGE_TEXT.search(cleaned) or (useful >= 8 and ratio >= 0.4) or (total_chars >= 20 and useful >= 4 and ratio >= 0.4):
            kept.append((cleaned, box))
    return kept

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
    from .limits import MAX_EMBEDDED_IMAGE_OCR
    pages=[item['page'] for item in committed];blocks=[block for item in committed for block in item['blocks']]
    seen_image_hashes=set()
    embedded_ocr_count=0
    embedded_limit_hit=False
    try:
        if len(pages)>total:raise ValueError('解析检查点无效')
        for i in range(len(pages),total):
            ocr_image=None;embedded_candidates=[];page_blocks=[];has_images=False;unchecked_images=False
            with PDFIUM_LOCK:
                page=doc[i]; textpage=None
                try:
                    w,h=page.get_size(); rotation=page.get_rotation()
                    textpage=page.get_textpage(); text=textpage.get_text_bounded()
                    if text.strip():
                        for k in range(textpage.count_rects()):
                            rect=textpage.get_rect(k); value=textpage.get_text_bounded(*rect).strip()
                            if value: page_blocks.append({'page':i+1,'bbox':_bbox(rect,w,h),'text':value,'method':'pdf_text','quality_flags':[]})
                        page_blocks=_merge_adjacent_pdf_fragments(page_blocks)
                        if not page_blocks:page_blocks.append({'page':i+1,'bbox':None,'text':text,'method':'pdf_text','quality_flags':['no_coordinates']})
                        # Extract candidate embedded images on text-layer pages for bounded OCR.
                        for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
                            has_images=True
                            bitmap=None;img=None
                            try:
                                iw,ih=obj.get_size()
                                if iw<80 or ih<40 or min(iw,ih)<32:
                                    continue
                                if iw*ih>MAX_IMAGE_PIXELS:
                                    unchecked_images=True;continue
                                bounds=obj.get_pos() if hasattr(obj,'get_pos') else obj.get_bounds()
                                img_bbox=_bbox(bounds,w,h)
                                if (img_bbox[2]-img_bbox[0])*(img_bbox[3]-img_bbox[1])<0.015:
                                    continue
                                if MAX_EMBEDDED_IMAGE_OCR is not None and embedded_ocr_count>=MAX_EMBEDDED_IMAGE_OCR:
                                    embedded_limit_hit=True;unchecked_images=True;break
                                bitmap=obj.get_bitmap()
                                img=bitmap.to_pil().convert('RGB').copy()
                                if max(img.width,img.height)>2000:
                                    img.thumbnail((2000,2000))
                                sig=(img.size,hashlib.md5(img.resize((64,64)).tobytes()).hexdigest())
                                if sig in seen_image_hashes:
                                    img.close();img=None;continue
                                seen_image_hashes.add(sig)
                                if ImageStat.Stat(img.convert('L')).stddev[0]<8.0:
                                    img.close();img=None;continue
                                embedded_candidates.append((img,img_bbox))
                                embedded_ocr_count+=1
                                img=None
                            except (ValueError,RuntimeError,OSError):
                                unchecked_images=True
                            finally:
                                if img is not None:img.close()
                                if bitmap is not None:bitmap.close()
                    else:
                        if w<=0 or h<=0 or w*h*4>25000000: raise ValueError('扫描页面尺寸过大，无法安全识别')
                        bitmap=page.render(scale=2,limit_image_cache=True)
                        try:
                            ocr_image=bitmap.to_pil().copy()
                        finally: bitmap.close()
                finally:
                    if textpage is not None: textpage.close()
                    page.close()
            if ocr_image is not None:
                try:
                    result=_recognize(ocr_image); texts=result.txts or ();boxes=result.boxes
                    for j,value in enumerate(texts):
                        box=boxes[j]; xs=[float(pt[0])/(w*2) for pt in box];ys=[float(pt[1])/(h*2) for pt in box]
                        box_norm=[max(0,min(1,min(xs))),max(0,min(1,min(ys))),max(0,min(1,max(xs))),max(0,min(1,max(ys)))]
                        page_blocks.append({'page':i+1,'bbox':box_norm,'text':value,'method':'ocr','quality_flags':['verify_ocr']})
                finally: ocr_image.close()
                text='\n'.join(x['text'] for x in page_blocks)
            elif embedded_candidates:
                norm_existing=re.sub(r'\s+','',text)
                added_texts=[]
                for cand_img,img_bbox in embedded_candidates:
                    try:
                        cw,ch=cand_img.size
                        result=_recognize(cand_img); texts=result.txts or ();boxes=result.boxes
                        raw_lines=[]
                        ix0,iy0,ix1,iy1=img_bbox
                        for j,value in enumerate(texts):
                            box=boxes[j]
                            xs=[float(pt[0])/cw for pt in box];ys=[float(pt[1])/ch for pt in box]
                            mapped=[max(0,min(1,ix0+min(xs)*(ix1-ix0))),max(0,min(1,iy0+min(ys)*(iy1-iy0))),
                                    max(0,min(1,ix0+max(xs)*(ix1-ix0))),max(0,min(1,iy0+max(ys)*(iy1-iy0)))]
                            raw_lines.append((value,mapped))
                        effective=_effective_image_ocr_lines(raw_lines)
                        for value,mapped in effective:
                            norm_val=re.sub(r'\s+','',value)
                            if norm_val and norm_val in norm_existing:
                                continue
                            norm_existing+=norm_val
                            page_blocks.append({'page':i+1,'bbox':mapped,'text':value,'method':'ocr','quality_flags':['verify_ocr','pdf_embedded_image_ocr']})
                            added_texts.append(value)
                    except (ValueError,RuntimeError,OSError):
                        unchecked_images=True
                    finally:
                        cand_img.close()
                if added_texts:
                    text=(text.rstrip()+'\n'+'\n'.join(added_texts)).strip()
            if rotation:
                for block in page_blocks:
                    block['bbox']=None
                    block['quality_flags'].append('rotated_page_coordinates_unverified')
            mixed=bool(text.strip() and any(b['method']=='pdf_text' for b in page_blocks) and has_images and unchecked_images)
            if mixed:
                for block in page_blocks:block['quality_flags'].append('mixed_pdf_image_unchecked')
            pages.append({'location':f'第 {i+1} 页','text':text,'width':w,'height':h,'rotation':rotation,'has_images':bool(has_images),'status':'partial' if (mixed or embedded_candidates) else ('ok' if text.strip() else 'no_text')})
            blocks.extend(page_blocks)
            if checkpoint: checkpoint(i+1,total,pages[-1],page_blocks)
            if progress: progress(i+1,total)
    finally:
        with PDFIUM_LOCK:doc.close()
    flags=(['ocr_requires_review'] if any(b['method']=='ocr' for b in blocks) else [])+(['mixed_pdf_image_unchecked'] if any('mixed_pdf_image_unchecked' in b.get('quality_flags',[]) for b in blocks) else [])+(['pdf_image_ocr_limit'] if embedded_limit_hit else [])
    return {'pages':pages,'blocks':blocks,'cells':[],'quality_flags':flags}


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
    ole_magic=bytes.fromhex('D0CF11E0A1B11AE1')
    if ext=='.pdf':return parse_pdf(raw,progress)
    if ext=='.docx':
        from .docx_parser import parse_docx
        if raw.startswith(ole_magic):
            if b'E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e' in raw or b'EncryptedPackage' in raw:
                raise ValueError('Word 文件已加密，请先取消密码保护再导入')
            from .legacy_doc import convert_legacy_doc
            result=parse_docx(convert_legacy_doc(raw),progress);result['quality_flags'].append('legacy_doc_converted');return result
        return parse_docx(raw,progress)
    if ext=='.doc':
        from .docx_parser import parse_docx
        if raw.startswith(b'PK'):
            return parse_docx(raw,progress)
        from .legacy_doc import convert_legacy_doc
        result=parse_docx(convert_legacy_doc(raw),progress);result['quality_flags'].append('legacy_doc_converted');return result
    if ext in ('.jpg','.jpeg','.png'):return parse_image(raw,ext,progress)
    if ext in ('.xlsx','.csv'):return parse_table(raw,ext)
    if ext=='.txt':
        text=raw.decode('utf-8-sig');lines=text.splitlines()
        return {'pages':[{'location':'全文','text':text}],'blocks':[{'line':i,'text':line,'method':'text','quality_flags':[]} for i,line in enumerate(lines,1)],'cells':[],'quality_flags':[]}
    raise ValueError('仅支持 DOCX、PDF、XLSX、CSV、TXT、JPG、JPEG、PNG')
