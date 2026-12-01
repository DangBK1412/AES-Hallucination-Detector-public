"""Step 2 -- factual_error check (product-feature mis-attribution) -- moved
verbatim out of run_pipeline_5.py (pure file-split, no logic changes)."""

import json
import re

from .audit_core import _clamp_confidence, _extract_json_array_of_objects
from .cache import _cached_llm_call
from .prompts import FACTUAL_ERROR_PROMPT
from .taxonomy import ACTION_BY_TYPE, SEVERITY_BY_TYPE

# ARCHITECTURE / DESIGN PATTERN / PARADIGM names -- NOT products. If either of
# the 2 sides of the "swap" matches this list -> NOT a product-feature mis-attribution
# (option (b) as decided): that finding is dropped (a safety net outside the prompt).
_ARCH_PATTERN_RE = re.compile(
    r"\b(event[-\s]?sourcing|event[-\s]?driven(\s+(architecture|microservices?|"
    r"design|system|approach))?|cqrs|\bmvc\b|\bmvvm\b|\bmvp\b|micro[-\s]?services?|"
    r"monolith(ic)?|\bsoa\b|service[-\s]oriented|\brest(ful)?\b|\brpc\b|graphql\b|"
    r"pub[-\s]?sub|publish[-\s]?subscribe|message[-\s]?(queue|passing|broker)|"
    r"three[-\s]?tier|n[-\s]?tier|client[-\s]?server|serverless|"
    r"hexagonal|clean\s+architecture|onion\s+architecture|layered\s+architecture|"
    r"domain[-\s]?driven(\s+design)?|\bddd\b|saga\s+pattern|circuit\s+breaker|"
    r"reactive\s+programming|functional\s+programming|oop\b|object[-\s]?oriented)\b",
    re.I,
)


_FACTUAL_NULLISH = {"", "?", "none", "n/a", "na", "nothing", "unknown", "unclear",
                    "no other", "no misattribution", "itself", "same", "nonespecified"}

# A COMPARISON sentence "A has X, B lacks it / is worse" -- credits NO product with
# a feature it doesn't have -> not a mis-attribution. A safety net outside the
# prompt for the general pattern (this document is full of MERN/MEAN,
# MERN/Full-Stack, React/Angular... comparisons). Only dropped when BOTH signals are present: a "lacking"
# phrase + a CONTRAST connective -- so as not to wrongly swallow a misattribution
# that happens to be phrased negatively.
_COMPARATIVE_SHORTFALL_RE = re.compile(
    r"\b(falls?\s+short|lags?\s+behind|is\s+(?:less|worse|weaker|inferior)\b|"
    r"lacks?\b|do(?:es)?(?:\s+not|n't)\s+(?:have|offer|provide|support|include|match)\b|"
    r"cannot\s+match|not\s+as\s+\w+\s+as\b|no\s+(?:built[-\s]?in|native)\s+support)\b",
    re.I,
)
_COMPARE_CONTRAST_RE = re.compile(
    r"\b(however|whereas|while|unlike|in\s+contrast|compared\s+(?:to|with)|"
    r"on\s+the\s+other\s+hand|by\s+comparison|\bthan\b)\b",
    re.I,
)


def _factual_claim_is_comparison(claim: str) -> bool:
    c = claim or ""
    return bool(_COMPARATIVE_SHORTFALL_RE.search(c) and _COMPARE_CONTRAST_RE.search(c))


def _factual_norm_tech(s: str) -> str:
    """Normalizes technology names for comparison: drops non-alphanumeric characters, drops
    a 'js' suffix. 'React' / 'React.js' / 'ReactJS' -> 'react'."""
    t = re.sub(r"[^a-z0-9]", "", (s or "").lower())
    return t[:-2] if t.endswith("js") and len(t) > 2 else t


def _factual_finding_in_scope(attributed_to: str, actually_belongs_to: str) -> bool:
    """option (b): BOTH sides must be specific, DIFFERENT product names --
    the finding is skipped if:
      - 1 side is empty / null-ish ('None', 'N/A', 'itself'...),
      - the two sides are the SAME technology after normalization (e.g. 'React' vs 'React.js'
        -- the model contradicting itself, not a mis-attribution),
      - 1 side is an ARCHITECTURE / DESIGN PATTERN name (_ARCH_PATTERN_RE)."""
    a, b = (attributed_to or "").strip(), (actually_belongs_to or "").strip()
    if a.lower() in _FACTUAL_NULLISH or b.lower() in _FACTUAL_NULLISH:
        return False
    na, nb = _factual_norm_tech(a), _factual_norm_tech(b)
    if not na or not nb or na == nb:
        return False
    if _ARCH_PATTERN_RE.search(a) or _ARCH_PATTERN_RE.search(b):
        return False
    return True


def _check_factual_errors_in_chunk(chunk: dict, llm_call_fn, use_cache: bool = True,
                                   stats: dict | None = None) -> list[dict]:
    """1 separate LLM call: finds sentences misattributing technology features. Returns
    dicts of THE SAME SHAPE as _find_unsupported_in_chunk (to merge straight into
    the kept/severity/funnel flow). claim_type is always 'factual_error'."""
    prompt = FACTUAL_ERROR_PROMPT.format(
        section_title=chunk["section_title"], excerpt=chunk["text"]
    )
    raw = _cached_llm_call(llm_call_fn, "factual_error", prompt, use_cache, stats,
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
        claim = str(item["claim"]).strip()
        att = str(item.get("attributed_to", "")).strip() or "?"
        real = str(item.get("actually_belongs_to", "")).strip() or "?"
        # option (b): drops the finding if 1 side is an architecture/design-pattern name
        # (e.g. "event sourcing" vs "event-driven architecture") -- not a
        # product-feature mis-attribution.
        if not _factual_finding_in_scope(att, real):
            continue
        # option (i): drops correct COMPARISON sentences ("A has X, B lacks X") -- that's not
        # a misattribution, just a comparison. A general pattern, no special patch.
        if _factual_claim_is_comparison(claim):
            continue
        why = str(item.get("why", "")).strip()
        why_vi = str(item.get("why_vi", "")).strip() or why
        results.append({
            "claim": claim,
            "claim_type": "factual_error",
            "severity": SEVERITY_BY_TYPE["factual_error"],       # 'high'
            "suggested_action": ACTION_BY_TYPE["factual_error"],  # 'fix_content'
            "confidence": _clamp_confidence(item.get("confidence")),
            "confidence_note": f"{att} != {real}",
            "review_flag": False,
            "review_reason": "",
            "reason": (f"Đặc điểm này thực chất là của {real}, không phải {att}. {why}").strip()
                      if why else f"Gán nhầm đặc điểm của {real} cho {att}.",
            "reason_vi": (f"Đặc điểm này thực chất là của {real}, không phải {att}. {why_vi}").strip()
                         if why_vi else f"Gán nhầm đặc điểm của {real} cho {att}.",
            "claim_vi": claim,   # keeps the original sentence (usually technical terms)
        })
    return results
