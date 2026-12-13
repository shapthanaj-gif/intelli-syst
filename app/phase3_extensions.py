"""Bounded local extraction helpers. Similarity is advisory, never deletion."""
import asyncio
import io
import os
import re
import shutil
import subprocess
import threading
from contextlib import asynccontextmanager

# Shared across event loops in one worker process; no blocking event loop.
_BROWSER_SLOTS = threading.BoundedSemaphore(2)
_PDF_SLOTS = threading.BoundedSemaphore(1)

@asynccontextmanager
async def browser_slot():
    while not _BROWSER_SLOTS.acquire(blocking=False):
        await asyncio.sleep(0.05)
    try:
        yield
    finally:
        _BROWSER_SLOTS.release()


def shingles(text):
    words = re.findall(r"\w+|[^\w\s]", text.casefold())
    if len(words) < 30 or len(words) > 20000:
        return set()
    return set(zip(words, words[1:], words[2:], words[3:], words[4:]))


def nearest(text, previous, threshold=0.85):
    current = shingles(text)
    best = (None, 0.0)
    if current:
        for doc_id, other in previous[-50:]:
            if not other:
                continue
            score = len(current & other) / len(current | other)
            if score >= threshold and score > best[1]:
                best = (doc_id, score)
    return best, current


def ocr_pages(body, pages):
    """Only unreadable pages; bounded to two attempts and 8 seconds per OCR process."""
    exe = os.getenv('AXIO_TESSERACT_EXE') or shutil.which('tesseract')
    if not exe or not pages or not _PDF_SLOTS.acquire(blocking=False):
        return {}
    out = {}
    try:
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(body) as doc:
            for n in pages[:2]:
                try:
                    page = doc[n-1]
                    try:
                        w,h = page.get_size()
                        scale = min(2.5, 2200/max(w,h))
                        bitmap = page.render(scale=scale)
                        try:
                            buf=io.BytesIO()
                            bitmap.to_pil().save(buf,format='PNG')
                        finally:
                            bitmap.close()
                    finally:
                        page.close()
                    result=subprocess.run([exe,'stdin','stdout','-l',os.getenv('AXIO_OCR_LANGUAGE','eng')],input=buf.getvalue(),capture_output=True,timeout=8,check=True)
                    text=result.stdout.decode('utf-8',errors='replace').strip()
                    if len(text)>=10:
                        out[n]=text
                except Exception:
                    continue
    except Exception:
        pass
    finally:
        _PDF_SLOTS.release()
    return out


def pdf_tables(body, page_count):
    """Extract complete ruled grids; keep native text and report unsupported grids."""
    if not _PDF_SLOTS.acquire(blocking=False):
        return [], ['table_worker_busy']
    sections=[]; warnings=[]
    try:
        import pypdfium2 as pdfium
        from app.pdfium_tables import extract_page
        with pdfium.PdfDocument(body) as pdf:
            for i in range(min(len(pdf),20)):
                page=pdf[i]
                try:
                    tables, incomplete=extract_page(page)
                    for j,table in enumerate(tables,1):
                        sections.append({'heading':f'Page {i+1} Table {j}', 'text':table, 'page_numbers':[i+1]})
                        # PHASE3_V10_TABLE_CONTEXT: repeat the original first row in each record.
                        # It is not asserted to be a semantic header.
                        lines=table.splitlines()
                        if len(lines)>2:
                            for k,line in enumerate(lines[1:],2):
                                sections.append({'heading':f'Page {i+1} Table {j} Row {k}', 'text':lines[0]+'\n'+line, 'page_numbers':[i+1]})
                    if not tables:
                        from app.phase3_structured import aligned_candidates
                        candidates=aligned_candidates(page)
                        if candidates:
                            warnings.append(f"unverified_borderless_candidate_page_{i+1}")
                            # Do not insert inferred table associations into verified evidence.
                    if incomplete: warnings.append(f'unsupported_table_geometry_page_{i+1}')
                except Exception:
                    warnings.append(f'table_extraction_failed_page_{i+1}')
                finally: page.close()
            if page_count>20: warnings.append('table_scan_limited_to_20_pages')
    except ImportError: warnings.append('pdfium_unavailable')
    except Exception: warnings.append('table_extraction_unavailable')
    finally: _PDF_SLOTS.release()
    return sections,warnings
