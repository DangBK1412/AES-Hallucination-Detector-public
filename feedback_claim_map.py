# -*- coding: utf-8 -*-
"""
REVERSE-map claims -> sentences of the auto-generated feedback (the "AI-generated feedback -- not yet verified" section on /report).

Claim decomposition (step03_claim_extraction.decompose_claims) produces claims FROM the feedback text but REWORDS them using a
template ("The excerpt covers a load balancer"), so they don't match the original substring. Approach: keyword matching -- for
each claim, take the content words (strip template words like "excerpt/covers/describes..." and stopwords), compute the fraction
of the claim's keywords present in each sentence; assign the claim to the sentence with the highest fraction if it's >= THRESHOLD.
No model, no LLM call.

Claims that can't be mapped (fraction < threshold -- e.g. a contrasting claim like "focuses only on schema validation" added by
the decomposition step but not present in the feedback) are returned separately in `unmapped` -- they are NOT force-mapped.
"""
import re

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_LEAD_NUM = re.compile(r"^\s*\d+[.)]\s*")
_TOKEN = re.compile(r"[\w']+", re.UNICODE)
# template words inserted by claim decomposition + stopwords (carry no content)
_STOP = {
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "at", "for", "with", "by", "is", "are", "be", "as", "it", "its", "that", "this",
    "how", "which", "does", "do", "not", "no", "only", "any", "such", "than", "from", "into", "e", "g", "eg", "ie",
    "excerpt", "covers", "cover", "describes", "describe", "states", "state", "mentions", "mention", "specifies", "specify", "includes", "include",
    "acknowledges", "acknowledge", "focuses", "text", "essay", "student", "should", "explicitly",
    "của", "và", "là", "có", "các", "một", "những", "cho", "được", "trong", "bài",
}
MAP_THRESHOLD = 0.7   # fraction of a claim's keywords that must be present in the sentence (project-chosen; measured on 96 saved feedback items: 0.6->7.3% claims unmapped, 0.7->10.6%; at 0.6 manual review found a misassigned case at 0.67)


def _stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _tokens(text):
    return {_stem(w) for w in (t.lower() for t in _TOKEN.findall(text)) if w not in _STOP and len(w) > 1}


def split_sentences(feedback):
    out = []
    for part in _SENT_SPLIT.split(feedback or ""):
        part = _LEAD_NUM.sub("", part).strip()
        if part:
            out.append(part)
    return out


def map_claims_to_feedback(feedback, minicheck, threshold=MAP_THRESHOLD):
    """Returns {"sentences": [{"text", "claims": [minicheck_item...]}], "unmapped": [minicheck_item...]}.
    minicheck: a list of dicts with a 'claim' key (other keys kept as is)."""
    sents = split_sentences(feedback)
    stoks = [_tokens(s) for s in sents]
    view = {"sentences": [{"text": s, "claims": []} for s in sents], "unmapped": []}
    for m in minicheck or []:
        ct = _tokens(m.get("claim", ""))
        best, best_i = 0.0, None
        if ct:
            for i, st in enumerate(stoks):
                r = len(ct & st) / len(ct)
                if r > best:
                    best, best_i = r, i
        if best_i is not None and best >= threshold:
            view["sentences"][best_i]["claims"].append({**m, "match": round(best, 2)})
        else:
            view["unmapped"].append({**m, "match": round(best, 2)})
    return view
