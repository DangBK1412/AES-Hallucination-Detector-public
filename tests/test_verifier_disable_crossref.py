# -*- coding: utf-8 -*-
"""
Tests the option to turn off CrossRef/arXiv/Google Scholar (round "2A-2b", task 7) -- verify_citation(use_crossref=False)
makes NO network calls (no real TextSimilarityChecker needed), returns status="UNVERIFIABLE" --
quality_score.existence_score() maps it to None, automatically dropping it from the total score (not counted as 0),
matching the "not counted in the score" requirement.
    python test_verifier_disable_crossref.py
"""
from verifier import verify_all, verify_citation
import quality_score as qs

CITATION = {"raw": "Devlin, J., Chang, M., Lee, K., & Toutanova, K. (2019). BERT: Pre-training of deep "
                   "bidirectional transformers. arXiv.", "title": "BERT: Pre-training of deep bidirectional transformers",
            "year": "2019", "doi": None, "url": None, "context_sentence": None}


def test_use_crossref_false_no_network_unverifiable():
    r = verify_citation(CITATION, checker=None, use_crossref=False)  # checker=None -- doesn't load SBERT, not needed since Step D is never reached
    assert r["status"] == "UNVERIFIABLE", r
    assert r["best_match"] is None and r["semantic_score"] is None
    assert "Đã tắt" in r["explanation"]
    print("test_use_crossref_false_no_network_unverifiable: pass")


def test_existence_excluded_not_zero():
    r = verify_citation(CITATION, checker=None, use_crossref=False)
    assert qs.existence_score(r) is None, "UNVERIFIABLE must be dropped from the score (None), not 0"
    score = qs.compute_quality_score(CITATION, r)
    assert score["breakdown"]["existence"]["value"] is None
    # completeness/format are still computed normally (no network needed) -- turning crossref off does NOT lose these 2 criteria
    assert score["breakdown"]["completeness"]["value"] is not None
    assert score["breakdown"]["format"]["value"] is not None
    print("test_existence_excluded_not_zero: pass")


def test_verify_all_passes_flag_through():
    results = verify_all([CITATION], checker=None, use_crossref=False)
    assert len(results) == 1 and results[0]["status"] == "UNVERIFIABLE"
    print("test_verify_all_passes_flag_through: pass")


def test_default_still_uses_crossref_flag_true():
    """use_crossref not passed -- the default MUST be True (keeps the old behavior, unchanged for older code calling
    verify_citation() that doesn't know about this parameter)."""
    import inspect
    assert inspect.signature(verify_citation).parameters["use_crossref"].default is True
    assert inspect.signature(verify_all).parameters["use_crossref"].default is True
    print("test_default_still_uses_crossref_flag_true: pass")


if __name__ == "__main__":
    test_use_crossref_false_no_network_unverifiable()
    test_existence_excluded_not_zero()
    test_verify_all_passes_flag_through()
    test_default_still_uses_crossref_flag_true()
    print("\nAll test_verifier_disable_crossref.py tests passed.")
