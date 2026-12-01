"""Pre-filter that recognizes system-specification claims (use-case /
requirement / actor rows) -- moved verbatim out of run_pipeline_5.py (pure
file-split, no logic changes)."""

import re

# --- Pre-filter: recognizes claims that are really SYSTEM SPECIFICATIONS (use-case pre/post-
#     conditions, functional requirements, actor descriptions) -- removed
#     from classification, put in the "Excluded" section with a reason for the user to re-audit.
_DESIGN_SPEC_SECTION_HINTS = (
    "use case", "use-case", "actor table", "list of requirements",
    "use case description", "use case table", "activity diagram",
)
# STRONG: clear specification language -> CAN be excluded even with no table/spec-section
# context.
_DESIGN_SPEC_PATTERNS_STRONG = [
    (re.compile(r"^\s*(the\s+)?(host|user|admin|player|actor|guest)\s+"
                r"(must|shall|needs?\s+to)\b", re.I),
     "use-case pre-condition (\"<Actor> must/shall ...\")"),
    (re.compile(r"\b(pre|post)[-\s]?condition\b", re.I),
     "explicitly a pre/post-condition line"),
    (re.compile(r"\bmust\s+(log\s?in|be\s+logged\s+in|have\s+an\s+account|"
                r"create\s+an\s+account)\b", re.I),
     "use-case access pre-condition (login/account)"),
    (re.compile(r"^\s*(functional|non[-\s]?functional)\s+requirement", re.I),
     "functional-requirement list entry"),
]
# WEAK: may be an ordinary sentence ("The player will be saved...") -> ONLY excluded
# when it's IN a use-case/requirements section OR a table-heavy chunk.
_DESIGN_SPEC_PATTERNS_WEAK = [
    (re.compile(r"^\s*(the\s+)?(host|user|admin|player|actor|guest)s?\s+"
                r"(can|will|is\s+able\s+to)\b", re.I),
     "use-case action line (\"<Actor> can/will ...\")"),
    (re.compile(r"^\s*a\s+new\s+.+\b(is|are|was|were)\s+"
                r"(created|modified|deleted|added|updated|generated)\b", re.I),
     "use-case post-condition (\"A new X is created\")"),
    (re.compile(r"^\s*the\s+\S.+\b(is|are)\s+(created|modified|updated|deleted)\b", re.I),
     "use-case post-condition (\"The X is modified\")"),
]
# Issue 1: short verb phrases listing "actor capabilities" in an Actor/
# Use-Case table ("Manage quiz", "View report", "Participate in quiz"...). No
# subject, <=5 words, starting with a base-form verb.
_ACTOR_CAPABILITY_RE = re.compile(
    r"^\s*(manage|share|start|view|participate\s+in|join|create|add|delete|"
    r"edit|update|remove|take|play|report|search|browse|configure|assign|"
    r"generate|export|import|register|log\s?in|log\s?out|sign\s?up|rank|rate)"
    r"[\w\s/&,-]{0,45}$",
    re.I,
)


def _design_spec_exclusion(claim: str, section_title: str, chunk_text: str) -> str | None:
    """Returns the exclusion REASON (str) if the claim is a system specification; None otherwise.

    Signals:
      1. section_title contains a use-case/requirement/actor table keyword
      2. a "table-heavy" chunk (>=40% of lines start with '|') -> table context
         (Issue 1: _load_claim_chunks was fixed to keep \\n so this signal works again)
      3. STRONG regex ("Host must...", pre/post-condition, ...) -> excluded regardless
      4. WEAK regex ("Actor can/will...", "A new X is created") -> needs (1) or (2)
      5. Issue 1: a short verb phrase of <=5 words ("Manage quiz") + spec context
         -> "actor capability listing, not a claim" """
    st = (section_title or "").lower()
    section_is_spec = any(h in st for h in _DESIGN_SPEC_SECTION_HINTS)

    lines = [ln for ln in (chunk_text or "").splitlines() if ln.strip()]
    table_ratio = (sum(1 for ln in lines if ln.lstrip().startswith("|")) / len(lines)) if lines else 0.0
    chunk_is_table = table_ratio >= 0.4
    has_context = section_is_spec or chunk_is_table
    ctx_suffix = " (in a use-case/requirements section)" if section_is_spec else (
        " (in a table-heavy block)" if chunk_is_table else "")

    for pat, why in _DESIGN_SPEC_PATTERNS_STRONG:
        if pat.search(claim):
            return why + ctx_suffix

    if has_context:
        # Issue 1 -- a short "actor capability" phrase
        if len(claim.split()) <= 5 and _ACTOR_CAPABILITY_RE.match(claim):
            return "actor capability listing, not a claim" + ctx_suffix
        for pat, why in _DESIGN_SPEC_PATTERNS_WEAK:
            if pat.search(claim):
                return why + ctx_suffix
        if section_is_spec and chunk_is_table:
            return "row inside a system-specification table (use-case / requirements)"
    return None
