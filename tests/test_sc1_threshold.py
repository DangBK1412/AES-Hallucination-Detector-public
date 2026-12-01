# -*- coding: utf-8 -*-
"""
test_sc1_threshold.py
=======================
A regression for the DECISION on calibrating the D1/SC1 threshold
(_compute_criterion_score() in run_pipeline_3.py): after trying to calibrate it on
13 essays (11 fixtures + 2 real student theses) and finding r OVERLAPPING between
good/poor essays (no essay reached 0.7, a "good" essay scored lower than the
"unsupported_claims" essay), it was DECIDED TO KEEP 0.7 rather than force another
number that would be equally unfounded -- see the calibration report +
aes_current_state.md section "Known gap 2".

[NEW ARCHITECTURE -- Phase 1, moving to a full fixed dimension] Updated the call
site to match the new function signature (dropped the flagged_claims parameter,
fully removed from _compute_criterion_score() -- see run_pipeline_3.py and the
Phase 1 implementation report). D1's way of computing r is UNCHANGED (still the
supported ratio over valid_claims), so the insight about the r distribution / the
decision to keep the 0.7 threshold here STILL HOLDS, unaffected by D2's (SC2's)
architecture change.

This test does NOT confirm 0.7 is "right" (there's no evidence for that) -- it
only locks in the CURRENT BEHAVIOR (including the decision NOT to change it) to
prevent a regression if someone later changes the threshold/logic by accident
without going back through the calibration process.

USAGE:
    python test_sc1_threshold.py
"""


def _with_patched_attr(obj, name, value):
    class _Ctx:
        def __enter__(self):
            self.old = getattr(obj, name)
            setattr(obj, name, value)
            return self

        def __exit__(self, *exc):
            setattr(obj, name, self.old)
            return False

    return _Ctx()


def _make_mc_results(claims, n_supported):
    """claims[:n_supported] get supported=True, the rest False."""
    return [
        {"claim": c, "supported": i < n_supported, "confidence": 0.9, "flagged_for_logic_checker": i >= n_supported}
        for i, c in enumerate(claims)
    ]


def _run_with_fixed_support(claims, n_supported):
    import run_pipeline_3 as rp3

    def _fake_minicheck(valid_claims, content_sections, evidence_docs=None):
        return _make_mc_results(valid_claims, n_supported)

    retrieval_by_claim = {
        c: {"claim": c, "top_chunk": {"text": "dummy evidence", "score": 5.0}, "reason": "", "low_score": False}
        for c in claims
    }

    with _with_patched_attr(rp3, "check_feedback_against_essay", _fake_minicheck), \
         _with_patched_attr(rp3, "MINICHECK_AVAILABLE", True):
        return rp3._compute_criterion_score(
            claims=claims, retrieval_by_claim=retrieval_by_claim,
            content_sections=[], z3_checks=[],
        )


def test_sc1_status_true_at_and_above_0_7():
    claims = [f"claim {i}" for i in range(10)]
    score = _run_with_fixed_support(claims, n_supported=7)  # r = 0.7 exactly
    assert score["sc1_ratio"] == 0.7
    assert score["sc1_status"] == "true", "r=0.7 (the threshold itself) should count as TRUE (>=, not >)"
    print("test_sc1_status_true_at_and_above_0_7 -- passed (r=0.7 -> true)")


def test_sc1_status_false_just_below_0_7():
    claims = [f"claim {i}" for i in range(10)]
    score = _run_with_fixed_support(claims, n_supported=6)  # r = 0.6
    assert score["sc1_ratio"] == 0.6
    assert score["sc1_status"] == "false"
    print("test_sc1_status_false_just_below_0_7 -- passed (r=0.6 -> false)")


def test_sc1_status_undetermined_below_min_claims():
    claims = [f"claim {i}" for i in range(4)]  # < 5 valid claims -> undetermined regardless of r
    score = _run_with_fixed_support(claims, n_supported=4)  # r would be 1.0 if it counted
    assert score["sc1_ratio"] == 1.0
    assert score["sc1_status"] == "undetermined", (
        "Fewer than 5 valid claims should give 'undetermined' even if the raw ratio would clear 0.7 -- "
        "the min-claims guard exists so a tiny sample doesn't produce a confident-looking badge."
    )
    print("test_sc1_status_undetermined_below_min_claims -- passed")


def test_score_uses_continuous_r_not_the_threshold():
    """Restating an important invariant: sc1_status (the badge) and the score
    value are 2 SEPARATE paths -- changing the threshold must NEVER affect
    score_0_10, only sc1_status. Confirmed with an SC2=TRUE, SC3=TRUE case (the
    [3,10] table) with r=0.6 (below the threshold, badge=false) still scoring by
    the formula 3+7r, with no "floor" at any value tied to 0.7."""
    import run_pipeline_3 as rp3

    claims = [f"claim {i}" for i in range(10)]

    def _fake_minicheck(valid_claims, content_sections, evidence_docs=None):
        return _make_mc_results(valid_claims, n_supported=6)  # r=0.6, below threshold

    # low_score=True for EVERY claim -- an unsupported claim gets classified as
    # "extrinsic" (no evidence, not "intrinsic"/contradictory) by
    # classify_hallucination_type(), keeping D2/SC2=TRUE for this case (the
    # test's purpose is to check the score formula, not D2's behavior).
    retrieval_by_claim = {
        c: {"claim": c, "top_chunk": {"text": "dummy", "score": 5.0}, "reason": "low score", "low_score": True}
        for c in claims
    }
    z3_checks = [{"criterion": "n_chapters", "verdict": "confirmed", "observed_value": 6}]

    with _with_patched_attr(rp3, "check_feedback_against_essay", _fake_minicheck), \
         _with_patched_attr(rp3, "MINICHECK_AVAILABLE", True):
        score = rp3._compute_criterion_score(
            claims=claims, retrieval_by_claim=retrieval_by_claim,
            content_sections=[], z3_checks=z3_checks,
        )

    assert score["sc1_status"] == "false"
    assert score["sc2_status"] is True and score["sc3_status"] is True
    expected = round(3 + 7 * 0.6, 2)
    assert score["score_0_10"] == expected, f"Expected 3+7*0.6={expected}, got {score['score_0_10']}"
    print(f"test_score_uses_continuous_r_not_the_threshold -- passed (badge=false but score={score['score_0_10']} "
          f"still follows 3+7r, unaffected by the threshold)")


if __name__ == "__main__":
    test_sc1_status_true_at_and_above_0_7()
    test_sc1_status_false_just_below_0_7()
    test_sc1_status_undetermined_below_min_claims()
    test_score_uses_continuous_r_not_the_threshold()
    print("\nAll test_sc1_threshold.py tests passed.")
