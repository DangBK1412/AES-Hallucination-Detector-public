# -*- coding: utf-8 -*-
"""
The SINGLE lock for every PyMuPDF/MuPDF access (fitz, pymupdf4llm) from code running in the web app.

MuPDF is NOT thread-safe: when two threads use it at once (e.g. /report/scan converting PDF->Markdown while /compliance reads the
layout), results can drift between runs (seen: TABFIG-CAPTION-POS "3 captions paired" instead of "all 4"). The lock is an RLock
(reentrant): a thread already holding the lock that calls another function also needing it (e.g. review_web wraps
pdf_to_markdown, which itself locks too) does NOT deadlock. There's only ONE lock, so there's no lock order to invert.
Trade-off: a long PyMuPDF task (a 50 s layout read) blocks other PyMuPDF tasks (PDF conversion, page-image rendering) until done.
Outside the lock's scope: pdfplumber/pdfminer (pdf_highlight.extract_words_per_page) — they don't use MuPDF.
"""
import threading

PYMUPDF_LOCK = threading.RLock()


import contextlib


@contextlib.contextmanager
def pymupdf_session(unset_quad_corrections):
    """Holds PYMUPDF_LOCK AND sets the PROCESS-WIDE flag pymupdf.TOOLS.unset_quad_corrections until exit (then restores the old value).

    Reason (round 23): `import pymupdf4llm` turns this flag on (True) at MODULE level — the whole web process (app.py imports
    pdf_to_md) ran with the flag on, while the eval script ran with the default (off). The flag changes how text bboxes are computed,
    so compliance results DRIFTED between web and script (measured: baocao2 TABFIG-CAPTION-POS "32 captions paired" in the script
    vs "29" on the web; top margin 3.58cm vs 3.62cm on base.pdf). Every published figure was measured with the flag OFF (script).
    So: compliance checks always run with the flag OFF (unset_quad_corrections=False), pdf_to_markdown runs with the flag ON
    (pymupdf4llm needs it), and both are inside the lock so the flag never changes midway."""
    import pymupdf
    with PYMUPDF_LOCK:
        prev = bool(pymupdf.TOOLS.unset_quad_corrections())
        pymupdf.TOOLS.unset_quad_corrections(bool(unset_quad_corrections))
        try:
            yield
        finally:
            pymupdf.TOOLS.unset_quad_corrections(prev)
