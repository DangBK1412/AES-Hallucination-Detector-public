"""Step 3 -- contradicted_by_evidence check (cross-section contradiction
pass) -- moved verbatim out of run_pipeline_5.py (pure file-split, no logic
changes)."""

import json
import re
from concurrent.futures import ThreadPoolExecutor

from .audit_core import _clamp_confidence
from .cache import _cached_llm_call
from .prompts import CONTRADICTION_PROMPT
from .taxonomy import _OWN_PROJECT_SECTION_RE

_CONTRA_CANDIDATE_TYPES = {"self_assessment", "overgeneralization", "unattributed_quality_claim"}
_CONTRA_FLAG_VERDICTS = {"contradicted", "overreach"}
_CONTRA_QUANT_IN_WHY_RE = re.compile(r"\d|%|\b[A-F]\s*grade\b|\bgrade\b|\brating\b", re.I)

# (b) excludes sentences of an OBJECTIVE / INTENTION nature (not results)
_CONTRA_AIM_FRAMING_RE = re.compile(
    r"\b((main\s+)?(objective|goal|aim|purpose)\s+(is|was)\s+to|"
    r"we\s+aim(ed)?\s+to|this\s+(project|thesis|system|app\w*)\s+aims?\s+to|"
    r"intended\s+to|in\s+order\s+to\s+achieve|the\s+target\s+is)\b", re.I)
_CONTRA_AIM_SECTION_RE = re.compile(r"\b(aim\s+and\s+objective|\bobjectives?\b)\b", re.I)

# (a) DOMAIN-MATCH: a metric can only contradict a claim in the SAME domain
_CONTRA_CLAIM_DOMAIN_PATTERNS = [
    ("security", re.compile(
        r"\b(secur\w+|confidential\w*|privacy|private\s+data|encrypt\w+|protected|"
        r"data\s+protection|authenticat\w+|authoriz\w+|gdpr|not\s+leak)\b", re.I)),
    ("reliability", re.compile(
        r"\b(reliab\w+|stable|stability|bug[-\s]?free|defect[-\s]?free|"
        r"thoroughly\s+tested|fully\s+tested|well[-\s]?tested|error[-\s]?free|robust|"
        r"works?\s+(correctly|as\s+expected|flawlessly)|no\s+(bugs|errors|defects|issues))\b", re.I)),
    ("maintainability", re.compile(
        r"\b(maintainab\w+|clean\s+code|clean\s+and|well[-\s]?structured|readable|"
        r"modular|easy\s+to\s+(maintain|extend|modify)|well[-\s]?organized|"
        r"low\s+technical\s+debt)\b", re.I)),
    ("performance", re.compile(
        r"\b(performan\w+|scalab\w+|responsive|low\s+latency|fast\b|"
        r"handles?\s+(load|traffic|concurrency|concurrent)|high[-\s]?throughput|efficient\b)\b", re.I)),
    ("usability", re.compile(
        r"\b(user[-\s]?friendly|easy\s+to\s+use|ease\s+of\s+use|intuitive|"
        r"simple\s+to\s+(use|understand)|attractive|engaging|appealing|"
        r"logical\s+and\s+transparent|user\s+experience|pleasant|enjoyable)\b", re.I)),
]
_CONTRA_METRIC_DOMAIN_PATTERNS = [
    ("security", re.compile(
        r"\b(security\s+hotspots?|hotspots?|vulnerabilit\w+|security\s+review|"
        r"penetration\s+test|xss|sql\s+injection|csrf|owasp)\b", re.I)),
    ("reliability", re.compile(
        r"\b(bugs?|defects?|reliabilit\w+|crash\w*|[c-f]\s*grade|major\s+bug|"
        r"blocker|regression|faults?)\b", re.I)),
    ("maintainability", re.compile(
        r"\b(code\s+smells?|smells?|duplicat\w+|maintainabilit\w+|technical\s+debt|"
        r"cyclomatic|code\s+complexity)\b", re.I)),
    ("performance", re.compile(
        r"\b(latenc\w+|throughput|response\s+time|requests?\s+per\s+second|\brps\b|"
        r"load\s+test\w*|p9[59]|memory\s+usage|cpu\s+usage)\b", re.I)),
    ("test-coverage", re.compile(
        r"\b(coverage|tests?\s+(passed|failed|written|executed)|test\s+cases?|unit\s+tests?)\b", re.I)),
]
_CONTRA_DOMAIN_ALLOW = {
    "security": {"security", "reliability"},
    "reliability": {"reliability", "test-coverage"},
    "maintainability": {"maintainability"},
    "performance": {"performance"},
    "usability": {"usability"},   # no usability metric -> effectively = {}
}
_CONTRA_EVIDENCE_SECTION_RE = re.compile(
    r"test|implementation|code quality|challenges? and solutions?|deployment|security", re.I)
_CONTRA_METRIC_NOUN_RE = re.compile(
    r"\b(bugs?|code\s+smells?|smells?|hotspots?|vulnerabilit\w*|coverage|duplicat\w*|"
    r"grade|rating|defects?|errors?|failures?|incidents?|latency|downtime|response\s+time)\b", re.I)


def _contra_norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def _contra_domains(text: str, patterns) -> set:
    return {name for name, rx in patterns if rx.search(text or "")}


def _contra_domain_match_ok(claim: str, evidence_quote: str) -> bool:
    """(a): True if evidence_quote belongs to a metric domain ALLOWED to
    contradict the claim. A claim with no clear technical domain -> False."""
    cds = _contra_domains(claim, _CONTRA_CLAIM_DOMAIN_PATTERNS)
    if not cds:
        return False
    allowed = set().union(*(_CONTRA_DOMAIN_ALLOW.get(d, set()) for d in cds))
    return bool(_contra_domains(evidence_quote, _CONTRA_METRIC_DOMAIN_PATTERNS) & allowed)


def _contra_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text or "")
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 20]


def _contra_load_evidence(sections: list[dict]) -> list[str]:
    ev = []
    for s in sections:
        if s.get("section_type") != "content":
            continue
        if not _CONTRA_EVIDENCE_SECTION_RE.search(s.get("title", "")):
            continue
        for sent in _contra_sentences(s.get("full_text") or s.get("text") or ""):
            if _CONTRA_METRIC_NOUN_RE.search(sent) and re.search(r"\d|%|\b[A-F]\s+grade\b", sent):
                ev.append(sent)
    seen = set()
    return [e for e in ev if not (e.lower() in seen or seen.add(e.lower()))]


# A 2ND CANDIDATE SOURCE (fixing the classifier's nondeterminism): DIRECTLY scans
# the text of the team's "results / summary" sections for sentences WITH a technical DOMAIN
# keyword (security/reliability/maintainability/performance/usability).
# Independent of whether the classifier caught that sentence -> the flagship
# (§6.1 "information is confidential") always gets into the candidate pool.
_CONTRA_SELF_SECTION_RE = re.compile(
    r"\b(significance|final\s+product|conclusion)\b", re.I)
_CONTRA_SELF_SECTION_EXCLUDE_RE = re.compile(
    r"\b(practical\s+significance|aim\s+and\s+objective|\bobjectives?\b|literature|"
    r"related\s+work|background)\b", re.I)


def _contra_scan_section_claims(sections: list[dict]) -> list[dict]:
    out = []
    for s in sections:
        if s.get("section_type") != "content":
            continue
        title = s.get("title", "")
        if not _CONTRA_SELF_SECTION_RE.search(title):
            continue
        if _CONTRA_SELF_SECTION_EXCLUDE_RE.search(title):
            continue
        for sent in _contra_sentences(s.get("full_text") or s.get("text") or ""):
            if _CONTRA_AIM_FRAMING_RE.search(sent):
                continue
            if not _contra_domains(sent, _CONTRA_CLAIM_DOMAIN_PATTERNS):
                continue
            out.append({"claim": sent, "claim_type": "_contra_domain_scan",
                        "section_title": title, "claim_vi": sent})
    return out


_CONTRA_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?%?")


def _contra_why_number_mismatch(why: str, evidence_quote: str) -> str:
    """An extra guardrail: EVERY number in `why` must be in the verified
    evidence_quote. Skips years (1900-2100) and small counts (<=2, e.g. 'at least one
    major bug'). Returns a description string on a MISMATCH (to set review_flag), '' if OK.
    Reason: in run 3 the model made up '23' while evidence_quote said '33'."""
    def _norm(n):
        return n.strip(".,").replace(",", "")
    ev_nums = {_norm(n) for n in _CONTRA_NUM_RE.findall(evidence_quote or "")}
    bad = []
    for raw in _CONTRA_NUM_RE.findall(why or ""):
        n = _norm(raw)
        if n in ev_nums:
            continue
        try:
            v = float(n.rstrip("%"))
        except ValueError:
            continue
        if 1900 <= v <= 2100:            # nam
            continue
        if v <= 2 and "%" not in raw:    # so dem nho ("one/two ...")
            continue
        bad.append(raw)
    if bad:
        return (f"con số {', '.join(bad)} trong phần giải thích KHÔNG khớp số liệu "
                f"trong evidence ({', '.join(sorted(ev_nums)) or 'không có'}) -- rà lại")
    return ""


def _extract_json_object(raw: str) -> dict:
    cleaned = re.sub(r"```json|```", "", raw or "").strip()
    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not m:
        return {}
    try:
        o = json.loads(m.group(0))
        return o if isinstance(o, dict) else {}
    except json.JSONDecodeError:
        return {}


def _check_contradictions(kept: list[dict], sections: list[dict], llm_call_fn,
                          max_workers: int = 1, use_cache: bool = True,
                          stats: dict | None = None) -> list[dict]:
    """1 cross-section pass AFTER the main audit. Returns new claim dicts
    (claim_type='contradicted_by_evidence') to merge into kept.

    Cache: the key hashes the FULLY RENDERED PROMPT = claim + the WHOLE evidence_
    block, so it's a cache per (candidate claim, evidence-sentence-list) PAIR
    exactly as required -- not per individual chunk."""
    evidence = _contra_load_evidence(sections)
    if not evidence:
        return []
    # Nguon 1: claim da PHAN LOAI boi audit chinh.
    cands = [c for c in kept
             if c.get("claim_type") in _CONTRA_CANDIDATE_TYPES
             and _OWN_PROJECT_SECTION_RE.search(c.get("section_title", ""))
             and not _CONTRA_AIM_SECTION_RE.search(c.get("section_title", ""))
             and not _CONTRA_AIM_FRAMING_RE.search(c.get("claim", ""))]
    n_from_classifier = len(cands)
    # Source 2: directly scans the results sections' text by domain keyword --
    # deduped against source 1 (normalized, nested both ways).
    seen = [_contra_norm(c["claim"]) for c in cands]
    n_scan_added = 0
    for sc in _contra_scan_section_claims(sections):
        ns = _contra_norm(sc["claim"])
        if any(ns in s or s in ns for s in seen):
            continue
        seen.append(ns)
        cands.append(sc)
        n_scan_added += 1
    if not cands:
        return []
    ev_block = "\n".join(f"  {i+1}. {e}" for i, e in enumerate(evidence))

    def _one(c: dict):
        prompt = CONTRADICTION_PROMPT.format(
            claim_section=c["section_title"], claim=c["claim"], evidence_block=ev_block)
        try:
            raw = _cached_llm_call(llm_call_fn, "contradiction", prompt, use_cache, stats,
                                   label=c["section_title"])
            obj = _extract_json_object(raw)
        except Exception:
            return None
        verdict = str(obj.get("verdict", "")).strip().lower()
        if verdict not in _CONTRA_FLAG_VERDICTS:
            return None
        quote = str(obj.get("evidence_quote", "")).strip()
        why = str(obj.get("why", "")).strip()
        nq = _contra_norm(quote)
        quote_ok = bool(nq) and any(nq in _contra_norm(e) or _contra_norm(e) in nq for e in evidence)
        if not (quote_ok and _CONTRA_QUANT_IN_WHY_RE.search(why)
                and _contra_domain_match_ok(c["claim"], quote)):
            return None
        why_vi = str(obj.get("why_vi", "")).strip() or why
        # An extra guardrail: numbers in `why` must match evidence_quote (catching
        # the model making up numbers as in run 3: "23" instead of "33").
        num_mismatch = (_contra_why_number_mismatch(why, quote)
                        or _contra_why_number_mismatch(why_vi, quote))
        return {
            "claim": c["claim"],
            "claim_type": "contradicted_by_evidence",
            "severity": "high",
            "suggested_action": "fix_content",
            "confidence": _clamp_confidence(obj.get("confidence")),
            "confidence_note": f"vs \"{quote[:55]}...\" ({verdict})",
            "review_flag": bool(num_mismatch),
            "review_reason": num_mismatch,
            "reason": f"Mâu thuẫn với số liệu trong chính tài liệu (chương Testing): {why}",
            "reason_vi": f"Mâu thuẫn với số liệu trong chính tài liệu (chương Testing): {why_vi}",
            "claim_vi": c.get("claim_vi", c["claim"]),
            "section_title": c["section_title"],
        }

    out = []
    if max_workers and max_workers > 1:
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            for r in ex.map(_one, cands):
                if r:
                    out.append(r)
    else:
        for c in cands:
            r = _one(c)
            if r:
                out.append(r)
    print(f"[contradiction-check] {n_from_classifier} classifier candidate(s) + "
          f"{n_scan_added} domain-scan candidate(s) = {len(cands)} checked "
          f"-> {len(out)} finding(s)")
    return out
