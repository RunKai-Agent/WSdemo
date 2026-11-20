"""PDFium calls share one process-wide lock across import, indexing and preview."""
from threading import RLock

PDFIUM_LOCK=RLock()
