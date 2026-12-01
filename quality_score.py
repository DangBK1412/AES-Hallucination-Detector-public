# -*- coding: utf-8 -*-
"""
quality_score.py
-----------------
The AGGREGATE citation quality score -- ADDED next to the VERIFIED/
NEEDS_VERIFICATION/SUSPICIOUS/HALLUCINATED/UNVERIFIABLE labels already in verifier.py,
NOT replacing them, NOT used to re-sort citations anywhere in the UI.

Exactly per the "Citation Quality Score" (the approved design document) with the 4
decisions made:
  - Criterion #3 (Format): Option B -- a structural heuristic, scored by the
    RATIO of matching components, not requiring an absolute match of 1 single big regex
    (avoiding a repeat of the risk met with TITLE_AFTER_YEAR_PATTERN -- 1 regex for the
    "whole shape" is too rigid, easily breaking on valid variants).
  - The aggregate formula: Approach 1 -- a weighted linear sum, RE-DIVIDED by the total
    weight STILL ENABLED (not Approach 2 with a far-deviation penalty) -- NO
    penalty_factor.
  - A criterion with a None value (e.g. semantic_score=None because
    find_context_sentence() found no citation in the body -- see
    bug P) is EXCLUDED ENTIRELY from BOTH the numerator AND the denominator, None is NOT treated as 0.

4 criteria (Wager & Middleton -- keeping "citation accuracy" SEPARATE from
"quotation accuracy", not merged right at the computation stage):
  1. existence    -- reads verify_citation()'s status directly (existing)
  2. completeness -- NEW: the ratio of year/title/doi-or-url/author extracted
  3. format       -- NEW: whether the IEEE/APA structure has the expected "shape"
  4. semantic     -- reads verify_citation()'s semantic_score directly (existing,
                     possibly None if no context_sentence is found)
"""

import json
import os
import re

from citation_extractor import (
    AUTHOR_START_PATTERN,
    TITLE_AFTER_YEAR_PATTERN,
    TITLE_ITALIC_AFTER_AUTHOR_PATTERN,
    TITLE_QUOTED_PATTERN,
    YEAR_LOOSE_PATTERN,
    YEAR_PATTERN,
    _extract_first_author_surname,
)

# 1.0.0: the score weights live in config/default.json (the "score" section), read via checker.config. load_config(path) can
# still read a separate JSON file (tests).
DEFAULT_CONFIG_PATH = None

# Used when the config file is deleted/broken -- must NOT crash the whole
# /scan just because 1 config file is missing, keeping default behavior identical to the
# original file.
_FALLBACK_CONFIG = {
    "criteria": {
        "existence": {"enabled": True, "weight": 0.35},
        "completeness": {"enabled": True, "weight": 0.20},
        "format": {"enabled": True, "weight": 0.15},
        "semantic": {"enabled": True, "weight": 0.30},
    }
}

_CRITERIA_NAMES = ("existence", "completeness", "format", "semantic")


# ---------------------------------------------------------------------------
# 1. Existence -- reads the existing status directly, computes NOTHING new
# ---------------------------------------------------------------------------

# The scale: VERIFIED is the most reliable -> 1.0, decreasing with how "close to
# fabrication" each status is, HALLUCINATED -> 0.0. UNVERIFIABLE (no title
# extracted, no API ever called) is a "cannot be assessed" case, NOT
# "a low score" -- returns None so it's excluded from the aggregate formula (like
# semantic_score=None), not dragging the score down unfairly.
# 3A-2: NOT_FOUND (no matching record found -- NOT evidence of fabrication) = 0.3 by default; adjustable via the
# "existence_scores" key in quality_score_config.json. The 10 cap does NOT apply (the cap is only for HALLUCINATED).
_STATUS_TO_EXISTENCE_SCORE = {
    "VERIFIED": 1.0,
    "NEEDS_VERIFICATION": 0.6,
    "SUSPICIOUS": 0.3,
    "NOT_FOUND": 0.3,
    "HALLUCINATED": 0.0,
    "UNVERIFIABLE": None,
}


def existence_score(verify_result: dict, config: dict = None):
    """Reads verify_citation()'s status directly -> a score 0-1, or None if
    UNVERIFIABLE (cannot be assessed, not a low score). 3A-2: config["existence_scores"] (if present) overrides the score
    of each status (e.g. {"NOT_FOUND": 0.3})."""
    status = verify_result.get("status")
    overrides = (config or {}).get("existence_scores") or {}
    if status in overrides:
        return overrides[status]
    return _STATUS_TO_EXISTENCE_SCORE.get(status)


# ---------------------------------------------------------------------------
# 2. Completeness -- NEW, the ratio of fields extracted
# ---------------------------------------------------------------------------

def completeness_score(citation: dict) -> float:
    """The ratio of the 4 "slots" extracted successfully: year, title, (doi OR url --
    counted as 1 slot, not 2, since both serve 1 purpose, "has a linkable
    identifier"), author (reusing the existing _extract_first_author_surname()
    in citation_extractor.py -- NOT rewriting the author-recognition
    logic).

    NOTE: "title" almost ALWAYS has a value (even via the low-reliability fallback
    -- see citation_extractor.py::_extract_common_fields()), so this
    slot is only 1 of 4, not a strong signal -- criterion #3
    (format) and #1 (existence, via a real title match against the APIs) are where
    a "bad title" is really detected."""
    raw = citation.get("raw") or ""
    slots = [
        bool(citation.get("year")),
        bool((citation.get("title") or "").strip()),
        bool(citation.get("doi") or citation.get("url")),
        _extract_first_author_surname(raw) is not None,
    ]
    return sum(slots) / len(slots)


# ---------------------------------------------------------------------------
# 3. Format compliance -- NEW, Option B: a structural heuristic
# ---------------------------------------------------------------------------
#
# Does NOT use 1 single "whole shape" regex to match the WHOLE citation (like
# TITLE_AFTER_YEAR_PATTERN, which hit over-match/under-match problems many times
# in earlier fixes -- bug G, [61] Maalej...) -- instead, checks
# EACH INDEPENDENT STRUCTURAL COMPONENT and scores by the RATIO matched, exactly in
# the spirit of the chosen "Option B": loose enough NOT to unfairly penalize valid
# variants seen in the real data (e.g. "and" vs "&", comma vs
# semicolon between authors -- see AUTHOR_START_PATTERN/APA_ITEM_SPLIT_PATTERN in
# citation_extractor.py, which were loosened similarly several times).

def _has_author_like_prefix(raw: str, boundary: int) -> bool:
    """Guesses whether the part BEFORE 1 position (e.g. before the title) "looks like" an
    author list -- has a comma OR an "and"/"&" connective (not
    requiring an exact AUTHOR_START_PATTERN match, since a list of SEVERAL
    authors often doesn't match exactly 1 single branch)."""
    prefix = raw[:boundary]
    return "," in prefix or " and " in prefix.lower() or "&" in prefix


def _ieee_format_components(raw: str) -> dict:
    """The 4 expected "shape" components of an IEEE-style citation: "Author,
    "Title," Source, Year." -- does NOT require the exact ORDER,
    only checks whether EACH sign is present."""
    title_m = TITLE_QUOTED_PATTERN.search(raw) or TITLE_ITALIC_AFTER_AUTHOR_PATTERN.match(raw)
    return {
        "quoted_or_italic_title": bool(title_m),
        "author_list_before_title": bool(title_m) and _has_author_like_prefix(raw, title_m.start()),
        "year_present": bool(YEAR_LOOSE_PATTERN.search(raw)),
        "ends_with_period": raw.strip().endswith("."),
    }


def _apa_format_components(raw: str) -> dict:
    """The 4 expected "shape" components of an APA-style citation: "Author,
    X. (Year). Title. Source.": surname+initial at the line start, the year in
    PARENTHESES (APA's own hallmark, unlike IEEE), a passage following the
    year (the title), ending with a period."""
    return {
        "author_surname_initial_start": bool(AUTHOR_START_PATTERN.match(raw.strip())) or _extract_first_author_surname(raw) is not None,
        "parenthetical_year": bool(YEAR_PATTERN.search(raw)),
        "title_after_year": bool(TITLE_AFTER_YEAR_PATTERN.search(raw) or TITLE_QUOTED_PATTERN.search(raw)),
        "ends_with_period": raw.strip().endswith("."),
    }


def format_compliance_score(citation: dict) -> float:
    """Scores by the RATIO of matching components / the total expected components -- taking the
    MAX of the IEEE and APA component sets, NOT relying only on citation
    ["style"] to choose 1 single set.

    REASON (found when verifying on the real data 1706.00933v7.md,
    NOT theory): citation["style"] reflects the EXTRACTION STRATEGY that
    won in the cascade (_parse_ieee()/_parse_apa()/parse_unknown()),
    NOT the content's REAL bibliographic style -- 1 paper with
    a numbered reference list "[1] Author, Y. (2015). Title. Journal,
    vol, pages." (very common: a numbered reference list but EACH ENTRY
    written in APA style) gets caught by _parse_ieee() through the "[n]" marker,
    assigned style="IEEE", EVEN THOUGH the content inside is entirely APA. Rigidly scoring
    "by the assigned style" would score EVERY citation in the whole file
    WRONGLY (only ~25%, matching 1/4 of the IEEE components) even though the REAL format is
    very standard -- verified directly: switching from "switch by style" to
    "take the max of both sets" fixes exactly this (25% -> 75-100% for the same
    citation), while still keeping a high score for a genuinely standard IEEE case
    (see test_format_ieee_clean_scores_high) since the IEEE set is the max there."""
    raw = citation.get("raw") or ""
    ieee_checks = _ieee_format_components(raw)
    apa_checks = _apa_format_components(raw)
    ieee_ratio = sum(ieee_checks.values()) / len(ieee_checks)
    apa_ratio = sum(apa_checks.values()) / len(apa_checks)
    return max(ieee_ratio, apa_ratio)


# ---------------------------------------------------------------------------
# 4. Semantic match -- reads the existing semantic_score directly (bug P)
# ---------------------------------------------------------------------------

def semantic_score(verify_result: dict):
    """Reads verify_citation()'s semantic_score directly -- computed on the REAL
    citing sentence in the body since fix P (no longer a fake title).
    None if there's no abstract to compare, or no context_sentence was found
    in the body (2 DIFFERENT reasons both leading to None -- verify_citation()
    states it in the "explanation", no distinction made here)."""
    return verify_result.get("semantic_score")


# ---------------------------------------------------------------------------
# Config: reads the default file + allows overrides via a dict (the /scan form)
# ---------------------------------------------------------------------------

def load_config(path: str = DEFAULT_CONFIG_PATH) -> dict:
    """Score weights: default from checker.config (the "score" section of config/default.json, overridable in layer 2);
    path -> reads that file. A missing/broken file -> _FALLBACK_CONFIG (NO crashing /scan just because 1 config file is missing)."""
    if path is None:
        from checker import config as _cfg
        return {k: v for k, v in _cfg.get("score").items() if not k.startswith("_")}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return json.loads(json.dumps(_FALLBACK_CONFIG))  # deep copy don gian


def _merge_overrides(criteria: dict, overrides: dict) -> dict:
    """Merges overrides (e.g. from the /scan form) ON TOP of the config's criteria --
    ONLY known criteria keys (existence/completeness/format/semantic)
    are applied, preventing a stray key from accidentally/deliberately injecting unwanted
    fields into the scoring structure."""
    merged = {name: dict(cfg) for name, cfg in criteria.items()}
    if not overrides:
        return merged
    for name in _CRITERIA_NAMES:
        if name in overrides and name in merged:
            merged[name].update(overrides[name])
    return merged


# ---------------------------------------------------------------------------
# Aggregate: a weighted linear sum (Approach 1), re-divided by the total weight
# STILL ENABLED, with None criteria EXCLUDED ENTIRELY from both numerator and denominator.
# ---------------------------------------------------------------------------

def compute_quality_score(citation: dict, verify_result: dict, config: dict = None, overrides: dict = None) -> dict:
    """Returns a dict {"score": int 0-100 or None, "breakdown": {criterion_
    name: {"value": float|None, "enabled": bool, "weight": float}}}.

    score = None only when NO criterion remains that is both enabled=True AND has a
    value != None (e.g. all 4 criteria turned off, or an UNVERIFIABLE citation that
    also has no abstract) -- the template must handle displaying this
    case itself (e.g. "Không đủ dữ liệu để tính điểm"), must NOT show "0"."""
    if config is None:
        config = load_config()
    criteria = _merge_overrides(config.get("criteria", {}), overrides)

    raw_values = {
        "existence": existence_score(verify_result, config),
        "completeness": completeness_score(citation),
        "format": format_compliance_score(citation),
        "semantic": semantic_score(verify_result),
    }

    numerator = 0.0
    denominator = 0.0
    breakdown = {}
    for name in _CRITERIA_NAMES:
        value = raw_values[name]
        crit_cfg = criteria.get(name, {})
        enabled = crit_cfg.get("enabled", True)
        weight = crit_cfg.get("weight", 0.0)
        breakdown[name] = {"value": value, "enabled": enabled, "weight": weight}
        if enabled and value is not None:
            numerator += weight * value
            denominator += weight

    score = round((numerator / denominator) * 100) if denominator > 0 else None

    # FIX bug Q: a NON-EXISTENT source (HALLUCINATED -- no candidate found
    # on CrossRef/arXiv/Google Scholar, or the title
    # doesn't match any candidate closely enough) can still have HIGH completeness/
    # format (the citation is WRITTEN in the right format, it just ISN'T REAL --
    # e.g. a perfectly "standard" citation fabricated for a non-existent source) --
    # real evidence: [5]/[9]/[77]/[91] in 1706.00933v7.md got
    # Quality score=32 (completeness=75, format=50) even though they're fabricated sources. The number
    # 32 is easily misread at a glance by an instructor as "32% likely correct" --
    # CAPPED at most 10 when HALLUCINATED, NO MATTER how high the other 3
    # criteria are -- a "non-existent source" must always be an OVERRIDING signal,
    # not diluted by the other criteria in 1 total number.
    #
    # A similar cap is NOT applied to SUSPICIOUS (deliberately, not an
    # oversight): SUSPICIOUS means the source REALLY EXISTS (the title genuinely matched
    # on a real API), only the CITING SENTENCE doesn't match the abstract semantically
    # -- a fundamentally DIFFERENT error from "fabrication" (exactly the Wager & Middleton framework
    # cited in the design document: this is a "quotation accuracy" error, NOT
    # "citation accuracy"). A 10 cap for SUSPICIOUS would ERASE the very
    # distinction the 4 separate criteria were designed to keep --
    # 1 SUSPICIOUS citation that's well formatted, complete, with the real AUTHOR/YEAR
    # (only misrepresented) shouldn't be treated the same as a completely fabricated source.
    # The existence weight (0.35, giving an existence score of 0.3) ALREADY pulls the
    # SUSPICIOUS score down clearly compared with VERIFIED (36-46 vs 62-88 in the
    # real example) with no extra hard cap needed.
    if verify_result.get("status") == "HALLUCINATED" and score is not None:
        score = min(score, 10)

    return {"score": score, "breakdown": breakdown}
