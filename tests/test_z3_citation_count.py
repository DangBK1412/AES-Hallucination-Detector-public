# -*- coding: utf-8 -*-
"""
test_z3_citation_count.py
===========================
A regression for a bug: extract_facts() (step05_z3.py) counted n_citations=0 on
a REAL thesis with a clean APA References list (2026-09-13_baocao_1.md, 7 real
citations -- citation_extractor.py confirmed 7/7 correct). So the Z3 check
"n_citations >= 5" wrongly reported REFUTED -> SC3 wrongly flipped from PASS to
FAIL -> the score table was wrongly capped at [3,6] instead of [3,10].

A DOUBLE root cause:
  1. extract_facts() filtered content_sections = [s for s in sections if
     s["section_type"] == "content"] -- REFERENCES is classified by
     step01_parse_sections.py as section_type="references" (NOT "content"),
     so it was dropped entirely from the text fed to the counting regex.
  2. Even with (1) fixed, the old apa_pattern regex (\\([A-Z][a-z]+.*?,\\s*\\d{4}\\))
     was designed to catch IN-BODY citations like "(Smith, 2020)", NOT an
     ENTRY in the References list ("Boicea, A., ... (2012). Title").

FIX: uses parse_references_from_sections() (citation_extractor.py, already
hardened 9 times in that session) instead of 2 separate regexes -- avoiding 2
citation-counting logics drifting out of sync (the root cause).

USAGE:
    python test_z3_citation_count.py
"""

import os


def _section(title, level, section_type, text):
    return {
        "title": title, "level": level, "section_type": section_type,
        "text": text, "full_text": text, "page_start": 1,
    }


def test_citations_in_references_section_are_counted():
    """The minimal case reproducing the bug: 1 content section (no in-body
    citations) + 1 REFERENCES section with 3 clean APA entries -- before the fix,
    n_citations came out 0 (References dropped from content_sections AND the regex
    aimed at the wrong thing); after the fix it must be 3."""
    from step05_z3 import extract_facts

    sections = [
        _section("CHAPTER 1. INTRODUCTION", 2, "content",
                  "This system addresses scalability through careful design choices."),
        _section("REFERENCES", 2, "references", (
            "Boicea, A., Radulescu, F., & Agapin, L. I. (2012, September). "
            "MongoDB vs Oracle-database comparison. In 2012 third international "
            "conference on emerging intelligent data and web technologies "
            "(pp. 330-335). IEEE.\n\n"
            "Bass, B.M. (1990). “From transactional to transformational "
            "leadership: learning to share the vision”, Organizational "
            "Dynamics, Vol. 18 No. 3, pp. 19-31.\n\n"
            "Chodorow, C. (2010). \"Introduction to mongoDB.\" Free and "
            "Open-Source Software Developers European Meeting."
        )),
    ]

    facts = extract_facts(sections)
    assert facts["n_citations"] == 3, (
        f"Expected 3 citations from the References section, got {facts['n_citations']} -- "
        "this is the exact bug pattern from 2026-09-13_baocao_1.md (real thesis, "
        "n_citations was 0 instead of 7)."
    )
    print("test_citations_in_references_section_are_counted -- passed (3 citations found)")


def test_z3_refuted_becomes_confirmed_with_the_fix():
    """Confirms at the Z3-check level: with >=5 REAL citations in References,
    verify_rubric_criterion(n_citations, ..., min_required=5) must be
    'confirmed', no longer 'refuted' as before the fix (when n_citations always
    came out 0 for a clean APA thesis)."""
    from step05_z3 import extract_facts, verify_rubric_criterion

    sections = [
        _section("CHAPTER 1. INTRODUCTION", 2, "content", "Some content."),
        _section("REFERENCES", 2, "references", "\n\n".join(
            f"Author{i}, A. ({2010 + i}). Title of paper {i}. Journal of Testing."
            for i in range(7)
        )),
    ]

    facts = extract_facts(sections)
    check = verify_rubric_criterion(facts["n_citations"], "n_citations", min_required=5)
    assert facts["n_citations"] == 7
    assert check["verdict"] == "confirmed", (
        f"Expected 'confirmed' with 7 real citations, got {check['verdict']!r}"
    )
    print("test_z3_refuted_becomes_confirmed_with_the_fix -- passed (7 citations -> confirmed)")


def test_no_references_section_falls_back_to_zero_not_crash():
    """An essay with no REFERENCES section at all (e.g. an essay without a
    reference list yet) -- parse_references_from_sections() falls back to
    scanning the whole text (see its docstring), finds nothing -> 0, NO crash."""
    from step05_z3 import extract_facts

    sections = [
        _section("CHAPTER 1. INTRODUCTION", 2, "content", "No citations anywhere in this text at all."),
    ]
    facts = extract_facts(sections)
    assert facts["n_citations"] == 0
    print("test_no_references_section_falls_back_to_zero_not_crash -- passed")


def test_real_thesis_file_if_present():
    """An extra check on the VERY real file where the bug was found (output/ is
    gitignored -- SKIPS if it isn't present, since this is local data, not
    guaranteed to exist in every environment/CI)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output", "2026-09-13_baocao_1.md")
    if not os.path.exists(path):
        print("test_real_thesis_file_if_present -- SKIPPED (output/2026-09-13_baocao_1.md not present locally)")
        return

    from step01_parse_sections import parse_sections, attach_full_text, sections_to_json
    from step05_z3 import extract_facts
    import json

    with open(path, encoding="utf-8") as f:
        md_text = f.read()
    sections = parse_sections(md_text)
    attach_full_text(sections)
    sections_json = json.loads(sections_to_json(sections))

    facts = extract_facts(sections_json)
    assert facts["n_citations"] == 7, f"Expected 7 citations on the real thesis, got {facts['n_citations']}"
    print("test_real_thesis_file_if_present -- passed (7 citations on 2026-09-13_baocao_1.md)")


if __name__ == "__main__":
    test_citations_in_references_section_are_counted()
    test_z3_refuted_becomes_confirmed_with_the_fix()
    test_no_references_section_falls_back_to_zero_not_crash()
    test_real_thesis_file_if_present()
    print("\nAll test_z3_citation_count.py tests passed.")
