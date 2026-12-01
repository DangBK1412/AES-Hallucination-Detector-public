# -*- coding: utf-8 -*-
"""
TASK 2 (architecture-redirect diagnostic report 2026-09-23, 9th review round):
a DETERMINISTIC check that replaces the reverse-verification layer (removed --
see eval/pipeline5_reverse_verification_summary_2026-09-23.md, section "WRONG
ON THE PROBLEM FORMULA"). unattributed_quality_claim + opinion_attribution (69%
of total pipeline5 findings) both assert the SAME thing: "this sentence is
missing source attribution". Checking that only requires a citation pattern
in the SENTENCE/PARAGRAPH containing the flagged sentence -- no model, no
retrieval, no entailment needed.

CITATION PATTERN: reuses the EXACT SAME APA pattern already in production
(check_format_tool/check_format/checks_content.py::check_citation_format
`good_pattern`) -- NOT imported directly because that module pulls in
pdf_utils (PDF-parsing dependency not needed here); the regex is copied
verbatim, with a note to sync manually. Added on top: IEEE [n], "and
colleagues" (already in good_pattern), VN legal-document numbering (Decree/
Circular/Law No. X/Year/...-CP|QH|...).

FIX 2026-09-23 (12th review round, TASK 2): the original APA pattern ONLY
matched the PARENTHETICAL form "(Author, Year)" -- it missed the NARRATIVE
form "Author (Year)" AND the multiple-citations-separated-by-semicolons form
"(A, Year1; B, Year2)", BOTH OF WHICH ARE VALID per the exact verbatim example
in the guidelines (section 2.5-2.6, see docs/huong_dan_extracted_text.txt
lines 55-61). Found via the golden fixture file
(eval/golden_fixture_calibration_2026-09-23.md). Rewritten as 2 patterns
(NARRATIVE_CITATION_PATTERN + PARENTHETICAL_CITATION_PATTERN, supporting
multi-citation via ";"), tested against the EXACT 13 verbatim examples from
the guidelines -- see eval/test_apa_citation_pattern.py (100% pass required).
Changed APA_CITATION_PATTERN into a COMBINED regex (parenthetical|narrative)
-- kept the old name for backward compatibility with code that already
imports it. The original copy in check_format_tool has NOT been fixed yet
(sync planned, see eval/changes/2026-09-23_fix-apa-citation-regex.md).

SCOPE (the reviewer asked for BOTH, reporting both numbers):
  - "sentence": only looks at the sentence containing the flagged claim.
  - "paragraph": widens to the whole paragraph (split on \n\n) containing it.

LOCATING a sentence within a section: reuses the word-level logic from
verify_pipeline5_claims.py (normalize + match) but ADDS a step to get the
POSITION (span) in the original text -- verify_pipeline5_claims.py only
returns exact/normalized/not_found, it does NOT return a position, so that
had to be rewritten here.

LIMITATION (stated, not hidden): the sentence-splitter uses a simple regex
(splits at .!? followed by whitespace+uppercase letter/digit) -- it can split
incorrectly at abbreviations (e.g., etc., Fig.) that rarely appear in claim
text. The paragraph-splitter uses \n\n. If a claim cannot be located (~5.7%
per pipeline5_verbatim_location_check_2026-09-23.json), citation presence
cannot be computed for it -- that rate is reported separately, NOT forced
either way.

HOW TO RUN:
    python checker/citation_presence_check.py
"""
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


TARGET_CATEGORIES = {"unattributed_quality_claim", "opinion_attribution"}

# FIX 2026-09-23: NAME accepts all Vietnamese-accented letters (not limited
# to plain a-z/A-Z). CONNECTOR joins authors within 1 citation group
# ("và"/"and"/"&"/"và cộng sự"/"et al."/",") -- "," is placed LAST in the
# alternation list since it's the most generic case, to avoid it wrongly
# swallowing the longer keywords that come before it (alternation order is
# the regex's priority order).
_NAME = r"[A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ'\-]*"
_CONNECTOR = r"(?:và cộng sự|et al\.?|và|and|&|,)"
# \s* (not \s) before CONNECTOR: "Simon, Smith" has no space BEFORE the
# comma (it's attached right after "Simon,"), while "Tran và cộng sự" has
# a space before "và" -- both forms must be accepted.
# Lowercase-linking-word organization names ("Department of Finance and Administration" -- verbatim
# example from the guidelines, line 136): allow "of/for/the/on/in" between 2 capitalized words.
_ORG_LINK = r"(?:\s+(?:of|for|the|on|in)\s+" + _NAME + r")*"
_AUTHORS = _NAME + _ORG_LINK + r"(?:\s*" + _CONNECTOR + r"(?:\s" + _NAME + _ORG_LINK + r")?)*"
_ONE_CITATION_BODY = _AUTHORS + r",\s?\d{4}[a-z]?"

# PARENTHETICAL form: "(Author, Year)", supports MULTIPLE citations separated
# by ";" within the SAME pair of parentheses -- verbatim example from the
# guidelines: "(Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009)".
PARENTHETICAL_CITATION_PATTERN = re.compile(
    r"\(" + _ONE_CITATION_BODY + r"(?:;\s*" + _ONE_CITATION_BODY + r")*\)"
)
# NARRATIVE form: "Author (Year)" -- NO parentheses around the author, only
# the year (Year) at the end. Verbatim example from the guidelines:
# "Tran (2016) cho thay...".
NARRATIVE_CITATION_PATTERN = re.compile(_AUTHORS + r"\s\(\d{4}[a-z]?\)")

# The old name APA_CITATION_PATTERN is KEPT for backward compatibility with
# code that already imports it (has_citation(), other scripts) -- it now
# COMBINES both forms.
APA_CITATION_PATTERN = re.compile(
    "(?:" + PARENTHETICAL_CITATION_PATTERN.pattern + "|" + NARRATIVE_CITATION_PATTERN.pattern + ")"
)
IEEE_CITATION_PATTERN = re.compile(r"\[\d{1,3}\]")
# VN legal-document numbering, e.g. "32/2018/QH14", "15/2020/ND-CP" -- a
# pattern the reviewer asked to add specifically for this check (not in the
# original good_pattern, since good_pattern only targets academic APA).
# FIX 2026-09-23: added \d{0,3} after the document-type code -- "Luat so
# 68/2014/QH13" (verbatim example, guidelines line 73) has a NATIONAL
# ASSEMBLY number in the form "QH13" (letters + digits together); the
# original pattern only allowed letters (A-ZĐ) so it missed this case,
# found via eval/test_apa_citation_pattern.py.
LEGAL_DOC_PATTERN = re.compile(r"\b\d{1,4}/\d{4}/[A-ZĐ]{2,6}\d{0,3}(?:-[A-ZĐ]{2,6})?\b")

CITATION_PATTERNS = [APA_CITATION_PATTERN, IEEE_CITATION_PATTERN, LEGAL_DOC_PATTERN]


def has_citation(text: str) -> bool:
    return any(p.search(text) for p in CITATION_PATTERNS)


def _normalize_word(w: str) -> str:
    w = w.lower()
    w = re.sub(r"<br\s*/?>", "", w)
    w = re.sub(r"\*\*|__", "", w)
    w = re.sub(r"[.,!?;:\"'‘’“”()\[\]]", "", w)
    return w


def locate_claim_span(section_text: str, claim: str):
    """Locates the claim within section_text by matching normalized WORDS
    (case/punctuation insensitive) -- returns the (start, end) character
    offsets in the ORIGINAL TEXT, or None if not found (equivalent to
    verbatim == 'not_found' in verify_pipeline5_claims.py)."""
    words_with_spans = [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", section_text)]
    claim_words = [_normalize_word(w) for w in claim.split()]
    claim_words = [w for w in claim_words if w]
    if not claim_words:
        return None
    norm_words = [_normalize_word(w) for w, _, _ in words_with_spans]
    n = len(claim_words)
    for i in range(len(norm_words) - n + 1):
        if norm_words[i:i + n] == claim_words:
            return words_with_spans[i][1], words_with_spans[i + n - 1][2]
    return None


_SENT_END = re.compile(r'[.!?]+(?=\s+[A-ZÀ-Ỹ"\'0-9]|\s*$)')


def _split_with_spans(text: str, boundary_re=None, sep=None):
    spans = []
    start = 0
    if boundary_re is not None:
        for m in boundary_re.finditer(text):
            end = m.end()
            spans.append((start, end))
            start = end
    else:
        idx = text.find(sep, start)
        while idx != -1:
            spans.append((start, idx + len(sep)))
            start = idx + len(sep)
            idx = text.find(sep, start)
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def find_containing_span(spans, pos):
    for s, e in spans:
        if s <= pos < e:
            return s, e
    return spans[-1] if spans else (0, len(spans))


def check_one_claim(section_text: str, claim: str):
    span = locate_claim_span(section_text, claim)
    if span is None:
        return {"locatable": False, "sentence_has_citation": None, "paragraph_has_citation": None}

    start, _end = span
    sent_spans = _split_with_spans(section_text, boundary_re=_SENT_END)
    para_spans = _split_with_spans(section_text, sep="\n\n")

    s0, s1 = find_containing_span(sent_spans, start)
    p0, p1 = find_containing_span(para_spans, start)

    return {
        "locatable": True,
        "sentence_has_citation": has_citation(section_text[s0:s1]),
        "paragraph_has_citation": has_citation(section_text[p0:p1]),
    }


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    center = p + z * z / (2 * n)
    margin = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return round(max(0.0, (center - margin) / denom), 3), round(min(1.0, (center + margin) / denom), 3)
