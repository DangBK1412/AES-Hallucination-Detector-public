# -*- coding: utf-8 -*-
"""
DETERMINISTIC unit filtering before sending to the LLM (round "2A-2c", task 2) — only keeps units with NORMATIVE LANGUAGE ("phải",
"cần", "không được", "bắt buộc", "tối thiểu", "tối đa", "must", "should", "required", "at least"...) or containing a REQUIRED
VALUE (a number with a unit of measure: cm, pt, trang, cấp, tab, dòng...). The keywords live in
`eval/rubric_unit_filter_keywords_2026-10-06.json` (edit the file, not the code). Filtered units are NOT LOST — returned
separately so the review screen shows them in the "sentences the system considers to carry no requirement" section and the
reviewer can ADD THEM BACK (see rubric_web.py:/rubric/<job>/reclassify_unit).
"""
import json
import re
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "rubric_unit_filter_keywords_2026-10-06.json"


def _load_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _fold(t):
    return re.sub(r"\s+", " ", t).strip().lower()


_HEADING_LIKE = re.compile(r"^[A-ZÀ-Ỹ0-9/ .,–\-]{3,40}$")  # ALL CAPS, short -- a section heading (e.g. "DANH MỤC BẢNG")


def is_normative(text, config=None):
    """-> True if the unit MAY carry a formatting requirement (matches a normative keyword, has a number+unit, OR is a short
    all-caps section heading — sections like 'DANH MỤC BẢNG'/'APPENDIX' are an IMPLICIT REQUIREMENT through having to appear in
    the outline, not via a normative verb; measured to be the main cause of the remaining wrong filtering — see the changes file)."""
    config = config or _load_config()
    text = text.strip()
    folded = _fold(text)
    for kw in config["normative_keywords_vi"] + config["normative_keywords_en"]:
        if _fold(kw) in folded:
            return True
    if re.search(config["value_unit_pattern"], text, re.I):
        return True
    if len(text) <= 40 and _HEADING_LIKE.match(text):
        return True
    return False


def _is_criteria_heading(text, config):
    """A unit opening a CRITERIA LIST: contains a keyword like 'criteria/tiêu chí/evaluation/đánh giá' AND ends with ':'
    or is a short heading line (<= 8 words, no sentence-ending punctuation)."""
    t = text.strip()
    folded = _fold(t)
    if not any(_fold(k) in folded for k in config.get("criteria_heading_keywords", [])):
        return False
    return t.endswith(":") or (len(t.split()) <= 8 and not re.search(r"[.;!?]$", t))


def filter_units(units, config=None):
    """-> (kept, filtered_out) -- 'kept' is sent to the LLM, 'filtered_out' is KEPT INTACT (not lost), shown separately for the
    reviewer to see + add back. 2C-3: adds a NOUN-PHRASE CRITERION signal -- short bulleted units right under a heading like
    'criteria/tiêu chí/evaluation/đánh giá' are kept (recording `keep_reason`) even without normative language."""
    config = config or _load_config()
    max_words = config.get("criteria_item_max_words", 15)
    kept, filtered_out = [], []
    in_list = False
    for u in units:
        text = u["text"]
        if in_list and u.get("bullet") and len(text.split()) <= max_words:
            kept.append(dict(u, keep_reason="gạch đầu dòng ngắn dưới tiêu đề danh sách tiêu chí"))
            continue
        in_list = False
        if _is_criteria_heading(text, config):
            in_list = True
        (kept if is_normative(text, config) else filtered_out).append(u)
    return kept, filtered_out
