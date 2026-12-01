# -*- coding: utf-8 -*-
"""
Detects IMAGE-FORM FORMULAS in content sections (round 27, task 4). NO OCR, does NOT read the formula's content --
only detects presence/absence and inserts a placeholder block into the markdown, so the content lane (LLM audit)
knows "there's a formula here, unreadable" instead of silently skipping it as it currently does (measured in
eval/formula_scan_2026-09-30.md: the formula image + its equation number disappear entirely from pymupdf4llm's markdown).

Detection criteria (deliberately NARROW, no inference): an embedded IMAGE on a content page, where
  (a) there is NO "Hinh N"/"Bang N"/"Figure N"/"Table N" caption within PROJECT_CAPTION_MAX_GAP_PT (45pt) vertically,
      overlapping horizontally -- meaning it's NOT a figure/table already handled by TABFIG-*;
  (b) there's a SHORT standalone line like "(a.b)", close to the right margin (>= 75% of page width), nearby vertically.
An image that doesn't satisfy (b) is NOT flagged (there's no other independent signal to distinguish a "formula
image" from a "decorative/other image" -- per the "no further inference" requirement).

Insertion position: the text line immediately BEFORE the image vertically on the same page (the anchor) is usually
STILL present in the markdown (only the formula/equation-number line tends to get dropped by pymupdf4llm, prose
lines are usually kept); the placeholder is inserted right after that anchor in the markdown segment for that page.
If no anchor is found (the image is at the top of the page, or the anchor was also dropped) -> insert right after
that page's "<!-- Trang N -->" marker, with no other guessed position.
"""
import re

import fitz

_CAPTION = re.compile(r"^\s*(Hình|Bảng|Figure|Table)\s+\d", re.IGNORECASE)
_NUM_TAIL = re.compile(r"^\(\s*(\d+)\.(\d+)\s*\)$")
CAPTION_GAP_PT = 45
NUM_GAP_PT = 20


def _text_lines(page):
    """[(bbox, text)] for every line on the page, sorted by y."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            txt = "".join(s["text"] for s in l["spans"]).strip()
            if txt:
                out.append((l["bbox"], txt))
    out.sort(key=lambda x: x[0][1])
    return out


def _overlap_x(a, b):
    lo, hi = max(a[0], b[0]), min(a[2], b[2])
    return max(0.0, hi - lo)


def scan_formula_images(doc, content_start=0):
    """-> [{'page': 1-based, 'number': '2.1' or None, 'bbox': [...], 'anchor_text': str or None}], sorted by (page, y)."""
    out = []
    for pi in range(content_start, len(doc)):
        page = doc[pi]
        try:
            images = page.get_image_info()
        except Exception:
            images = []
        if not images:
            continue
        lines = _text_lines(page)
        captions = [(bb, t) for bb, t in lines if _CAPTION.match(t)]
        numbers = [(bb, t, m) for bb, t in lines for m in [_NUM_TAIL.match(t)] if m and bb[2] >= 0.75 * page.rect.width]
        for img in images:
            bb = img["bbox"]
            if bb[2] - bb[0] < 20 or bb[3] - bb[1] < 10:   # skip images that are too small (rules, icons...)
                continue
            has_caption = any(_overlap_x(bb, cb) > 0 and (-CAPTION_GAP_PT <= bb[1] - cb[3] <= CAPTION_GAP_PT or -CAPTION_GAP_PT <= cb[1] - bb[3] <= CAPTION_GAP_PT)
                               for cb, _ in captions)
            if has_caption:
                continue
            near_num = [(nb, txt, m) for nb, txt, m in numbers if -NUM_GAP_PT <= nb[1] - bb[1] <= bb[3] - bb[1] + NUM_GAP_PT]
            if not near_num:
                continue
            nb, ntxt, m = near_num[0]
            anchor = None
            for lb, ltxt in lines:
                if lb[1] < bb[1] - 1 and not _NUM_TAIL.match(ltxt):
                    anchor = ltxt
            out.append({"page": pi + 1, "number": f"{m.group(1)}.{m.group(2)}", "bbox": list(bb), "anchor_text": anchor})
    return out


def placeholder(det):
    num = f" số hiệu ({det['number']})" if det.get("number") else " không rõ số hiệu"
    return f"\n\n[công thức dạng ảnh, trang {det['page']},{num} — hệ thống không đọc được]\n\n"


_PAGE_MARK = re.compile(r"(<!-- Trang (\d+) -->)")


def insert_placeholders(markdown_text, detections):
    """Inserts a placeholder for each detection on its EXACT page, right after anchor_text if it can be found in that
    page's markdown, otherwise right after the page marker. Does NOT touch anything else in the markdown."""
    if not detections:
        return markdown_text
    parts = _PAGE_MARK.split(markdown_text)
    # parts: [pre, mark0, num0, seg0, mark1, num1, seg1, ...] (re.split with a group keeps the mark too)
    by_page = {}
    for det in detections:
        by_page.setdefault(det["page"], []).append(det)
    out = [parts[0]]
    i = 1
    while i < len(parts):
        mark, num, seg = parts[i], parts[i + 1], parts[i + 2]
        page_no = int(num)
        dets = by_page.get(page_no, [])
        out.append(mark)
        if dets:
            for det in dets:
                ph = placeholder(det)
                anchor = det.get("anchor_text")
                pos = seg.find(anchor) if anchor else -1
                end = pos + len(anchor) if pos != -1 else 0
                if det.get("number"):
                    # the equation number "(a.b)" SOMETIMES remains in the markdown (unlike the image, it isn't
                    # dropped by pymupdf4llm) but gets STUCK onto the following sentence (loses the sentence
                    # boundary -- exactly what Task 1(e) worried about). Since the placeholder with the number has
                    # already been inserted, this extra duplicate is removed RIGHT AFTER the insertion point
                    # (within 200 characters), to keep it from sticking to the next sentence.
                    stray = re.compile(r"\(\s*" + re.escape(det["number"]).replace(r"\.", r"\s*\.\s*") + r"\s*\)\s*")
                    window = seg[end:end + 200]
                    m = stray.search(window)
                    if m:
                        seg = seg[:end] + window[:m.start()] + window[m.end():] + seg[end + 200:]
                seg = seg[:end] + ph + seg[end:]
        out.append(seg)
        i += 3
    return "".join(out)


def annotate(pdf_path, markdown_text):
    """Reopens the PDF (by path), scans for image-form formulas, inserts placeholders into markdown_text. Returns the
    markdown with insertions (or unchanged if nothing is detected / the PDF cannot be opened)."""
    from checker.compliance_checks_v1 import _classified
    try:
        doc = fitz.open(str(pdf_path))
    except Exception:
        return markdown_text
    try:
        _, meta = _classified(doc)
        cs = meta.get("content_start")
        if cs is None:
            return markdown_text
        dets = scan_formula_images(doc, cs)
        return insert_placeholders(markdown_text, dets)
    finally:
        doc.close()
