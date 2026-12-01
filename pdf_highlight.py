"""
pdf_highlight.py
------------------
Extracts the coordinates (bounding box) of each word in the original PDF file (pdfplumber),
and finds the position (page + bbox) of 1 highlighted text passage (taken from the converted
Markdown used by the grading pipeline) in that VERY original PDF -- to draw the
highlight overlay at the right position when showing the original PDF again on the web (PDF.js),
instead of only highlighting the reflowed text as before.

Since PDF -> Markdown (pdf_to_md.py, using pymupdf4llm) can drift slightly from the
original PDF text (whitespace, line breaks, extra markdown characters), an exact string
match isn't possible -- fuzzy matching is used (rapidfuzz, already in
requirements.txt) on each N-word window sliding across the PDF to find the starting point
that best matches the chunk to highlight.

Only call it for chunks REALLY flagged (status != "ok") -- scanning the whole
PDF for EVERY chunk (including the "ok" chunks, the majority) would be needlessly slow.
"""

import re

import pdfplumber
from rapidfuzz import fuzz

from citation_extractor import _section_field


def extract_words_per_page(pdf_path: str) -> list[dict]:
    """Returns [{"page": 1, "width": .., "height": .., "words": [{"text": ..,
    "x0": .., "top": .., "x1": .., "bottom": ..}, ...]}, ...].

    pdfplumber's "top"/"bottom" coordinates are already in a top-down system (like
    a canvas/screen, origin at the top-left) -- matching directly the system
    PDF.js uses to draw the overlay, with no axis flip needed as with raw PDF coordinates
    (which are measured from the bottom-left)."""
    pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            words = page.extract_words(keep_blank_chars=False)
            pages.append({
                "page": i,
                "width": float(page.width),
                "height": float(page.height),
                "words": [
                    {"text": w["text"], "x0": w["x0"], "top": w["top"], "x1": w["x1"], "bottom": w["bottom"]}
                    for w in words
                ],
            })
    return pages


def boilerplate_pages_from_sections(sections: list[dict]) -> set[int]:
    """Returns the set of page numbers belonging to 'boilerplate' sections (List of
    Tables, List of Figures, Table of Contents, Acknowledgement...) --
    used to EXCLUDE them from locate_text_bboxes()'s search scope.

    Why it's needed: boilerplate pages like 'List of Tables'/'List of
    Figures' often REPEAT the titles of the real content sections verbatim
    (e.g. 'Table 2.1. Why RAG was chosen for this project' repeating exactly the
    title of section '2.5.2 Why RAG was chosen for this project') -- a fuzzy
    match over the whole raw PDF easily catches this short listing line instead
    of the real passage, even though BM25 (Stage 4) chose the RIGHT content section
    from the start (BOILERPLATE_TITLES already removes boilerplate from content_sections
    -- the bug is only in the step finding coordinates in the PDF, not in choosing
    the evidence)."""
    pages: set[int] = set()
    for i, s in enumerate(sections):
        page_start = _section_field(s, "page_start")
        if _section_field(s, "section_type") != "boilerplate" or not page_start:
            continue
        end = None
        for nxt in sections[i + 1:]:
            nxt_page = _section_field(nxt, "page_start")
            if nxt_page:
                end = nxt_page
                break
        end = end if end is not None else page_start
        pages.update(range(page_start, end + 1))
    return pages


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _alnum_len(text: str) -> int:
    return len(re.sub(r"[\W_]+", "", text))


def locate_text_bboxes(pages: list[dict], chunk_text: str, window_words: int = 6, min_score: float = 78.0,
                       trim_to_length: bool = False) -> list[dict]:
    """Finds the position (page + bbox PER LINE) of chunk_text in the PDF.

    How: slides a `window_words`-word window across the whole PDF (every
    page), fuzzy-matching (rapidfuzz.fuzz.ratio) it against the FIRST `window_words`
    words of chunk_text -- the best-matching position is taken as the
    starting point, then extended by chunk_text's length to collect the
    following consecutive words.

    Returns [] if no sufficiently reliable position is found (a match score below
    `min_score`) -- happens when PDF->Markdown drifts too much, or the chunk
    isn't really in this PDF.

    trim_to_length (3B-5, OFF by default -- the old behavior unchanged): stops collecting
    words as soon as the collected alphanumeric characters equal chunk_text's, so the highlight does NOT
    spill into the next entry / sentence (the ×1.3 estimate below deliberately over-collects)."""
    target = _normalize(chunk_text)
    if not target:
        return []
    target_words = target.split()
    if not target_words:
        return []
    probe = " ".join(target_words[:window_words])

    best = None  # (score, page_idx, word_start_idx)
    for p_idx, page in enumerate(pages):
        norm_words = [_normalize(w["text"]) for w in page["words"]]
        for i in range(max(len(norm_words) - window_words + 1, 0)):
            window = " ".join(norm_words[i:i + window_words])
            if not window:
                continue
            score = fuzz.ratio(probe, window)
            if best is None or score > best[0]:
                best = (score, p_idx, i)

    if best is None or best[0] < min_score:
        return []

    _, p_idx, start_i = best
    page = pages[p_idx]
    words = page["words"]

    # Estimates the number of words to collect = the chunk's word count (a Markdown chunk may have
    # slightly more/fewer words than the original PDF due to different word splitting -- multiplied by a margin).
    approx_n = min(len(words) - start_i, int(len(target_words) * 1.3) + window_words)
    candidate_words = words[start_i:start_i + approx_n]

    # Stops when the vertical gap (top) between 2 CONSECUTIVE words (in reading order)
    # exceeds an abnormal threshold -- a sign that approx_n over-estimated, wrongly
    # collecting into an UNRELATED passage/bullet visually far away
    # (e.g. past the end of 1 bullet point, jumping down to the next bullet because
    # target_words is longer than the matched passage's real remaining words).
    # Without the stop, these "ghost" lines would be drawn as empty highlight
    # bars (no text, since they don't really belong to the passage to highlight).
    if candidate_words:
        heights = [w["bottom"] - w["top"] for w in candidate_words if w["bottom"] > w["top"]]
        median_h = sorted(heights)[len(heights) // 2] if heights else 12.0
        max_gap = median_h * 2.5

        matched_words = [candidate_words[0]]
        prev_top = candidate_words[0]["top"]
        for w in candidate_words[1:]:
            if w["top"] - prev_top > max_gap:
                break
            matched_words.append(w)
            prev_top = w["top"]
    else:
        matched_words = candidate_words

    if trim_to_length and matched_words:
        need, got, cut = _alnum_len(target), 0, len(matched_words)
        for k, w in enumerate(matched_words):
            got += _alnum_len(w["text"].lower())
            if got >= need:
                cut = k + 1
                break
        matched_words = matched_words[:cut]

    # Groups words into bboxes PER LINE (the same "top" +-3px) so a multi-line
    # highlight isn't drawn as 1 big rectangle covering the whole passage.
    lines: dict[int, list[dict]] = {}
    for w in matched_words:
        line_key = round(w["top"] / 3)
        lines.setdefault(line_key, []).append(w)

    boxes = []
    for line_words in lines.values():
        boxes.append({
            "page": page["page"],
            "page_width": page["width"],
            "page_height": page["height"],
            "x0": min(w["x0"] for w in line_words),
            "top": min(w["top"] for w in line_words),
            "x1": max(w["x1"] for w in line_words),
            "bottom": max(w["bottom"] for w in line_words),
        })
    return boxes
