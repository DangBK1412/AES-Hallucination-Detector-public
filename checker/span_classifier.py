# -*- coding: utf-8 -*-
"""
Classifies each text span in the PDF into one of several categories BEFORE
applying the typography rule (FMT-FONT-01) -- round 13, Task 1.

Reason: the "Times New Roman size 13" rule applies to BODY TEXT ONLY. Chapter
headings, captions, page numbers, content inside tables, code blocks, text
inside figures, and cover/table-of-contents pages are all VALID with a
different font (Template 1-9 even has its own rules of 14/16/22/24 for the
cover and headings). Lumping them all into one denominator makes the "correct
font" percentage meaningless.

CATEGORIES (priority order -- a span falls into the FIRST category it matches):
  front_matter  pages before CHAPTER 1 (cover, acknowledgements, table of
                contents, lists)
  back_matter   from the "REFERENCES"/"DANH MUC TAI LIEU THAM KHAO" line onward
  page_number   a line with just a number (Arabic/Roman) in the top/bottom
                12% band of the page
  table         inside the bbox of a table found by page.find_tables()
  figure_text   inside the bbox of an embedded image or a vector-drawing
                cluster
  code          monospace font (flag bit 3, or name Consolas/Courier/Mono)
  caption       line starting with Hinh/Bang/Figure/Table N.M
  heading       line starting with CHUONG/CHAPTER, or a section number
                "N.M ..." where the ENTIRE span on the line is bold or size
                > 13; OR a standalone line <=100 characters, ENTIRELY bold
                AND size > 13.5pt
  bullet_glyph  a bullet character (•, ◦, ▪, -, ...) alone in a span
  body          everything else

Known limitation (stated, not hidden): find_tables() only catches tables with
ruled lines; unruled tables fall through to "body". cluster_drawings() can
merge underlines/page borders into one "figure" -- large clusters > 60% of
the page are already excluded.
"""
import re
import threading
from collections import Counter

import fitz

_REF_HEADING = re.compile(
    r"^\s*(REFERENCES|DANH\s*M\S*C\s*T\S*I\s*LI\S*U\s*THAM\s*KH\S*O)\s*$", re.IGNORECASE
)
# CAP-CONTENT-START (round 33, task 1): the "chuong" (chapter) keyword can be parameterized via
# rubric.capabilities.CAP-CONTENT-START.chapter_word_pattern -- default is IDENTICAL to before round 33 (keeps byte parity).
# Change it via set_chapter_word_pattern(), NOT by direct assignment (it must rebuild _CHAPTER_LINE).
CHAPTER_WORD_PATTERN = r"CH(Ư|U)ƠNG|CHAPTER"
_CHAPTER_LINE = re.compile(r"^\s*(" + CHAPTER_WORD_PATTERN + r")\s+(\d+|[IVXLC]+)\b", re.IGNORECASE)


def set_chapter_word_pattern(pattern):
    """Overrides CHAPTER_WORD_PATTERN and rebuilds _CHAPTER_LINE (called from compliance_checks_v1.reload_rubric_params()).
    pattern=None restores the QD 2020 default."""
    global CHAPTER_WORD_PATTERN, _CHAPTER_LINE
    CHAPTER_WORD_PATTERN = pattern if pattern is not None else r"CH(Ư|U)ƠNG|CHAPTER"
    _CHAPTER_LINE = re.compile(r"^\s*(" + CHAPTER_WORD_PATTERN + r")\s+(\d+|[IVXLC]+)\b", re.IGNORECASE)
_NUMBERED_HEADING = re.compile(r"^\s*\d+(\.\d+){1,4}\.?\s*\S")
# REAL caption: "Hinh 1.1 Tieu de..." -- after the number (and an optional . or :) comes a word
# STARTING WITH AN UPPERCASE LETTER/DIGIT/BRACKET ("Bang 1.1 Bang du lieu mau"). A prose sentence
# starting with "Bang 1.1 duoi day tom tat..." / "Figure 2.1 shows..." (lowercase) is NOT a caption
# -- originally both were treated as captions, causing double-counting when checking the sequence number (round 14).
_CAPTION_LINE = re.compile(r"^\s*(?i:Hình|Bảng|Figure|Table)\s+\d+(?:\.[ ]?\d+)?(?!\d)[.:]?\s+[A-ZÀ-Ỹ0-9(“\"]")
_PAGE_NUM = re.compile(r"^\s*(\d{1,4}|[ivxlcdm]{1,7})\s*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*[•◦▪▫■□●○\-–—·]\s*$")
_ZW = re.compile(r"[​‌‍﻿]")
_MONO_NAMES = ("consolas", "courier", "mono", "menlo", "inconsolata", "sourcecodepro", "lucidaconsole")

BOLD_FLAG, MONO_FLAG = 16, 8

# Code blocks that DON'T use a monospace font (P2P has T-SQL code pasted in Times New Roman
# 12.96pt): detected from the LINE CONTENT instead. Signals (~1 signal per line is enough):
_CODE_SIGNALS = [
    re.compile(r"@[A-Za-z_]\w*"),                                   # T-SQL variable / CSS at-rule
    re.compile(r"#[A-Za-z_]\w*"),                                 # temp table #Schedule (not "C#")
    re.compile(r"^(?:BEGIN|END|GO|ELSE|THEN|COMMIT|ROLLBACK)\s*;?$"),   # line with just one block keyword
    re.compile(r"^(?:DECLARE|CREATE|ALTER|DROP|INSERT INTO|UPDATE|DELETE FROM|SELECT|WHERE|FROM|VALUES|SET)\s+\S"),
    re.compile(r"[;{}]\s*$"),                                        # ends with ; { }
    re.compile(r"\w+\([^)]*\)\s*[;{]?\s*$"),                          # function call ending the line: DATEADD(...)
    re.compile(r"(?:def|function|const|let|var|return|import|class)\s+\w+"),
    re.compile(r"=>|::|==|!=|\+\+|&&|\|\|"),
]


def looks_like_code_line(text):
    t = text.strip()
    if not t or len(t) > 140:
        return False
    # a prose line with many long lowercase words -> not code, even with a stray signal
    prose_words = len(re.findall(r"\b[a-zà-ỹ]{4,}\b", t))
    if prose_words >= 5:
        return False
    return any(p.search(t) for p in _CODE_SIGNALS)


_TOC_TAIL = re.compile(r"(?:\.{2,}|…+|\s{2,})\s*(?:\d+|[ivxlc]+)\s*$|\s\d{1,3}\s*$", re.IGNORECASE)


def find_content_start(doc):
    """The first page with a HEADING LINE 'CHUONG 1'/'CHAPTER 1'. Skips (a) a page with
    'CHUONG 2' (a table of contents listing multiple chapters) and (b) a line ending with
    dot-leaders + a page number ("CHUONG 1. MO DAU ....... 1") -- so a table of contents
    listing only 1 chapter (or non-consecutive chapters) isn't mistaken for a content page."""
    for idx in range(len(doc)):
        text = doc[idx].get_text("text")
        if re.search(r"(?:" + CHAPTER_WORD_PATTERN + r")\s+(2|II)\b", text, re.IGNORECASE):
            continue  # table-of-contents page listing multiple chapters
        for line in text.split("\n"):
            l = _ZW.sub("", line).strip()
            if re.match(r"^(?:" + CHAPTER_WORD_PATTERN + r")\s+(1|I)\b", l, re.IGNORECASE) and not _TOC_TAIL.search(l):
                return idx
    return None


def find_back_matter_start(doc):
    """(page_idx, y) of the LAST REFERENCES line (a table of contents may mention it earlier)."""
    found = None
    for idx in range(len(doc)):
        for b in doc[idx].get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = "".join(s["text"] for s in l["spans"])
                if _REF_HEADING.match(_ZW.sub("", t)):
                    found = (idx, l["bbox"][1])
    return found


def _is_mono(span):
    return bool(span["flags"] & MONO_FLAG) or any(m in span["font"].lower() for m in _MONO_NAMES)


def _inside(bbox, rects, slack=1.0):
    x0, y0, x1, y1 = bbox
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return any(r.x0 - slack <= cx <= r.x1 + slack and r.y0 - slack <= cy <= r.y1 + slack for r in rects)


# Memo: _figure_rects/_table_rects are called from both classify_document() AND check_caption_position() for the same page.
# Key = (doc, page number), and checks the actual doc OBJECT (not just id() -- id() gets reused, see _classified).
_RECT_CACHE = {}
_RECT_LOCK = threading.Lock()   # protects _RECT_CACHE: inserting (this thread) and deleting (another thread's run_all) at the
                                # same time raises RuntimeError "dictionary changed size during iteration" (test_pymupdf_state.py (B))


def _memo(kind, page, compute):
    key = (kind, id(page.parent), page.number)
    with _RECT_LOCK:
        hit = _RECT_CACHE.get(key)
    if hit is None or hit[0] is not page.parent:
        hit = (page.parent, compute(page))
        with _RECT_LOCK:
            _RECT_CACHE[key] = hit
    return list(hit[1])


def clear_rect_cache(doc=None):
    with _RECT_LOCK:
        for k in [k for k, v in _RECT_CACHE.items() if doc is None or v[0] is doc]:
            del _RECT_CACHE[k]


def _figure_rects_uncached(page):
    rects = []
    # get_image_info() does NOT hash the image content. The old version called get_image_rects(xref) -- that function hashes
    # each pixmap's md5 to match images (70% of the time on bai_B) -- but only the bbox is used anyway. Verified: the set of
    # bboxes (including repeat counts) is identical on every content page of 3 real theses (eval/test_rect_equivalence.py).
    for info in page.get_image_info():
        rects.append(fitz.Rect(info["bbox"]))
    try:
        page_area = page.rect.width * page.rect.height
        for r in page.cluster_drawings():
            if r.width * r.height < 0.6 * page_area and r.width > 20 and r.height > 20:
                rects.append(r)
    except Exception:
        pass
    return rects


def _figure_rects(page):
    return _memo("fig", page, _figure_rects_uncached)


def _table_rects_uncached(page):
    try:
        return [fitz.Rect(t.bbox) for t in page.find_tables().tables]
    except Exception:
        return []


def _table_rects(page):
    return _memo("tab", page, _table_rects_uncached)


def classify_document(doc):
    """Returns (spans, meta). Each span: dict(page, text, font, size, flags,
    bbox, category, line_text). meta: content_start, back_matter."""
    content_start = find_content_start(doc)
    back = find_back_matter_start(doc)
    out = []
    for pi, page in enumerate(doc):
        h = page.rect.height
        tables = _table_rects(page) if content_start is not None and pi >= content_start else []
        figs = _figure_rects(page) if content_start is not None and pi >= content_start else []
        for bi, b in enumerate(page.get_text("dict")["blocks"]):
            for li, l in enumerate(b.get("lines", [])):
                spans = [s for s in l["spans"] if _ZW.sub("", s["text"]).strip()]
                if not spans:
                    continue
                line_text = _ZW.sub("", "".join(s["text"] for s in l["spans"])).strip()
                y0, y1 = l["bbox"][1], l["bbox"][3]
                line_all_bold_or_big = all((s["flags"] & BOLD_FLAG) or s["size"] > 13.5 for s in spans)
                # A STANDALONE line, ENTIRELY bold and larger than body text --
                # defines heading typography, including when the section number
                # ("1.1") and the section title ("Background") are split by Word
                # into 2 separate lines (seen on baocao2: 60 lines like this).
                # The 13.5pt and 100-character thresholds are PROJECT-DEFINED.
                line_is_standalone_title = (
                    all((s["flags"] & BOLD_FLAG) and s["size"] > 13.5 for s in spans) and len(line_text) <= 100
                )
                for s in spans:
                    if content_start is None or pi < content_start:
                        cat = "front_matter"
                    elif back and (pi > back[0] or (pi == back[0] and y0 >= back[1] - 1)):
                        cat = "back_matter"
                    elif (y0 < h * 0.12 or y1 > h * 0.88) and _PAGE_NUM.match(line_text):
                        cat = "page_number"
                    elif _inside(s["bbox"], tables):
                        cat = "table"
                    elif _inside(s["bbox"], figs):
                        cat = "figure_text"
                    elif _is_mono(s) or looks_like_code_line(line_text):
                        cat = "code"
                    elif _CAPTION_LINE.match(line_text):
                        cat = "caption"
                    elif ((_CHAPTER_LINE.match(line_text) or _NUMBERED_HEADING.match(line_text)) and line_all_bold_or_big) \
                            or line_is_standalone_title:
                        cat = "heading"
                    elif _BULLET.match(s["text"]):
                        cat = "bullet_glyph"
                    else:
                        cat = "body"
                    out.append({
                        "page": pi + 1, "text": s["text"], "font": s["font"], "size": round(s["size"], 2),
                        "flags": s["flags"], "bbox": tuple(round(v, 1) for v in s["bbox"]),
                        "category": cat, "line_text": line_text, "line_id": (pi, bi, li), "origin_y": round(s["origin"][1], 3),
                    })
    return out, {"content_start": content_start, "back_matter": back}


def text_of(spans, categories):
    """Joins the text of the spans belonging to `categories`, with a line break
    between PDF lines (preserving document order). The first span of each line
    carries the whole line_text, so it only needs to be taken once per line --
    but filtering must happen PER span by category, so it's joined from
    span['text'] and then grouped by line_id."""
    by_line, order = {}, []
    for s in spans:
        if s["line_id"] not in by_line:
            by_line[s["line_id"]] = []
            order.append(s["line_id"])
        by_line[s["line_id"]].append(s)
    out = []
    for k in order:
        group = by_line[k]
        if all(s["category"] in categories for s in group):
            out.append(group[0]["line_text"])  # uniform line: keep the original spacing
        else:
            kept = [_ZW.sub("", s["text"]).strip() for s in group if s["category"] in categories]
            if kept:
                out.append(" ".join(kept))
    return "\n".join(out)


def category_totals(spans):
    c = Counter()
    for s in spans:
        c[s["category"]] += len(s["text"])
    return c
