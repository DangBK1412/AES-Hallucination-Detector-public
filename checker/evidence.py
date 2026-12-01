# -*- coding: utf-8 -*-
"""
EVIDENCE for each content-lane finding: the page containing the sentence, the paragraph containing the sentence (the
sentence is highlighted), a rendered image of the page.

pipeline5 only returns the claim + section name (section_title), NOT a page/paragraph. This module locates it back
in the PDF:
  1) exact match after normalization (strip non-alphanumeric characters, lowercase) on each page's text;
  2) no match (the LLM paraphrased slightly) -> fuzzy match by keyword ratio >= FUZZY_MIN over a window of
     consecutive lines;
  3) cannot be located -> returns None (the UI states "cannot be located", no fabrication).
A paragraph = consecutive lines on the page whose line spacing is <= 1.6 x the median line spacing (Word exports
each line as its own block, so paragraph boundaries are inferred from vertical spacing).
"""
import re
import statistics

import fitz

FUZZY_MIN = 0.8
_NORM = re.compile(r"[^0-9a-zà-ỹ]+")
_ALLOWED = re.compile(r"[0-9a-zà-ỹ]")


def norm(t):
    return _NORM.sub("", (t or "").lower())


def _norm_with_map(text):
    """Like norm(), but also returns idxs[i] = the RAW character position in `text` corresponding to the i-th
    normalized character (so the boundary line can be cut at the EXACT CHARACTER POSITION -- round 29, task 1c --
    instead of taking the whole line)."""
    text = text or ""
    chars, idxs = [], []
    for i, ch in enumerate(text):
        lc = ch.lower()
        if _ALLOWED.fullmatch(lc):
            chars.append(lc)
            idxs.append(i)
    return "".join(chars), idxs


def _raw_cut(text, norm_off):
    """The RAW character position in `text` corresponding to offset `norm_off` in the normalized string of `text`
    (0 = start of line)."""
    if norm_off is None or norm_off <= 0:
        return 0
    _, idxs = _norm_with_map(text)
    return idxs[norm_off] if norm_off < len(idxs) else len(text)


def _page_lines(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            txt = "".join(s["text"] for s in l["spans"]).strip()
            if txt:
                out.append({"text": txt, "y0": l["bbox"][1], "y1": l["bbox"][3]})
    out.sort(key=lambda l: l["y0"])
    return out


def _paragraph_ranges(lines):
    gaps = [b["y0"] - a["y0"] for a, b in zip(lines, lines[1:]) if 0 < b["y0"] - a["y0"] < 60]
    lead = statistics.median(gaps) if gaps else 20
    ranges, start = [], 0
    for i in range(1, len(lines)):
        if lines[i]["y0"] - lines[i - 1]["y0"] > 1.6 * lead:
            ranges.append((start, i))
            start = i
    ranges.append((start, len(lines)))
    return ranges


def _tokens(t):
    return set(re.findall(r"[0-9a-zà-ỹ]{3,}", (t or "").lower()))


def locate_claim(doc, claim, min_page=0):
    """-> {'page': 1-based, 'before','match','after': str, 'method': 'exact'|'fuzzy'} or None."""
    n = norm(claim)
    if not n:
        return None
    ctoks = _tokens(claim)
    best = None
    for pi in range(min_page, len(doc)):
        lines = _page_lines(doc[pi])
        if not lines:
            continue
        joined = "".join(norm(l["text"]) for l in lines)
        exact = n in joined
        # build the normalized-character -> line mapping
        starts, pos = [], 0
        for l in lines:
            starts.append(pos)
            pos += len(norm(l["text"]))
        if exact:
            k = joined.index(n)
            first = max(i for i, s in enumerate(starts) if s <= k)
            last = max(i for i, s in enumerate(starts) if s < k + len(n))
            # the NORMALIZED character position of the claim's start/end point, COMPUTED WITHIN the first/last
            # boundary line (not within the whole-page `joined` string) -- so _build() cuts correctly instead of
            # taking the whole line (bug from rounds 27-28: a boundary line can still contain words of ANOTHER SENTENCE)
            start_off = k - starts[first]
            end_off = (k + len(n)) - starts[last]
            return _build(doc, pi, lines, first, last, claim, "exact", start_off, end_off)
        if ctoks:   # fuzzy: window of <= 6 consecutive lines
            for i in range(len(lines)):
                for j in range(i, min(len(lines), i + 6)):
                    w = _tokens(" ".join(l["text"] for l in lines[i:j + 1]))
                    r = len(ctoks & w) / len(ctoks)
                    if r >= FUZZY_MIN and (best is None or r > best[0]):
                        best = (r, pi, lines, i, j)
    if best:
        _, pi, lines, i, j = best
        return _build(doc, pi, lines, i, j, claim, "fuzzy")
    return None


def _build(doc, pi, lines, first, last, claim, method, start_off=None, end_off=None):
    """start_off/end_off (only present for EXACT matches -- round 29): the normalized offset of the claim's
    start/end point WITHIN line `first`/`last`. Cuts at the EXACT CHARACTER POSITION in these two boundary lines
    instead of taking the whole line -- before round 29, `match` took the whole line, so if a boundary line still
    contained words from ANOTHER SENTENCE (very common: PDFs wrap text by page width, not by sentence boundary),
    those words would get stuck to the highlighted region (measured: 60-79% of exactly-matched claims across 3 real
    theses, see eval/sentence_boundary_bug_2026-09-30.md). A FUZZY match has no exact character position to cut at
    (the claim was paraphrased) so it keeps the old behavior (takes the whole line)."""
    para = next((a, b) for a, b in _paragraph_ranges(lines) if a <= first < b)
    a, b = para
    b = max(b, last + 1)
    first_raw, last_raw = lines[first]["text"], lines[last]["text"]
    cut1 = _raw_cut(first_raw, start_off) if start_off is not None else 0
    cut2 = _raw_cut(last_raw, end_off) if end_off is not None else len(last_raw)
    if first == last:
        pre, mid, suf = first_raw[:cut1], first_raw[cut1:cut2], first_raw[cut2:]
        before = " ".join([l["text"] for l in lines[a:first]] + ([pre] if pre else []))
        match = mid
        after = " ".join(([suf] if suf else []) + [l["text"] for l in lines[last + 1:b]])
    else:
        pre, first_mid = first_raw[:cut1], first_raw[cut1:]
        suf, last_mid = last_raw[cut2:], last_raw[:cut2]
        before = " ".join([l["text"] for l in lines[a:first]] + ([pre] if pre else []))
        match = " ".join([first_mid] + [l["text"] for l in lines[first + 1:last]] + [last_mid])
        after = " ".join(([suf] if suf else []) + [l["text"] for l in lines[last + 1:b]])
    return {"page": pi + 1, "before": before, "match": match, "after": after, "method": method}


def render_page_png(pdf_path, page_no, dpi=70):
    from pymupdf_lock import pymupdf_session
    _sess = pymupdf_session(False)
    _sess.__enter__()
    doc = fitz.open(str(pdf_path))
    try:
        if not 1 <= page_no <= len(doc):
            return None
        return doc[page_no - 1].get_pixmap(dpi=dpi).tobytes("png")
    finally:
        doc.close()
        _sess.__exit__(None, None, None)
