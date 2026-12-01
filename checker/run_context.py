# -*- coding: utf-8 -*-
"""3B-2: THE CONTEXT OF ONE RUN (RunContext) — extracts the PDF once, shared by every step of the /check flow.

Holds for ONE PDF report:
  - text_layer()          : the result of compliance_checks_v1.text_layer_status (under PYMUPDF_LOCK, like the old run_check);
  - md_text / sections    : pdf_to_md.pdf_to_markdown (still run in a CHILD PROCESS — the reason is in pdf_to_md.py) +
                            parse_sections + attach_full_text — exactly what the old citation_numbers did itself;
  - doc_index()           : content_evidence.build_doc_index (the fitz index for content questions);
  - memo(key, fn)         : memoizes any step's result (e.g. QĐ 2020 by group set). compliance_checks_v1.run_all takes a PATH
                            and opens fitz itself — the fitz document is NOT shared with it (changing PyMuPDF's signature/state
                            would touch the /compliance byte gate), only the result is memoized.
Each representation is computed LAZILY and only ONCE; calling again returns the same existing object. Each step's time is
recorded in `seconds` (seconds).
"""
import os
import tempfile
import time


class RunContext:
    def __init__(self, pdf_path):
        self.pdf_path = str(pdf_path)
        self.seconds = {}
        self._cache = {}

    def memo(self, key, fn):
        """Computes fn() once for `key`, recording the time in seconds[key] (the key's string)."""
        if key not in self._cache:
            t0 = time.perf_counter()
            self._cache[key] = fn()
            self.seconds[key if isinstance(key, str) else "|".join(map(str, key))] = round(time.perf_counter() - t0, 3)
        return self._cache[key]

    def text_layer(self):
        def _f():
            from checker import compliance_checks_v1 as cc
            with cc.PYMUPDF_LOCK:
                return cc.text_layer_status(self.pdf_path)
        return self.memo("text_layer", _f)

    @property
    def md_text(self):
        def _f():
            import pdf_to_md
            fd, md_path = tempfile.mkstemp(suffix=".md")
            os.close(fd)
            try:
                pdf_to_md.pdf_to_markdown(self.pdf_path, md_path)
                with open(md_path, encoding="utf-8") as f:
                    return f.read()
            finally:
                os.remove(md_path)
        return self.memo("pdf_to_markdown", _f)

    @property
    def sections(self):
        def _f():
            from step01_parse_sections import attach_full_text, parse_sections
            secs = parse_sections(self.md_text)
            attach_full_text(secs)
            return secs
        return self.memo("parse_sections", _f)

    def pdf_text(self):
        """3A-1b: the fitz text layer of the whole report (page.get_text(), pages joined) — the citation branch uses it to restore
        DOIs/URLs whose line-end "-" pdf_to_markdown dropped (citation_extractor.repair_link_hyphens). Under PYMUPDF_LOCK."""
        def _f():
            import fitz
            from checker import compliance_checks_v1 as cc
            with cc.PYMUPDF_LOCK:
                doc = fitz.open(self.pdf_path)
                try:
                    return "\n".join(page.get_text() for page in doc)
                finally:
                    doc.close()
        return self.memo("pdf_text", _f)

    def doc_index(self):
        def _f():
            from checker import content_evidence as ce
            return ce.build_doc_index(self.pdf_path)
        return self.memo("doc_index", _f)
