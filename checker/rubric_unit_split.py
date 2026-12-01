# -*- coding: utf-8 -*-
"""
Splits the rubric text into NUMBERED UNITS (round "2A-2b", task 4) — sentences (text/scan rubrics) or table rows
(table rubrics). The LLM (checker/rubric_llm_extract.py:extract_criteria_v2) may ONLY choose the unit's NUMBER + type + check
function, NOT rewrite the wording -- every criterion's `quote` is taken STRAIGHT from this numbered unit, eliminating the
cause "the LLM rephrased it so the quote isn't found in the text" (all 39/39 drops in the previous measurement round had this
cause) -- the grounding check (comparing quote with text) can NO LONGER fail for the quote, since quote = the text itself.
"""
import re

MIN_UNIT_CHARS = 8
_SENT_SPLIT = re.compile(r"(?<=[.;!?])\s+")


def _merge_short(frags):
    """-> list[str] -- merges a piece shorter than MIN_UNIT_CHARS into the piece RIGHT BEFORE it in the same paragraph/cell
    (round "2A-2e", task 1, BUG FIX: short units used to be silently dropped, even from the list the reviewer can see). If the
    short piece is the FIRST one (nothing to merge into yet), it's accumulated until long enough or the paragraph ends; if the
    whole line/cell has only 1 single short piece, it's STILL KEPT (not dropped) -- the reviewer can see it in the "sentences
    the system considers to carry no requirement" section instead of it vanishing without a trace."""
    merged = []
    buf = ""
    for frag in frags:
        frag = frag.strip()
        if not frag:
            continue
        buf = f"{buf} {frag}".strip() if buf else frag
        if len(buf) >= MIN_UNIT_CHARS:
            merged.append(buf)
            buf = ""
    if buf:
        if merged:
            merged[-1] = f"{merged[-1]} {buf}"
        else:
            merged.append(buf)  # nothing to merge into -- kept as is, not dropped
    return merged


# --- Joining PDF LINES into complete sentences/items (2C-3, task 3) -------------------------------------------------------
# Previously each PDF LINE was 1 unit -> a sentence spanning several lines was CUT (e.g. the QCE rubric's AI-disclosure
# requirement was split into 5 pieces). A GENERAL rule (not based on any file's content): the next line is JOINED to the previous
# line when the previous line was AUTO-WRAPPED -- nearly as long as the page's line width (>= WRAP_RATIO x the page's long-line
# length) OR ending with a comma/open bracket/hyphen -- AND the previous line doesn't end with sentence-ending punctuation, AND the
# next line does NOT start a new bulleted item ("●", "•", "-", "1.", "a)", ...). A short line without punctuation (a title, a
# noun-phrase list item) stands alone.
WRAP_RATIO = 0.6
_BULLET = re.compile(r"^\s*(?:[●•▪◦·▸►■□○\-–—*]|\(?\d{1,2}[.)]|\(?[a-zA-Z][.)])[\s​]")
_SENT_END = re.compile(r"[.;:!?…]['\"”’)]*\s*$")
_CONT_END = re.compile(r"[,(\-–/]\s*$")


def _logical_lines(text):
    """-> list[(joined text, is_bullet)] -- joins the auto-wrapped lines within 1 page."""
    lines = [l.strip() for l in text.split("\n")]
    lens = sorted(len(l) for l in lines if l)
    if not lens:
        return []
    long_len = lens[int(0.9 * (len(lens) - 1))]   # the page's "full" line length (90th percentile, robust to a few outlier lines)
    out = []
    prev_phys = None   # the last physical line joined into out[-1]
    for line in lines:
        if not line:
            prev_phys = None   # dong trong = het doan
            continue
        is_bullet = bool(_BULLET.match(line))
        join = (out and prev_phys is not None and not is_bullet and not _SENT_END.search(prev_phys)
                and (len(prev_phys) >= WRAP_RATIO * long_len or _CONT_END.search(prev_phys)))
        if join:
            out[-1][0] = f"{out[-1][0]} {line}"
        else:
            out.append([line, is_bullet])
        prev_phys = line
    return [(t, b) for t, b in out]


def split_units(extracted):
    """-> list[{'n' (1-based, unique across the whole rubric), 'text', 'page', 'source': 'sentence'|'table_row', 'bullet'}].
    `page` may be a page number (PDF) OR a location string (xlsx "Sheet1!B47", docx "đoạn 12") -- see
    checker/rubric_office_reader.py (round "2A-2e", task 2). Plain text: auto-wrapped PDF lines are JOINED into complete
    sentences/items BEFORE sentence splitting (2C-3, see _logical_lines); `bullet` = a unit starting a bulleted item. The
    unit text keeps the ORIGINAL characters (including the bullet) -- the units together still cover the full text."""
    units = []
    n = 0
    for p in extracted["pages"]:
        if p.get("tables"):
            for table in p["tables"]:
                row_texts = [" | ".join((cell or "").strip() for cell in row).strip(" |") for row in table]
                for text in _merge_short(row_texts):
                    n += 1
                    units.append({"n": n, "text": text, "page": p["page"], "source": "table_row", "bullet": False})
            continue  # a page with a table: only table rows are used as units, no extra sentence splitting (avoiding duplicate content)
        for line, is_bullet in _logical_lines(p["text"]):
            frags = _SENT_SPLIT.split(line)
            for i, text in enumerate(_merge_short(frags)):
                n += 1
                units.append({"n": n, "text": text, "page": p["page"], "source": "sentence",
                              "bullet": is_bullet and i == 0})
    return units


def units_by_number(units):
    return {u["n"]: u for u in units}
