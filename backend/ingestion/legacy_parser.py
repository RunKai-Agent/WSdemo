"""Bounded prototype parser; structural OCR is part of P2."""
import io
from pypdf import PdfReader
from openpyxl import load_workbook

def parse(raw: bytes, ext: str):
    if ext == '.pdf':
        pdf = PdfReader(io.BytesIO(raw))
        if len(pdf.pages) > 300: raise ValueError('PDF 超过 300 页')
        return [{'location':f'第 {i+1} 页','text':p.extract_text() or ''} for i,p in enumerate(pdf.pages)]
    if ext in ('.txt','.csv'):
        return [{'location':'全文','text':raw.decode('utf-8-sig')}]
    if ext == '.xlsx':
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        pages=[]
        try:
            for sheet in wb:
                rows=[]
                for i,row in enumerate(sheet.iter_rows(values_only=True),1):
                    if i>5000 or len(row)>100:raise ValueError('表格超过 5000 行或 100 列')
                    rows.append(' | '.join(str(x) if x is not None else '' for x in row))
                pages.append({'location':sheet.title,'text':'\n'.join(rows)})
            return pages
        finally: wb.close()
    raise ValueError('仅支持 PDF、XLSX、CSV、TXT')
