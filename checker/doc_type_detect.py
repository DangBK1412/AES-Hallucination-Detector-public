# -*- coding: utf-8 -*-
"""
The doc_type DETECTOR (round 33, task 0b) — only guesses `doc_type` (the actual document type), NEVER guesses
`eval_stream` (the stream used for evaluation — that's a human decision, see eval/corpus_doc_type.json). Signals come
from the config file `eval/doc_type_signals_2026-10-03.json` (generated from the literal text of QĐ 2020), not
hard-coded in the code. The word "PROJECT" on its own is NEVER used as a signal (see the config file's
'explicitly_not_a_signal' entry) — a "graduation project" ('Đồ án tốt nghiệp') IS a thesis under QĐ 2020, not a
course report.

Returns "unclear" (chưa rõ) when no signal matches — NEVER guesses, NEVER forces a match (round 33's requirement:
"unclear" is an acceptable answer).
"""
import json
import re
import unicodedata
from pathlib import Path

import fitz

SIGNALS_PATH = Path(__file__).resolve().parent / "doc_type_signals_2026-10-03.json"
THESIS = "tốt nghiệp"
COURSE_REPORT = "báo cáo môn học"
UNCLEAR = "chưa rõ"


def _load_signals():
    return json.loads(SIGNALS_PATH.read_text(encoding="utf-8"))


def _fold(t):
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).upper().strip()


def _cover_text(pdf_path, pages=(0, 1, 2)):
    doc = fitz.open(str(pdf_path))
    try:
        out = []
        for p in pages:
            if p < len(doc):
                out.append(doc[p].get_text("text"))
        return "\n".join(out)
    finally:
        doc.close()


def detect(pdf_path):
    """-> {'doc_type_guess', 'signals_found': [{'text','matched_as','lang/source'}], 'evidence_lines': [...]}."""
    signals = _load_signals()
    text = _cover_text(pdf_path)
    folded = _fold(text)
    raw_lines = [l.strip() for l in text.split("\n") if l.strip()]

    def find(sig_text):
        f = _fold(sig_text)
        if f in folded:
            line = next((l for l in raw_lines if f in _fold(l)), None)
            return line
        return None

    thesis_hits, course_hits = [], []
    for s in signals["thesis_signals"]:
        line = find(s["text"])
        if line:
            thesis_hits.append({"text": s["text"], "source": s["source"], "matched_line": line})
    for s in signals["course_report_signals"]:
        line = find(s["text"])
        if line:
            course_hits.append({"text": s["text"], "source": s["source"], "matched_line": line})

    if thesis_hits and not course_hits:
        guess = THESIS
    elif course_hits and not thesis_hits:
        guess = COURSE_REPORT
    else:
        guess = UNCLEAR   # matches nothing, OR matches BOTH (a contradiction) -- either way returns "chưa rõ", no guessing
    return {"doc_type_guess": guess, "thesis_signals_found": thesis_hits, "course_report_signals_found": course_hits,
            "note": "" if guess != UNCLEAR else ("không khớp dấu hiệu nào của Mẫu bìa QĐ 2020 lẫn dấu hiệu báo cáo môn học"
                                                   if not thesis_hits and not course_hits else
                                                   "khớp CẢ hai nhóm dấu hiệu — mâu thuẫn, không đoán")}
