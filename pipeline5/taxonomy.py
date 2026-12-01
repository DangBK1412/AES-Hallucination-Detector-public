"""Claim-type taxonomy + the rule-based reclassifier -- moved verbatim out
of run_pipeline_5.py (pure file-split, no logic changes)."""

import re

# --- Taxonomy: claim_type is chosen by the LLM (in the SAME call as the reason --
#     see UNSUPPORTED_ONLY_PROMPT); severity + suggested_action are DERIVED by
#     Python rules from claim_type.
CLAIM_TYPES = [
    "factual_error",               # technically WRONG CONTENT (misattributing technology features A<->B) -- Step 2
    "contradicted_by_evidence",    # a self-assessment contradicting / far exceeding the Testing chapter's figures -- Step 3
    "factual_definition",
    "overgeneralization",
    "unverified_statistic",
    "self_assessment",
    "opinion_attribution",         # has a SUBJECT expressing it ("developers claim that...")
    "unattributed_quality_claim",  # a good property of third-party tech, NO subject ("It is simple to use")
    "design_specification",        # describes the behavior/schema of the system being built -- no evidence needed
]

# Fallback when the LLM returns a claim_type outside the list: picks the LIGHTEST type
# (factual_definition -> severity low) -- no escalation of severity.
_CLAIM_TYPE_FALLBACK = "factual_definition"

SEVERITY_BY_TYPE = {
    "factual_error": "high",       # WRONG content > every "missing evidence" type
    "contradicted_by_evidence": "high",
    "overgeneralization": "high",
    "unverified_statistic": "high",
    "self_assessment": "medium",
    "opinion_attribution": "medium",
    "unattributed_quality_claim": "medium",
    "factual_definition": "low",
    "design_specification": "low",
}

# suggested_action: 'fix_content' (wrong content, the meaning must be fixed -- UNLIKE
# 'rewrite', which only fixes the wording) + the 4 old values.
ACTION_BY_TYPE = {
    "factual_error": "fix_content",
    "contradicted_by_evidence": "fix_content",
    "overgeneralization": "rewrite",
    "unverified_statistic": "add_citation",
    "factual_definition": "add_citation",
    "self_assessment": "verify_with_internal_evidence",
    "opinion_attribution": "add_citation",
    "unattributed_quality_claim": "rewrite",
    "design_specification": "no_action_needed",
}

CLAIM_TYPE_VI = {
    "factual_error": "Nội dung SAI về kỹ thuật (gán nhầm đặc điểm công nghệ)",
    "contradicted_by_evidence": "Mâu thuẫn / vượt xa số liệu trong chính tài liệu (Testing)",
    "factual_definition": "Định nghĩa / mô tả kỹ thuật chuẩn",
    "overgeneralization": "Khẳng định tuyệt đối (all/most/best/ideal...) không có số liệu",
    "unverified_statistic": "Có số liệu / tỷ lệ / xu hướng cụ thể nhưng không nguồn",
    "self_assessment": "Nhóm tác giả tự đánh giá sản phẩm của mình",
    "opinion_attribution": "Ý kiến CÓ chủ thể phát biểu (developers claim that...)",
    "unattributed_quality_claim": "Khẳng định tính chất tốt của công nghệ, KHÔNG chủ thể, không dẫn chứng",
    "design_specification": "Mô tả thiết kế / hành vi hệ thống đang xây (không cần chứng cứ)",
}
SEVERITY_VI = {"high": "Nghiêm trọng cao", "medium": "Trung bình", "low": "Thấp"}

# --- Rule safety net for the classification (Issue 2 & Issue 3): the LLM often wrongly matches
#     overgeneralization on the words "additional/numerous/multiple/can" or misses
#     superlatives in factual_definition. Rechecked with regexes.
_ABS_QUANTIFIER_RE = re.compile(
    r"\b(all|every|any|none|no\s+one|nobody|everyone|anybody|always|never|"
    r"most(?:ly)?|the\s+most\b|best|worst|ideal|optimal|perfect|the\s+only|"
    r"solely|universally|entirely|preferred\s+by\s+all|regardless\s+of|"
    r"most\s+recent|most\s+complete|most\s+popular|most\s+widely)\b"
    r"|\b\w{3,}est\b",   # superlative -est: widest, fastest, latest, greatest...
    re.I,
)
# Describes the behavior/data of the system BEING BUILT (not a claim about the
# outside world): "the system will...", "a report will be...", "a user can...",
# "there are N categories including...".
_SYSTEM_BEHAVIOR_RE = re.compile(
    r"^\s*(the\s+system|a\s+report|a\s+user|a\s+quiz|a\s+new\s+quiz|the\s+player|"
    r"the\s+host|users?|players?|the\s+quiz|the\s+report)\s+"
    r"(will|can|is|are|may|shall|should)\b"
    r"|\b(keep\s+track\s+of|will\s+be\s+(generated|saved|created|stored)|"
    r"there\s+are\s+\w+\s+(categories|types|kinds)|set\s+it\s+to\s+public)\b",
    re.I,
)
_DESIGN_SECTION_RE = re.compile(
    r"^\s*[345]\.\d|\bdatabase\s+design\b|\barchitecture\b|\bimplementation\b|"
    r"\bdata\s+flow\b|\bschema\b|\bfinal\s+product\b",
    re.I,
)
# Issue 3 (new requirement): separates opinion_attribution. A SUBJECT expressing an opinion.
_SPEAKER_RE = re.compile(
    r"\b(developers?|companies|users?|people|experts?|analysts?|businesses|"
    r"clients?|customers?|the\s+community|many|some|reviewers?|studies)\s+"
    r"(claim|say|says|said|believe|think|consider|see|report|argue|note|find|"
    r"prefer|favou?r|regard|expect|want|anticipate|feel)\b"
    r"|\b(regarded|seen|viewed|considered|known|described)\s+as\b"
    r"|\bit\s+is\s+said\b|\baccording\s+to\b",
    re.I,
)
# Adjectives meaning "good quality" -- a bare quality claim with no citation.
_BARE_QUALITY_RE = re.compile(
    r"\b(simple|easy|straightforward|robust|scalable|flexible|powerful|"
    r"fast|quick|reliable|efficient|user[-\s]?friendly|intuitive|seamless|"
    r"lightweight|convenient|effortless|adaptable|dependable|secure)\b",
    re.I,
)
# --- Point 3 (new requirement): distinguishes self_assessment vs unattributed_
#     quality_claim by SUBJECT first. The AUTHORS' TEAM'S own product:
_OWN_PRODUCT_RE = re.compile(
    r"\b(our|this)\s+(system|application|app|platform|website|web\s*app|design|"
    r"solution|project|product|tool|quiz\s*app\w*)\b"
    r"|\bwe\s+(built|created|developed|designed|implemented|made|propose|propose\s+to\s+build)\b"
    r"|\bthe\s+(system|final\s+product|quiz\s+creation\s+interface|"
    r"operational\s+process(?:es)?)\b",
    re.I,
)
# THIRD-PARTY technology the authors DON'T own (if this name appears -> it's not
# self_assessment even when the sentence is in a section about the project).
_THIRD_PARTY_RE = re.compile(
    r"\b(mongo\s*db|mongo|express(?:\.js)?|react(?:\.?js)?|node(?:\.?js)?|"
    r"angular|vue(?:\.js)?|next(?:\.js)?|nest(?:\.js)?|"
    r"aws|amazon\s+web\s+services|amazon\s+s3|amazon\s+ecs|s3|ec2|ecs|"
    r"cloud\s*front|lambda|dynamo\s*db|"
    r"kafka|rabbit\s*mq|redis|postgres(?:ql)?|mysql|"
    r"docker|kubernetes|terraform|gitlab(?:\s+ci)?|github|jenkins|sonar\s*qube|"
    r"mern|mean|jquery|graphql|json\s+web\s+token|jwt|"
    r"pwas?|service\s+workers?|full[-\s]?stack)\b",
    re.I,
)
# A section about the authors' team's OWN PROJECT (objectives / significance / final
# product / conclusion) -- a quality assessment here is self_assessment by default.
_OWN_PROJECT_SECTION_RE = re.compile(
    r"\b(aim\s+and\s+objective|practical\s+significance|significance|"
    r"final\s+product|conclusion|limitations?)\b",
    re.I,
)
# --- unverified_statistic guard: ONLY keeps this category when the sentence has a
#     CONCRETE QUANTITATIVE SIGN. A qualitative sentence ("is supported", "can be difficult")
#     must NOT be labelled unverified_statistic -> moved to another category.
_QUANTITY_SIGNAL_RE = re.compile(
    # 1. con so + %/don vi/dem  (25 regions, 10%, 3.2 million users, 200ms)
    r"\d[\d.,]*\s*(%|percent|percentage|k\b|m\b|bn\b|billion|million|thousand|"
    r"hundred|users?|customers?|requests?|regions?|servers?|nodes?|instances?|"
    r"queries|records?|rows?|ms|milliseconds?|seconds?|minutes?|hours?|days?|"
    r"weeks?|months?|years?|gb|mb|kb|tb|dollars?|usd|\$)"
    # 2. con so + so sanh dinh luong  (3 times faster, 5-fold, 2x)
    r"|\d[\d.,]*\s*(times|x|-?fold)\b"
    r"|\b(twice|double|triple|tenfold|hundredfold)\b"
    # 3. a time reference + a trend  (increased by ... over the last year)
    r"|\b(increased|decreased|grew|dropped|rose|fell|declined|doubled|tripled|"
    r"surged|climbed)\b[^.]*\b(by|to|from|over|since|during|within|per)\b"
    r"|\b(over|within|during|in|since)\s+the\s+(last|past|next)\s+"
    r"(year|decade|month|quarter|week|\d+\s+years?)\b"
    # 4. a number written in words + a countable noun
    r"|\b(one|two|three|four|five|six|seven|eight|nine|ten|dozens?|hundreds?|"
    r"thousands?|millions?|billions?)\s+(of\s+)?(users?|customers?|requests?|"
    r"regions?|servers?|companies|times|percent)\b",
    re.I,
)


def _normalize_claim_type(raw: str) -> str:
    """Forces the LLM-returned claim_type to match one of CLAIM_TYPES. No match ->
    _CLAIM_TYPE_FALLBACK (factual_definition, the lightest level)."""
    key = (raw or "").strip().lower().replace(" ", "_").replace("-", "_").rstrip(".")
    return key if key in CLAIM_TYPES else _CLAIM_TYPE_FALLBACK


def _reclassify(claim: str, claim_type: str, section_title: str) -> str:
    """Fixes LLM mistakes with rules:
      - (old Issue 3) factual_definition WITH a superlative -> overgeneralization
      - (old Issue 2) overgeneralization WITHOUT a real absolute quantifier:
          + describing the behavior of the system being built -> design_specification
          + with a quality adjective (simple/robust...) -> unattributed_quality_claim
          + otherwise -> opinion_attribution
      - (new Issue 3) opinion_attribution WITHOUT a subject expressing it:
          + with a quality adjective -> unattributed_quality_claim
      - unverified_statistic WITHOUT a concrete quantitative sign (a number,
        an X-times comparison, a time reference + a trend) -> qualitative, not a
        "statistic": overgeneralization (if there's an absolute quantifier) /
        unattributed_quality_claim (if it's a quality judgment) / otherwise
        opinion_attribution.
      - (new Point 1 + Point 3) a QUALITY/EXPERIENCE assessment with a quality
        adjective -> NEVER design_specification. Classified by
        SUBJECT: the authors' team's product ("the system", "our app", the
        Objectives/Significance/Final product sections) -> self_assessment; third-party
        technology (MongoDB, AWS...) -> unattributed_quality_claim.
      - a behavior/schema description (WITHOUT a quality adjective) in sections
        3.x/4.x/5.1.x, no quantifier -> design_specification"""
    has_abs = bool(_ABS_QUANTIFIER_RE.search(claim))
    is_sys_behavior = bool(_SYSTEM_BEHAVIOR_RE.search(claim))
    in_design_section = bool(_DESIGN_SECTION_RE.search(section_title or ""))
    has_speaker = bool(_SPEAKER_RE.search(claim))
    has_quality_adj = bool(_BARE_QUALITY_RE.search(claim))
    has_quantity = bool(_QUANTITY_SIGNAL_RE.search(claim))

    if claim_type == "factual_definition" and has_abs:
        return "overgeneralization"

    # unverified_statistic is only valid with a real quantitative sign.
    if claim_type == "unverified_statistic" and not has_quantity:
        if has_abs:
            return "overgeneralization"
        if has_quality_adj:
            return "unattributed_quality_claim"
        return "opinion_attribution"

    if claim_type == "overgeneralization" and not has_abs:
        if is_sys_behavior:
            return "design_specification"
        return "unattributed_quality_claim" if has_quality_adj else "opinion_attribution"

    # new Issue 3: opinion_attribution but nobody expresses it -> not an
    # "attribution". If it's a claim about a property -> unattributed_quality_claim.
    if claim_type == "opinion_attribution" and not has_speaker and has_quality_adj:
        return "unattributed_quality_claim"

    # Point 1 + Point 3 (new requirement): 1 sentence with a QUALITY ADJECTIVE can't
    # be design_specification (a spec must be objective). And self_assessment vs
    # unattributed_quality_claim are told apart by SUBJECT first: the authors' team's
    # product -> self_assessment; third-party technology -> unattributed.
    if has_quality_adj and claim_type in (
            "design_specification", "unattributed_quality_claim", "self_assessment"):
        about_own_product = (
            not bool(_THIRD_PARTY_RE.search(claim))
            and (bool(_OWN_PRODUCT_RE.search(claim))
                 or bool(_OWN_PROJECT_SECTION_RE.search(section_title or "")))
        )
        return "self_assessment" if about_own_product else "unattributed_quality_claim"

    # Only treated as design_specification when it's an OBJECTIVE behavior/schema description
    # (with no quality adjective -- handled in the branch above).
    if (not has_abs and not has_quality_adj and is_sys_behavior and in_design_section
            and claim_type in ("factual_definition", "opinion_attribution",
                               "unattributed_quality_claim")):
        return "design_specification"

    return claim_type
