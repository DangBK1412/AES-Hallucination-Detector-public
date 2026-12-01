"""Core per-chunk audit calls (full-mode + unsupported-only mode) -- moved
verbatim out of run_pipeline_5.py (pure file-split, no logic changes)."""

import json
import re

from .cache import _cached_llm_call
from .prompts import COMBINED_CLAIM_AUDIT_PROMPT, UNSUPPORTED_ONLY_PROMPT
from .taxonomy import ACTION_BY_TYPE, SEVERITY_BY_TYPE, _normalize_claim_type, _reclassify

# --- Issue 2 (new requirement): detects INTERNAL CONTRADICTION -- the reason says "clear
#     definition / straightforward / factual statement" but the claim_type
#     is a "problem" type -> flagged for review.
_CONTRADICTION_REASON_RE = re.compile(
    r"\b(clear\s+definition|straightforward|factual\s+statement|plain\s+definition|"
    r"standard\s+definition|well[-\s]?defined|is\s+a\s+clear|simply\s+defines|"
    r"just\s+a\s+definition|merely\s+describes|widely\s+accepted\s+fact|"
    r"common\s+knowledge|textbook\s+definition)\b",
    re.I,
)
_CONTRADICTION_TYPES = {
    "overgeneralization", "opinion_attribution", "self_assessment",
    "unattributed_quality_claim",
}
# --- Point 2 (new requirement): action=no_action_needed BUT the reason is
#     critical / says evidence is lacking -> the category is "hiding" a claim
#     that really has a problem -> flagged for review.
_CRITICAL_REASON_RE = re.compile(
    r"\bwithout\s+(support|evidence|specific\s+support|any\s+support|data|proof|"
    r"backing|citation|a\s+source|sources?)\b"
    r"|\blacks?\s+(support|evidence|specific\s+support|specifics|data|proof|"
    r"backing|citation|a\s+source|sources?|supporting\s+\w+)\b"
    r"|\bno\s+(evidence|support|data|proof|citation|source)\b"
    r"|\b(unsupported|not\s+supported)\b"
    r"|\bassumes?\b[^.]*\b(all|every)\s+users?\b"
    r"|\bfor\s+all\s+users\s+without\b"
    r"|\bis\s+subjective\b|\bsubjective\s+(claim|assertion|statement|quality|judge?ment)\b",
    re.I,
)


def _contradiction_flag(claim_type: str, reason: str, suggested_action: str = "") -> str:
    """Issue 2: if the reason describes the claim as 'clear definition / straightforward /
    factual statement' BUT the claim_type is a problem type -> returns a review
    reason; '' if there's no contradiction.

    Point 2 (new requirement): adds 1 pattern -- suggested_action='no_action_
    needed' but the reason describes a claim lacking evidence / subjective
    ('without support', 'assumes ... for all users', 'lacks specific
    support') -> flagged, since the category may be hiding a real problem."""
    reason = reason or ""
    if claim_type in _CONTRADICTION_TYPES and _CONTRADICTION_REASON_RE.search(reason):
        return (f"reason calls it a plain/clear definition but claim_type is "
                f"'{claim_type}' -- inconsistent, re-check")
    if suggested_action == "no_action_needed" and _CRITICAL_REASON_RE.search(reason):
        return ("suggested_action is 'no_action_needed' but the reason describes an "
                "unsupported/subjective claim -- category may be hiding a real issue, re-check")
    return ""


def _extract_json_array_of_objects(raw_text: str) -> list[dict]:
    """Like extract_json_array() (step03_claim_extraction.py) but finds 1
    JSON ARRAY OF OBJECTS instead of an array of strings -- used for
    COMBINED_CLAIM_AUDIT_PROMPT (merging extraction + support-check into 1)."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL)
    cleaned = re.sub(r"```json|```", "", cleaned).strip()
    match = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if not match:
        raise ValueError(f"No JSON array found in LLM response: {raw_text!r}")
    return json.loads(match.group(0))


def _audit_chunk(chunk: dict, llm_call_fn, use_cache: bool = True, stats: dict | None = None) -> list[dict]:
    """1 SINGLE LLM CALL for both extraction + support-check, instead of 1
    extraction + N checks (N = the number of claims found in the chunk). The optimization
    reason: the old way made the model reprocess the SAME excerpt (possibly a few hundred
    words) N+1 times just to ask N separate questions about THE SAME passage -- very
    wasteful, since most of the time is spent on the model "re-reading" the excerpt, not
    on generating a short answer. Merging into 1 cuts the LLM calls from (1 +
    n_claims) down to EXACTLY 1 per chunk -- see the real benchmark (124s ->
    much less) in the saved discussion."""
    prompt = COMBINED_CLAIM_AUDIT_PROMPT.format(
        section_title=chunk["section_title"], excerpt=chunk["text"]
    )
    raw = _cached_llm_call(llm_call_fn, "audit_full", prompt, use_cache, stats,
                           label=chunk["section_title"])
    try:
        items = _extract_json_array_of_objects(raw)
    except (ValueError, json.JSONDecodeError):
        return []
    if not isinstance(items, list):
        return []

    results = []
    for item in items:
        if not isinstance(item, dict) or not str(item.get("claim", "")).strip():
            continue
        results.append({
            "claim": str(item["claim"]).strip(),
            "supported": bool(item.get("supported", True)),
            "reason": str(item.get("reason", "")).strip(),
        })
    return results


def _clamp_confidence(raw) -> float:
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, round(v, 2)))


def _find_unsupported_in_chunk(chunk: dict, llm_call_fn, use_cache: bool = True,
                               stats: dict | None = None) -> list[dict]:
    """SHORT mode (--unsupported-only): asks the LLM to find claims lacking
    evidence + assign a claim_type (1 of 5) + a confidence. severity and
    suggested_action are NOT decided by the LLM -- derived by Python rules from
    claim_type (SEVERITY_BY_TYPE / ACTION_BY_TYPE). The system-spec pre-filter
    (_design_spec_exclusion) runs in run_pipeline5_collect() after
    collecting, not here."""
    prompt = UNSUPPORTED_ONLY_PROMPT.format(
        section_title=chunk["section_title"], excerpt=chunk["text"]
    )
    raw = _cached_llm_call(llm_call_fn, "classify", prompt, use_cache, stats,
                           label=chunk["section_title"])
    try:
        items = _extract_json_array_of_objects(raw)
    except (ValueError, json.JSONDecodeError):
        return []
    if not isinstance(items, list):
        return []

    section_title = chunk["section_title"]
    results = []
    for item in items:
        if not isinstance(item, dict) or not str(item.get("claim", "")).strip():
            continue
        claim = str(item["claim"]).strip()
        reason = str(item.get("reason", "")).strip()
        # Issue 2 & Issue 3: normalization + a rule-based recheck (missed superlatives,
        # "additional/numerous/can" wrongly matched as overgeneralization, system
        # schema descriptions...).
        claim_type = _reclassify(claim, _normalize_claim_type(str(item.get("claim_type", ""))), section_title)
        review_reason = _contradiction_flag(claim_type, reason, ACTION_BY_TYPE[claim_type])  # Issue 2 + Point 2
        results.append({
            "claim": claim,
            "claim_type": claim_type,
            "severity": SEVERITY_BY_TYPE[claim_type],           # rule Python
            "suggested_action": ACTION_BY_TYPE[claim_type],      # rule Python
            "confidence": _clamp_confidence(item.get("confidence")),
            "confidence_note": str(item.get("confidence_note", "")).strip(),  # Issue 5
            "review_flag": bool(review_reason),
            "review_reason": review_reason,
            "reason": reason,
            # claim_vi/reason_vi: the model returns them in the SAME audit call
            # (no extra call) -- falls back to the English version if missing.
            "claim_vi": str(item.get("claim_vi", "")).strip() or claim,
            "reason_vi": str(item.get("reason_vi", "")).strip() or reason,
        })
    return results
