"""
The next step after parse_sections.py: uses the extracted section content
to verify OBJECTIVE RUBRIC criteria with Z3 (instead of the LLM's
probabilistic reasoning).

Unlike MiniCheck (checking "does the feedback sentence match the submission" with
NLI), Z3 is used to check "does the submission SATISFY 1 specific logical condition
in the rubric" -- e.g. "at least N citations", "M chapters".

The 2-step idea:
  Step 1: Extract FACTS (measurable numbers/attributes) from the parsed content
          -- this is the "Semantic Parser" part of the Logic Checker pipeline,
          usually handled by an LLM or regexes, NOT Z3's job.
  Step 2: Feed those facts as PREMISES to Z3, checked against the rubric condition
          (GOAL) -- Z3 only answers true/false/undetermined, no guessing.
"""

import json
import re

from z3 import Int, Solver, sat, unsat

from citation_extractor import parse_references_from_sections


def load_sections(json_path: str) -> list[dict]:
    with open(json_path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Step 1 -- a simple Semantic Parser: extracts measurable facts from the parsed content.
# In the real pipeline, replace this function with an LLM prompt ("count the citations
# in the following passage") to handle more kinds of criteria, not just regex counts.
# ---------------------------------------------------------------------------
def extract_facts(sections: list[dict]) -> dict:
    content_sections = [s for s in sections if s["section_type"] == "content"]

    # Fact 1: the number of top-level "Chapters" (the lowest level in content)
    if content_sections:
        chapter_level = min(s["level"] for s in content_sections)
        n_chapters = sum(
            1 for s in content_sections
            if s["level"] == chapter_level and re.match(r"CHAPTER|CHƯƠNG", s["title"], re.I)
        )
    else:
        n_chapters = 0

    # Fact 2: counting citations -- FIX: PREVIOUSLY 2 separate regexes (apa_pattern/
    # ieee_pattern) scanned `all_text` joined from content_sections -- 2 COMPOUNDING
    # BUGS caused n_citations=0 on REAL data (2026-09-13_baocao_1.md, 7
    # standard APA citations in REFERENCES, still reported as 0):
    #   1. content_sections = [s for s in sections if s["section_type"] ==
    #      "content"] -- step01_parse_sections.py classifies REFERENCES as
    #      section_type="references" (NOT "content"), so it was EXCLUDED ENTIRELY from
    #      all_text -- the regexes never saw the REFERENCES content.
    #   2. Even with bug (1) fixed, apa_pattern (\([A-Z][a-z]+.*?,\s*\d{4}\))
    #      was designed to catch IN-BODY CITATIONS like "(Smith, 2020)",
    #      NOT an ENTRY in the REFERENCES list ("Boicea, A.,
    #      ... (2012). Title...") -- the author name sits OUTSIDE the parentheses in
    #      that form, the wrong purpose from the start.
    # Replaced with parse_references_from_sections() (citation_extractor.py) --
    # ALREADY hardened 9 times in this work session (section boundary,
    # surname prefix, mixed IEEE/APA, fallback title...), using the RIGHT kind of
    # data (the real REFERENCES list), avoiding 2 unsynchronized citation-counting
    # logics (the root cause of this bug). Confirmed on baocao_1.md: 0 ->
    # 7, exactly matching the hand-counted citations.
    n_citations = len(parse_references_from_sections(sections))

    return {"n_chapters": n_chapters, "n_citations": n_citations}


# ---------------------------------------------------------------------------
# Step 2 -- Z3 verifies the extracted facts against the rubric condition
# ---------------------------------------------------------------------------
def verify_rubric_criterion(fact_value: int, fact_name: str, min_required: int) -> dict:
    """
    Verifies with Z3: whether fact_value satisfies fact_value >= min_required.
    For this simple problem, plain Python (if/else) gives exactly the same
    result -- Z3 is only really needed when the condition is more complex
    (several nested constraints, needing to prove UNSAT rather than just compare
    numbers). The example below illustrates HOW to plug into Z3 for easy extension later.
    """
    x = Int(fact_name)
    solver = Solver()
    solver.add(x == fact_value)       # premise: the observed fact value
    solver.add(x >= min_required)     # goal: the condition the rubric requires

    verdict = solver.check()
    return {
        "criterion": f"{fact_name} >= {min_required}",
        "observed_value": fact_value,
        "verdict": "confirmed" if verdict == sat else "refuted",
    }


if __name__ == "__main__":
    sections = load_sections("sample_thesis_sections.json")
    facts = extract_facts(sections)
    print(f"Extracted facts: {facts}\n")

    # Example: the TDTU rubric requires at least 6 chapters, at least 5 citations
    checks = [
        verify_rubric_criterion(facts["n_chapters"], "n_chapters", min_required=6),
        verify_rubric_criterion(facts["n_citations"], "n_citations", min_required=5),
    ]

    for c in checks:
        icon = "✓" if c["verdict"] == "confirmed" else "✗"
        print(f"[{icon} {c['verdict']:10s}] {c['criterion']} (observed: {c['observed_value']})")