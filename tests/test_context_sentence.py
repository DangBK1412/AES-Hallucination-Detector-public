"""
Tests for the bug P FIX: verify_citation() (verifier.py) reads citation.get(
"context_sentence") for semantic matching (semantic_score), but NOWHERE in the
pipeline (app.py, citation_extractor.py) ever SET this field -- it always fell
back to using the title instead, so "semantic matching" was really comparing
the TITLE against the abstract, not the REAL sentence in the essay body where
the student cited that source.

FIX: citation_extractor.py::find_context_sentence(full_text, citation) --
traces the citation marker (IEEE "[n]" or APA "(Surname, Year)") in the ESSAY
BODY (before References), returning the sentence containing it, or None if not
found (NEVER implicitly substituting the title). app.py calls this function and
sets the field right before calling verify_all(). verifier.py was changed so
that if context_sentence is None, it SKIPS Step D (semantic_score = None + its
own note), never silently using the title.

Doesn't use pytest, following the plain-function + assert convention of the
repo's other test files -- run via __main__.

USAGE:
    python test_context_sentence.py
"""

from citation_extractor import find_context_sentence, parse_references


# =====================================================================
# 1. PASS -- find_context_sentence(): finds the right marker in the essay body
# =====================================================================

def test_ieee_marker_in_body_regression():
    """A regression using the VERBATIM real case (1706.00933v7.md, citation
    [21]) -- the IEEE marker "[21]" appears in the ESSAY BODY as "Dybå et
    al. [21] reviewed 103 papers..." -- must find the REAL SENTENCE containing
    that marker, NOT citation [21]'s title."""
    full_text = (
        "Nội dung tiểu luận...\n\n"
        "Dybå et al. [21] reviewed 103 papers on controlled experiments "
        "published in nine major software engineering journals. This shows "
        "the field has room to improve.\n\n"
        "References\n\n"
        "[21] Dybå, T., Kampenes, V. B., & Sjøberg, D. I. (2006). A systematic "
        "review of statistical power in software engineering experiments. "
        "_Information and Software Technology_ , _48_ , 745-755.\n"
    )
    citation = {"id": "[21]", "raw": "Dybå, T., Kampenes, V. B. (2006)...", "year": "2006"}
    ctx = find_context_sentence(full_text, citation)
    assert ctx is not None, "expected a context sentence, got None"
    assert "reviewed 103 papers" in ctx, f"unexpected context sentence: {ctx!r}"
    assert "systematic review of statistical power" not in ctx, (
        f"context sentence looks like it came from References, not body: {ctx!r}"
    )
    print("test_ieee_marker_in_body_regression -- passed")


def test_apa_marker_in_body_regression():
    """A regression for the APA form "(Author, Year)" in the essay body -- it
    doesn't need to match the References entry verbatim (here it's just the short
    "(Smith, 2020)" rather than the full author+year as in References), matching
    on FIRST AUTHOR SURNAME + YEAR."""
    full_text = (
        "Nội dung tiểu luận...\n\n"
        "Recent work (Smith, 2020) has shown that microservices improve "
        "scalability significantly for large systems.\n\n"
        "References\n\n"
        "Smith, J. A., Another, C. (2020). A study on microservices "
        "architecture patterns. Tech Journal.\n"
    )
    citation = {"id": "#P1", "raw": "Smith, J. A., Another, C. (2020). A study...", "year": "2020"}
    ctx = find_context_sentence(full_text, citation)
    assert ctx is not None, "expected a context sentence, got None"
    assert "microservices improve" in ctx, f"unexpected context sentence: {ctx!r}"
    print("test_apa_marker_in_body_regression -- passed")


def test_ieee_marker_number_guessed_from_raw_when_id_is_not_bracket_style():
    """FIXED during development (found while surveying 2609.11303v1.md): a
    citation whose id does NOT start with "[" (e.g. "#P1" -- because the
    References section uses the format "- **1** Author..." with no real square
    brackets), BUT the essay body STILL uses a standard IEEE "[1]" marker -- must
    infer the number from the FIRST CHARACTERS of raw (which still has "1"),
    rather than giving up just because the id isn't in the "[n]" form."""
    full_text = (
        "Nội dung tiểu luận...\n\n"
        "LLMs raise concerns about learning quality and over-reliance [1]. "
        "This is a known issue in education.\n\n"
        "References\n\n"
        "- **1** Some Author, Another Author. LLM concerns in education. "
        "Journal of Education, 2024.\n"
    )
    citation = {"id": "#P1", "raw": "- **1** Some Author, Another Author. LLM concerns...", "year": "2024"}
    ctx = find_context_sentence(full_text, citation)
    assert ctx is not None, "expected a context sentence, got None"
    assert "raise concerns about learning quality" in ctx, f"unexpected: {ctx!r}"
    print("test_ieee_marker_number_guessed_from_raw_when_id_is_not_bracket_style -- passed")


def test_cited_multiple_times_takes_first_occurrence():
    """Requirement item 3 -- the simplest approach was chosen: a citation cited
    SEVERAL TIMES in the essay body -> takes the FIRST marker occurrence, not
    combining all the occurrences."""
    full_text = (
        "Nội dung tiểu luận...\n\n"
        "First mention of the idea [5] appears early in the essay.\n\n"
        "Later, the same source [5] is mentioned again with different wording, "
        "much further down in the text.\n\n"
        "References\n\n"
        "[5] Author, A. Some paper title. Journal, 2021.\n"
    )
    citation = {"id": "[5]", "raw": "Author, A. Some paper title.", "year": "2021"}
    ctx = find_context_sentence(full_text, citation)
    assert ctx is not None
    assert "First mention" in ctx, f"expected FIRST occurrence, got: {ctx!r}"
    assert "Later, the same source" not in ctx, f"got the wrong (later) occurrence: {ctx!r}"
    print("test_cited_multiple_times_takes_first_occurrence -- passed")


def test_citation_not_cited_in_body_returns_none():
    """Requirement item 3 -- a citation in References that is NOT cited anywhere
    in the essay body (a student citation error, or References 'padded' with
    unused sources) -- MUST return None, NEVER guess/substitute the title."""
    full_text = (
        "Essay body discusses entirely different topics like project management "
        "and team communication, never referencing any external source here.\n\n"
        "References\n\n"
        "[9] Completely Unrelated Author. A paper never actually cited. "
        "Journal, 2019.\n"
    )
    citation = {"id": "[9]", "raw": "Completely Unrelated Author.", "year": "2019"}
    ctx = find_context_sentence(full_text, citation)
    assert ctx is None, f"expected None (not cited anywhere), got: {ctx!r}"
    print("test_citation_not_cited_in_body_returns_none -- passed")


def test_marker_inside_references_itself_not_mistaken_for_body_citation():
    """CORRECT (guarding the reverse risk): the "[n]"/"(Surname, Year)" marker
    DEFINITELY appears in its own line inside References -- that must NOT be
    mistaken for an in-body citation if this citation REALLY isn't cited
    anywhere else. Makes sure body_end cuts right before References."""
    full_text = (
        "Nội dung tiểu luận không nhắc gì tới nguồn này.\n\n"
        "References\n\n"
        "[3] Some Author. A paper. Journal, 2018.\n"
    )
    citation = {"id": "[3]", "raw": "Some Author.", "year": "2018"}
    ctx = find_context_sentence(full_text, citation)
    assert ctx is None, f"marker inside References itself got mistaken for a body citation: {ctx!r}"
    print("test_marker_inside_references_itself_not_mistaken_for_body_citation -- passed")


if __name__ == "__main__":
    print("=== PASS: find_context_sentence() ===")
    test_ieee_marker_in_body_regression()
    test_apa_marker_in_body_regression()
    test_ieee_marker_number_guessed_from_raw_when_id_is_not_bracket_style()
    test_cited_multiple_times_takes_first_occurrence()
    test_citation_not_cited_in_body_returns_none()
    test_marker_inside_references_itself_not_mistaken_for_body_citation()

    print("\nAll test_context_sentence.py tests passed (6 pass).")
