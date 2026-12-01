"""
Tests for quality_score.py -- the COMPOSITE citation quality score exactly per
"Citation Quality Score" (the approved design doc) with its 4 settled
decisions: criterion #3 Option B (a structural heuristic), formula Approach 1
(a weighted linear sum, renormalized over the total weight of criteria STILL
ENABLED), a None criterion is DROPPED from both numerator and denominator (None
is never treated as 0).

100% offline -- NO real API/model call (verify_citation() data is mocked
directly; quality_score.py only uses plain regex/logic).

Doesn't use pytest, following the plain-function + assert convention of the
repo's other test files -- run via __main__.

USAGE:
    python test_quality_score.py
"""

import quality_score as qs


# =====================================================================
# 1. completeness_score()
# =====================================================================

def test_completeness_all_fields_present():
    citation = {
        "raw": "Smith, J. (2020). A study. Tech Journal.",
        "year": "2020",
        "title": "A study",
        "doi": "10.1234/abc",
        "url": None,
    }
    assert qs.completeness_score(citation) == 1.0
    print("test_completeness_all_fields_present -- passed")


def test_completeness_missing_doi_and_url_counts_as_one_missing_slot():
    """doi AND url count together as 1 "slot" (both serve the purpose 'has a
    linkable identifier'), not 2 separate slots -- missing both only loses 1/4,
    not 2/4."""
    citation = {
        "raw": "Smith, J. (2020). A study. Tech Journal.",
        "year": "2020",
        "title": "A study",
        "doi": None,
        "url": None,
    }
    assert qs.completeness_score(citation) == 0.75
    print("test_completeness_missing_doi_and_url_counts_as_one_missing_slot -- passed")


def test_completeness_missing_year_and_author():
    """An author that CAN'T be recognized (e.g. the organization "OpenAI." -- see
    bug M) AND a missing year -> loses 2/4 slots."""
    citation = {
        "raw": "OpenAI. Openai codex. `https://openai.com/codex` , 2025.",
        "year": None,
        "title": "Openai codex",
        "doi": None,
        "url": "https://openai.com/codex",
    }
    assert qs.completeness_score(citation) == 0.5
    print("test_completeness_missing_year_and_author -- passed")


# =====================================================================
# 2. format_compliance_score() -- Option B
# =====================================================================

def test_format_ieee_clean_scores_high():
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "style": "IEEE",
    }
    score = qs.format_compliance_score(citation)
    assert score >= 0.75, f"clean IEEE citation should score high, got {score}"
    print("test_format_ieee_clean_scores_high -- passed")


def test_format_apa_clean_scores_high():
    citation = {
        "raw": "Gelman, A. (2014). Bayesian data analysis. Chapman and Hall/CRC.",
        "style": "APA",
    }
    score = qs.format_compliance_score(citation)
    assert score >= 0.75, f"clean APA citation should score high, got {score}"
    print("test_format_apa_clean_scores_high -- passed")


def test_format_ieee_variant_and_connector_not_penalized():
    """CORRECT (requirement item 5 -- don't unfairly penalize a valid variant):
    using "and" instead of a comma between authors must still be recognized as
    having "an author list before the title" -- this variant really appears in
    the data (e.g. "A. Nguyen and B. Tran, ..." in citation_extractor.py's
    self-test)."""
    citation = {
        "raw": 'A. Nguyen and B. Tran, "A Completely Fabricated Study on Quantum NLP," Journal of Nonexistent Science, 2023.',
        "style": "IEEE",
    }
    checks = qs._ieee_format_components(citation["raw"])
    assert checks["author_list_before_title"] is True, (
        f"'and' connector between authors should still count as an author list: {checks}"
    )
    print("test_format_ieee_variant_and_connector_not_penalized -- passed")


def test_format_apa_ampersand_connector_not_penalized():
    """CORRECT: "&" (instead of "and") between authors in APA must still be
    recognized correctly -- AUTHOR_START_PATTERN has long supported this form."""
    citation = {
        "raw": "Tran, V., & Le, H. (2022). A study on microservices. Tech Journal.",
        "style": "APA",
    }
    checks = qs._apa_format_components(citation["raw"])
    assert checks["author_surname_initial_start"] is True
    assert checks["parenthetical_year"] is True
    print("test_format_apa_ampersand_connector_not_penalized -- passed")


def test_format_missing_structure_scores_low():
    """A citation with almost no recognizable structure left (no quotes, no year
    in parentheses, no clear final period) -> a LOW score under both styles."""
    citation = {
        "raw": "some random fragment of text without any citation structure at all",
        "style": "IEEE",
    }
    score = qs.format_compliance_score(citation)
    assert score <= 0.5, f"structureless fragment should score low, got {score}"
    print("test_format_missing_structure_scores_low -- passed")


def test_format_ignores_unreliable_style_label_takes_max():
    """FIXED while verifying on real data (1706.00933v7.md): citation["style"]
    reflects the EXTRACTION STRATEGY (e.g. "IEEE" because it matched an "[n]"
    marker), NOT the content's REAL style -- very common (a numbered reference
    list where each entry is written in APA). Rigidly scoring against "the
    assigned style" would give a WRONG score (~25%) to a citation that's
    GENUINELY very clean APA just because it was wrongly labeled style="IEEE".
    format_compliance_score() MUST take the MAX of both component sets, NOT
    switch on style["style"]."""
    apa_shaped_raw = (
        "Ampatzoglou, A., Chatzigeorgiou, A. (2015). The effect of GoF design "
        "patterns on stability. _IEEE Transactions on Software Engineering_ , "
        "_41_ , 781-802."
    )
    citation_mislabeled_ieee = {"raw": apa_shaped_raw, "style": "IEEE"}
    citation_correctly_apa = {"raw": apa_shaped_raw, "style": "APA"}

    score_mislabeled = qs.format_compliance_score(citation_mislabeled_ieee)
    score_correct = qs.format_compliance_score(citation_correctly_apa)

    assert score_mislabeled == score_correct, (
        f"style label should NOT change the score for identical raw content: "
        f"mislabeled={score_mislabeled} vs correct={score_correct}"
    )
    assert score_mislabeled >= 0.75, (
        f"a genuinely well-formed APA citation should score high even when "
        f"mislabeled style='IEEE', got {score_mislabeled}"
    )
    print("test_format_ignores_unreliable_style_label_takes_max -- passed")


# =====================================================================
# 3. compute_quality_score() -- composite, Approach 1
# =====================================================================

def _default_config():
    return qs.load_config()


def test_compute_full_four_criteria():
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "year": "2020",
        "title": "Deep Learning for Text Classification",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    verify_result = {"status": "VERIFIED", "semantic_score": 0.7}
    result = qs.compute_quality_score(citation, verify_result, config=_default_config())
    assert result["score"] is not None
    assert 0 <= result["score"] <= 100
    for name in ("existence", "completeness", "format", "semantic"):
        assert name in result["breakdown"]
        assert result["breakdown"][name]["value"] is not None
    print(f"test_compute_full_four_criteria -- passed (score={result['score']})")


def test_compute_excludes_none_criterion_from_numerator_and_denominator():
    """IMPORTANT (requirement item 2): semantic_score=None (e.g. no context_sentence
    found -- bug P) must be COMPLETELY DROPPED from both numerator AND
    denominator, NEVER treated as 0 -- confirmed by comparing against a manual
    calculation."""
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "year": "2020",
        "title": "Deep Learning for Text Classification",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    verify_result = {"status": "VERIFIED", "semantic_score": None}
    config = _default_config()
    result = qs.compute_quality_score(citation, verify_result, config=config)

    assert result["breakdown"]["semantic"]["value"] is None

    # Manual calculation: only existence(1.0)+completeness+format remain, renormalized
    # over the total weight of the 3 remaining criteria (NOT dividing by
    # semantic's weight too, since it's dropped from the denominator).
    w = config["criteria"]
    completeness = qs.completeness_score(citation)
    fmt = qs.format_compliance_score(citation)
    expected_numerator = w["existence"]["weight"] * 1.0 + w["completeness"]["weight"] * completeness + w["format"]["weight"] * fmt
    expected_denominator = w["existence"]["weight"] + w["completeness"]["weight"] + w["format"]["weight"]
    expected_score = round((expected_numerator / expected_denominator) * 100)

    assert result["score"] == expected_score, (
        f"expected {expected_score} (None excluded from both num/denom), got {result['score']}"
    )
    print(f"test_compute_excludes_none_criterion_from_numerator_and_denominator -- passed (score={result['score']})")


def test_compute_with_disabled_criterion_via_override():
    """Turning a criterion off via an override (the /scan form) -> that criterion
    is dropped from the calculation exactly like None, BUT the breakdown still
    shows the real value (so the template can show 'turned off' instead of
    hiding that row entirely)."""
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "year": "2020",
        "title": "Deep Learning for Text Classification",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    verify_result = {"status": "VERIFIED", "semantic_score": 0.9}
    overrides = {"semantic": {"enabled": False}}
    result = qs.compute_quality_score(citation, verify_result, config=_default_config(), overrides=overrides)

    assert result["breakdown"]["semantic"]["enabled"] is False
    assert result["breakdown"]["semantic"]["value"] == 0.9, (
        "disabled criterion should still report its computed value for display purposes"
    )

    # The score must not depend on semantic (0.9) here -- checked by comparing
    # against the semantic=None case (must give the SAME score, since both are
    # dropped from the formula, just in different ways).
    result_none = qs.compute_quality_score(
        citation, {"status": "VERIFIED", "semantic_score": None}, config=_default_config()
    )
    assert result["score"] == result_none["score"], (
        f"disabled(0.9) vs None should give the SAME final score (both excluded): "
        f"{result['score']} vs {result_none['score']}"
    )
    print(f"test_compute_with_disabled_criterion_via_override -- passed (score={result['score']})")


def test_compute_all_disabled_returns_none_score():
    """All 4 criteria turned off (or all None) -> the score MUST be None (must not
    show "0" -- that means something entirely different, 'a low score')."""
    citation = {"raw": "x", "year": None, "title": "x", "doi": None, "url": None, "style": "IEEE"}
    verify_result = {"status": "UNVERIFIABLE", "semantic_score": None}
    overrides = {
        "existence": {"enabled": False},
        "completeness": {"enabled": False},
        "format": {"enabled": False},
        "semantic": {"enabled": False},
    }
    result = qs.compute_quality_score(citation, verify_result, config=_default_config(), overrides=overrides)
    assert result["score"] is None, f"expected None, got {result['score']}"
    print("test_compute_all_disabled_returns_none_score -- passed")


def test_existence_score_unverifiable_is_none_not_zero():
    """UNVERIFIABLE means 'cannot be assessed', NOT a low score -- must return
    None (dropped from the formula), never 0.0."""
    assert qs.existence_score({"status": "UNVERIFIABLE"}) is None
    assert qs.existence_score({"status": "HALLUCINATED"}) == 0.0
    assert qs.existence_score({"status": "VERIFIED"}) == 1.0
    print("test_existence_score_unverifiable_is_none_not_zero -- passed")


# =====================================================================
# 4. bug Q FIX -- cap the composite score at a maximum of 10 when HALLUCINATED
# =====================================================================

def test_hallucinated_with_high_completeness_and_format_gets_capped():
    """A regression using the VERBATIM real case ([5]/[9]/[77]/[91] in
    1706.00933v7.md): a HALLUCINATED citation (the source DOESN'T EXIST) whose
    completeness/format come out HIGH (the citation is WRITTEN in correct
    format, the source is just made up) -- before the fix it got Quality
    score=32 (easily misread as "32% likely correct"). AFTER the fix: MUST be
    <= 10, NO MATTER how high the other 3 criteria are."""
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "year": "2020",
        "title": "Deep Learning for Text Classification",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    verify_result = {"status": "HALLUCINATED", "semantic_score": None}
    result = qs.compute_quality_score(citation, verify_result, config=_default_config())

    assert result["score"] is not None
    assert result["score"] <= 10, f"HALLUCINATED score should be capped at 10, got {result['score']}"

    # The breakdown MUST keep the REAL NUMBERS (not capped/erased) -- the instructor
    # can still see that completeness/format really are high.
    assert result["breakdown"]["completeness"]["value"] == qs.completeness_score(citation)
    assert result["breakdown"]["format"]["value"] == qs.format_compliance_score(citation)
    assert result["breakdown"]["completeness"]["value"] >= 0.75, (
        "test setup should genuinely have HIGH completeness to prove the cap works, "
        f"got {result['breakdown']['completeness']['value']}"
    )
    print(f"test_hallucinated_with_high_completeness_and_format_gets_capped -- passed (score={result['score']})")


def test_hallucinated_with_already_low_score_not_double_penalized():
    """A HALLUCINATED case whose RAW score (before capping) is ALREADY below 10 --
    min() must keep the LOWER value, never "raise it" to 10 or miscalculate the
    other way (an off-by-one/inverted logic)."""
    citation = {
        "raw": "x",
        "year": None,
        "title": "x",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    verify_result = {"status": "HALLUCINATED", "semantic_score": None}
    result = qs.compute_quality_score(citation, verify_result, config=_default_config())

    # existence=0 (weight 0.35), completeness/format will be very low for an
    # almost-empty citation "x" -- the raw score is expected to already be < 10
    # before reaching the capping step.
    assert result["score"] is not None
    assert result["score"] <= 10
    print(f"test_hallucinated_with_already_low_score_not_double_penalized -- passed (score={result['score']})")


def test_verified_and_needs_verification_unaffected_by_cap():
    """A status OTHER THAN HALLUCINATED (VERIFIED, NEEDS_VERIFICATION) is not
    affected by the bug Q fix -- the score stays as before, never wrongly capped."""
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "year": "2020",
        "title": "Deep Learning for Text Classification",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    config = _default_config()

    verified_result = {"status": "VERIFIED", "semantic_score": 0.7}
    score_verified = qs.compute_quality_score(citation, verified_result, config=config)["score"]
    assert score_verified > 10, f"VERIFIED score should NOT be capped, got {score_verified}"

    needs_verif_result = {"status": "NEEDS_VERIFICATION", "semantic_score": None}
    score_needs = qs.compute_quality_score(citation, needs_verif_result, config=config)["score"]
    assert score_needs > 10, f"NEEDS_VERIFICATION score should NOT be capped, got {score_needs}"
    print(
        "test_verified_and_needs_verification_unaffected_by_cap -- passed "
        f"(VERIFIED={score_verified}, NEEDS_VERIFICATION={score_needs})"
    )


def test_suspicious_deliberately_not_capped():
    """DECISION (requirement item 2): SUSPICIOUS is NOT capped at 10 -- a
    SUSPICIOUS source DOES EXIST (its title matched on the real API), only the
    CITING SENTENCE doesn't semantically match the abstract (a "quotation
    accuracy" error, ENTIRELY DIFFERENT from HALLUCINATED's "citation accuracy"
    error in the Wager & Middleton framework). The existence weight (0.35)
    already pulls a SUSPICIOUS score clearly below VERIFIED without needing any
    extra hard cap."""
    citation = {
        "raw": 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.',
        "year": "2020",
        "title": "Deep Learning for Text Classification",
        "doi": None,
        "url": None,
        "style": "IEEE",
    }
    verify_result = {"status": "SUSPICIOUS", "semantic_score": 0.2}
    result = qs.compute_quality_score(citation, verify_result, config=_default_config())
    assert result["score"] > 10, (
        f"SUSPICIOUS should NOT be capped at 10 (source is real, only quotation accuracy is in "
        f"question) -- got {result['score']}"
    )
    print(f"test_suspicious_deliberately_not_capped -- passed (score={result['score']})")


if __name__ == "__main__":
    print("=== completeness_score() ===")
    test_completeness_all_fields_present()
    test_completeness_missing_doi_and_url_counts_as_one_missing_slot()
    test_completeness_missing_year_and_author()

    print("\n=== format_compliance_score() ===")
    test_format_ieee_clean_scores_high()
    test_format_apa_clean_scores_high()
    test_format_ieee_variant_and_connector_not_penalized()
    test_format_apa_ampersand_connector_not_penalized()
    test_format_missing_structure_scores_low()
    test_format_ignores_unreliable_style_label_takes_max()

    print("\n=== compute_quality_score() ===")
    test_compute_full_four_criteria()
    test_compute_excludes_none_criterion_from_numerator_and_denominator()
    test_compute_with_disabled_criterion_via_override()
    test_compute_all_disabled_returns_none_score()
    test_existence_score_unverifiable_is_none_not_zero()

    print("\n=== FIX bug Q: cap HALLUCINATED score at 10 ===")
    test_hallucinated_with_high_completeness_and_format_gets_capped()
    test_hallucinated_with_already_low_score_not_double_penalized()
    test_verified_and_needs_verification_unaffected_by_cap()
    test_suspicious_deliberately_not_capped()

    print("\nAll test_quality_score.py tests passed (17 pass).")
