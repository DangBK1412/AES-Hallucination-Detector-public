# -*- coding: utf-8 -*-
"""
Converts a PDF rubric to text (round 33 "2A-2", task 1). TWO FORMS are supported:
  "text"  -- a PDF with a normal text layer, read as now (fitz get_text, with whitespace reconstructed -- see
             _reconstruct_page_text()).
  "table" -- a table PDF (a scoring sheet with criterion/level columns): tables are recognized with page.find_tables()
             (PyMuPDF), KEEPING the row–column structure. The level/score column is kept as CONTEXT, NOT extracted as
             scores (no grading).
  "scan"  -- NO LONGER SUPPORTED (decision of round "2A-2d", task 5 -- OCR dropped): no text layer (or nearly empty
             relative to the page count) -> `extract_rubric()` returns a clear error right away, NOT extracting/saving/
             usable with run_all(). The user must upload a PDF exported from Word or an original electronic copy with a
             text layer. See SCAN_REJECT_MESSAGE, PARTIAL_SCAN_WARNING, eval/known_limits_2026-09-25.md section G.

Reuses exactly the existing "has a text layer" threshold of checker/compliance_checks_v1.text_layer_status()
(PROJECT_TEXT_LAYER_MIN_CHARS_PER_PAGE=50, PROJECT_TEXT_LAYER_MIN_PAGE_FRACTION=0.5) — no separate threshold, avoiding 2
different definitions of "has a text layer" in the same project.
"""
from pathlib import Path

import fitz

from checker.compliance_checks_v1 import PROJECT_TEXT_LAYER_MIN_CHARS_PER_PAGE, PROJECT_TEXT_LAYER_MIN_PAGE_FRACTION

# rubric_pdf_reader's own threshold (NOT in compliance_checks_v1): what % of pages must have a SIGNIFICANT TABLE
# (>=2 columns, >=2 rows) to count as the "table" form rather than plain "text". A parameter, recorded in the changes file.
RUBRIC_TABLE_PAGE_FRACTION = 0.5
# The distance threshold (pt) between 2 adjacent characters to count as a "lost space" (round "2A-2d", task 1c) -- the
# effect when Word exports a PDF encoding the gap between 2 words PURELY as a position offset, WITHOUT a real ' ' character
# in the content stream, making fitz get_text("text")/"words" glue the 2 words ("lềtrên"). Measured directly on
# docs/Huong_dan_trinh_bay_khoa_luan_TN.pdf: the gap INSIDE 1 word (kerning) <= 0.15pt; the gap AT A LOST-SPACE
# POSITION >= 3.4pt (exactly the width of 1 real space at the same font size) -- a safety margin over 20 times normal
# kerning, independent of this document's particular font size.
SPACE_RECONSTRUCT_GAP_PT = 1.0

SCAN_REJECT_MESSAGE = ("Rubric này là bản scan (không có lớp chữ). Hệ thống chưa hỗ trợ bản scan. Hãy tải bản PDF "
                       "xuất từ Word hoặc bản điện tử gốc.")


def classify_rubric_pdf(path):
    """-> {'kind': 'text'|'table'|'scan', 'n_pages', 'pages_with_text', 'table_pages', 'pages_without_text', 'reason'}.
    `pages_without_text` (round "2A-2d", task 5c): the page numbers (1-based) WITHOUT enough text layer even though the PDF
    as a whole isn't treated as a "scan" -- used to warn + make the reviewer confirm before continuing (criteria on these
    pages won't be extracted). Does NOT open it differently by kind — only CLASSIFIES; extract_rubric() is what actually
    reads the content by the determined kind."""
    doc = fitz.open(str(path))
    try:
        n = len(doc)
        if n == 0:
            return {"kind": "scan", "n_pages": 0, "pages_with_text": 0, "table_pages": 0, "pages_without_text": [],
                    "reason": "PDF không có trang nào."}
        chars = [len(p.get_text("text").strip()) for p in doc]
        pages_without_text = [i + 1 for i, c in enumerate(chars) if c < PROJECT_TEXT_LAYER_MIN_CHARS_PER_PAGE]
        pages_with_text = n - len(pages_without_text)
        if pages_with_text / n < PROJECT_TEXT_LAYER_MIN_PAGE_FRACTION:
            return {"kind": "scan", "n_pages": n, "pages_with_text": pages_with_text, "table_pages": 0,
                    "pages_without_text": pages_without_text,
                    "reason": f"Chỉ {pages_with_text}/{n} trang có text layer đủ dày (ngưỡng {PROJECT_TEXT_LAYER_MIN_PAGE_FRACTION:.0%}) — coi là bản scan/ảnh."}
        table_pages = 0
        for p in doc:
            try:
                tabs = [t.extract() for t in p.find_tables().tables]
            except Exception:
                tabs = []
            if any(len(rows) >= 2 and len(rows[0]) >= 2 for rows in tabs):
                table_pages += 1
        if table_pages / n >= RUBRIC_TABLE_PAGE_FRACTION:
            return {"kind": "table", "n_pages": n, "pages_with_text": pages_with_text, "table_pages": table_pages,
                    "pages_without_text": pages_without_text,
                    "reason": f"{table_pages}/{n} trang có bảng ≥2×2 (ngưỡng {RUBRIC_TABLE_PAGE_FRACTION:.0%}) — coi là phiếu chấm dạng bảng."}
        return {"kind": "text", "n_pages": n, "pages_with_text": pages_with_text, "table_pages": table_pages,
                "pages_without_text": pages_without_text,
                "reason": f"{pages_with_text}/{n} trang có text layer, {table_pages}/{n} trang có bảng ≥2×2 (dưới ngưỡng bảng) — văn bản thường."}
    finally:
        doc.close()


def _reconstruct_page_text(page):
    """-> the text of 1 page, reconstructing lost spaces from the bbox gap between adjacent characters (a BUG FIX, round
    "2A-2d" task 1c) -- see SPACE_RECONSTRUCT_GAP_PT. ONLY used by rubric_pdf_reader (NOT applied to the user-submission
    extraction path — see eval/changes/2026-10-07_rubric_space_reconstruction.md; Task 1b measured 3 real submissions
    WITHOUT this bug, so that extraction path doesn't need to/mustn't change in this round)."""
    d = page.get_text("rawdict")
    lines_out = []
    for block in d["blocks"]:
        if "lines" not in block:
            continue
        for line in block["lines"]:
            chars = []
            for span in line["spans"]:
                chars.extend(span.get("chars", []))
            if not chars:
                continue
            buf = [chars[0]["c"]]
            for i in range(1, len(chars)):
                prev_c, cur_c = chars[i - 1], chars[i]
                gap = cur_c["bbox"][0] - prev_c["bbox"][2]
                if cur_c["c"] != " " and prev_c["c"] != " " and gap > SPACE_RECONSTRUCT_GAP_PT:
                    buf.append(" ")
                buf.append(cur_c["c"])
            lines_out.append("".join(buf))
        lines_out.append("")
    return "\n".join(lines_out)


def _extract_text_or_table(path, kind):
    doc = fitz.open(str(path))
    try:
        pages = []
        for i, p in enumerate(doc):
            entry = {"page": i + 1, "text": _reconstruct_page_text(p), "tables": [], "source": "text_layer"}
            if kind == "table":
                try:
                    for t in p.find_tables().tables:
                        rows = t.extract()
                        if len(rows) >= 2 and len(rows[0]) >= 2:
                            entry["tables"].append(rows)
                except Exception:
                    pass
            pages.append(entry)
        return pages
    finally:
        doc.close()


def extract_rubric(path, kind=None):
    """-> dict {'kind', 'pages': [...], 'error': str|None, 'classify': {...}}. `kind=None` classifies automatically via
    classify_rubric_pdf(). Each 'pages' element: {'page','text','tables','source'}. `kind='scan'` (round "2A-2d",
    task 5 -- OCR dropped): returns `error=SCAN_REJECT_MESSAGE` right away, `pages=[]` -- NOT extracted, the caller above
    (rubric_web.py) must stop at the upload step, not allowing saving/use with run_all()."""
    info = classify_rubric_pdf(path) if kind is None else {"kind": kind}
    k = info["kind"]
    if k == "scan":
        return {"kind": "scan", "pages": [], "error": SCAN_REJECT_MESSAGE, "classify": info}
    pages = _extract_text_or_table(path, k)
    return {"kind": k, "pages": pages, "error": None, "classify": info}


def full_text(extracted):
    """Joins all the pages' text into 1 string -- used for the stream-detection/criterion-extraction steps (which only need
    to find sentences + page numbers via `locate()`)."""
    return "\n".join(p["text"] for p in extracted["pages"])


def locate(extracted, needle, fold=None):
    """Finds `needle` (a sentence/phrase) in the pages of `extracted`, returning the first matching page number (1-based), or
    None. `fold` (optional) is a normalization function applied to both the needle and the page text before comparing (e.g.
    whitespace normalization) -- by default only strip + collapse whitespace (exactly Task 3's requirement: 'compare after
    normalizing whitespace')."""
    import re
    def _default_fold(t):
        return re.sub(r"\s+", " ", t).strip()
    fold = fold or _default_fold
    n = fold(needle)
    if not n:
        return None
    for p in extracted["pages"]:
        if n in fold(p["text"]):
            return p["page"]
    return None
