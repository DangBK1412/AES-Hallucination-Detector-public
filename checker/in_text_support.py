# -*- coding: utf-8 -*-
"""3F round 2b: how close each matched citing sentence is in meaning to the cited source's abstract — DISPLAY ONLY.

The same model and computation as the semantic part c(r) of the score (text_similarity.TextSimilarityChecker.
semantic_match: SBERT cosine between the sentence and EACH abstract sentence, the maximum), so no new model and no
external service. It measures RELATEDNESS to the abstract (or the title), never whether the sentence states the source
correctly: there is no full text. c(r), S(r), S̄ and the verdicts are computed as before and never read this.

Compared only when the right document was found:
  - VERIFIED: compared;
  - SUSPICIOUS / NEEDS_VERIFICATION: compared, with `record_may_differ` (the record may be another document);
  - HALLUCINATED / NOT_FOUND / UNVERIFIABLE (and a citation matched through the list text with no entry): not compared
    (e.g. the record found for a fabricated entry is another paper — comparing with it means nothing).

    support_for(...) / annotate(in_text_citations, results) -> fills in_text.citations[i]["support"]:
    {score 0..100 | None, level "high"|"medium"|"low"|None, basis "abstract"|"snippet"|"title"|"none", best_span, compared,
     reason_not_compared, record_may_differ, multi_source, sentence_clean}
The levels come from the display settings `ui.in_text_support` of config/default.json (NOT part of config_hash), set
from a calibration on dev2 (docs/changes/2026-11-28_in_text_round2.md, «Round 2b»).
"""
import json
import re

COMPARED_STATUSES = {"VERIFIED": False, "SUSPICIOUS": True, "NEEDS_VERIFICATION": True}   # -> record_may_differ
LINK_KINDS = ("matched", "matched_raw")
SCHOLAR = "Google Scholar"          # its «abstract» is the short snippet of the results page (verifier.search_google_scholar)
CALIBRATION_PATH = __import__("pathlib").Path(__file__).resolve().parent.parent / "config" / "in_text_support_calibration.json"
# citation markers left in a sentence after removing the recognized ones: [3], [3-5], [1, 4]; (…, 2015), (2015a)
_NUMERIC = re.compile(r"\[\s*\d{1,3}(?:\s*[-–,]\s*\d{1,3})*\s*\]")
_AUTHOR_YEAR = re.compile(r"\((?=[^()]*\b(?:1[6-9]|20)\d{2}[a-z]?\b)[^()]{0,200}\)")
_checker = [None]


def clean_sentence(sentence, markers=()):
    """The citing sentence without its citation markers: the markers recognized in it (`markers`, as written), then any
    left «[n]» / «(…, Year)»; spaces before punctuation tidied."""
    s = sentence or ""
    for m in sorted({m for m in markers if m}, key=len, reverse=True):
        s = s.replace(m, " ")
    s = _NUMERIC.sub(" ", s)
    s = _AUTHOR_YEAR.sub(" ", s)
    s = re.sub(r"\(\s*[;,]?\s*\)", " ", s)
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = re.sub(r"([,;])\s*([.!?])", r"\2", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def settings():
    """The display thresholds (config ui.in_text_support): {"show_levels", "low_below", "high_from"}."""
    from checker import config as _cfg
    try:
        return {k: _cfg.get(f"ui.in_text_support.{k}") for k in ("show_levels", "low_below", "high_from")}
    except Exception:
        return {"show_levels": False, "low_below": None, "high_from": None}


def reference():
    """1.2.0: the calibration figures shown under the closeness bar (config/in_text_support_calibration.json, written by
    the calibration script — never typed by hand): {"swapped_median", "true_median", "papers", ...}; None if missing."""
    try:
        return json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def level_of(score, basis, cfg):
    """high / medium / low from the calibrated thresholds; None when the levels are off, not calibrated, or the basis
    is not the abstract (the calibration used abstracts only)."""
    if score is None or basis != "abstract" or not cfg.get("show_levels"):
        return None
    low, high = cfg.get("low_below"), cfg.get("high_from")
    if low is None or high is None:
        return None
    return "high" if score >= high else ("low" if score < low else "medium")


def similarity(sentence, text, sim=None):
    """-> (score 0..100, the closest sentence of `text`) with TextSimilarityChecker.semantic_match (c(r)'s function)."""
    if sim is None:
        if _checker[0] is None:
            from text_similarity import TextSimilarityChecker
            _checker[0] = TextSimilarityChecker()
        sim = _checker[0]
    r = sim.semantic_match(sentence, text)
    return max(0, round(float(r.score) * 100)), (getattr(r, "best_sentence", None) or re.sub(r"\s+", " ", text).strip())


def support_for(sentence_clean, status, abstract, title, *, has_entry=True, multi_source=False, sim=None, cfg=None,
                source=None):
    """`source` = the record's source: «Google Scholar» -> the text compared is a short snippet, basis «snippet»."""
    cfg = settings() if cfg is None else cfg
    out = {"score": None, "level": None, "basis": "none", "best_span": None, "compared": False,
           "reason_not_compared": None, "record_may_differ": False, "multi_source": bool(multi_source),
           "sentence_clean": sentence_clean}
    if not has_entry or status not in COMPARED_STATUSES:
        out["reason_not_compared"] = "no_document"
        return out
    out["record_may_differ"] = COMPARED_STATUSES[status]
    text, basis = ((abstract, "snippet" if source == SCHOLAR else "abstract") if (abstract or "").strip() else
                   (title, "title") if (title or "").strip() else (None, "none"))
    out["basis"] = basis
    if text is None or not (sentence_clean or "").strip():
        out["reason_not_compared"] = "no_data"
        return out
    score, span = similarity(sentence_clean, text, sim)
    out.update(score=score, best_span=span, compared=True, level=level_of(score, basis, cfg))
    return out


def annotate(in_text_citations, results, sim=None):
    """Fills `support` on every in-text citation: a dict for matched / matched_raw, None for the others. `results` = the
    verified entries (citation_results' results, the same order as citations[]: status, best_match, record_abstract)."""
    cfg = settings()
    by_sentence = {}
    for c in in_text_citations:
        by_sentence.setdefault(c.get("sentence") or "", []).append(c)
    done = {}
    for c in in_text_citations:
        if c.get("kind") not in LINK_KINDS or not c.get("sentence"):
            c["support"] = None
            continue
        same = by_sentence[c["sentence"]]
        sentence_clean = clean_sentence(c["sentence"], [x.get("text") for x in same])
        multi = len({(x.get("entry_index"), x.get("item")) for x in same}) > 1
        ei = c.get("entry_index")
        key = (sentence_clean, ei)
        if key not in done:
            r = results[ei] if ei is not None and 0 <= ei < len(results or []) else None
            bm = (r or {}).get("best_match") or {}
            done[key] = support_for(sentence_clean, (r or {}).get("status"), (r or {}).get("record_abstract"), bm.get("title"),
                                    source=bm.get("source"),
                                    has_entry=r is not None, multi_source=multi, sim=sim, cfg=cfg)
        c["support"] = dict(done[key], multi_source=multi)
    return in_text_citations
