# -*- coding: utf-8 -*-
"""
test_scope_cross_warning.py
=============================
[NEW ARCHITECTURE -- Phase 1] This file USED TO test a cross-scope UI warning
("N other claims were judged contradictory but lie outside the main audit
scope") -- a TEMPORARY patch for the scope-mismatch bug (the "Suspicious-
Passage Index" banner only counted intrinsic claims among flagged_claims, while
the "Show claims used for SC1/SC2" block counted across all claims).

Phase 1 fixed that bug AT THE ROOT: there are no more flagged_claims, and
D1/D2/the banner all SHARE a single MiniCheck call over ALL valid_claims --
architecturally, the 2 scopes ARE NOW ONE, so the cross-scope warning no longer
has any situation to trigger it (n_intrinsic_outside_sc2_scope is ALWAYS 0).
Confirmed experimentally on 13 essays (11 fixtures + 2 real theses) -- 0/13 had
a scope mismatch -- before removing the warning UI (see the implementation
report).

This file is KEPT (its meaning renamed, not the filename) to keep serving as
a REGRESSION GUARD for exactly that: if someone later accidentally splits the
2 scopes apart again (regressing to the old architecture), these tests will
CATCH it immediately (assert n_intrinsic_outside_sc2_scope == 0, assert the
cross-scope warning markup is gone from the HTML, assert the banner and the
score breakdown count the SAME claims on the REAL pipeline).

USAGE:
    python test_scope_cross_warning.py
"""

import os as _os_lab
_os_lab.environ.setdefault("CITATION_LAB", "1")   # 2F-2 task 0c: this test opens a measurement/testing page (development mode, 2F-1)
import io
import json
import os
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/


def _capture_real_context(essay_filename="report_01_good_match.md", criterion=""):
    """Runs the REAL pipeline through /report/scan to get the full context dict
    -- avoiding a fabricated fixture that could drift from the real template
    structure. Returns None if Ollama can't be reached."""
    import app as app_module

    if not app_module.ollama_is_reachable():
        return None

    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()
    essay_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_reports", essay_filename)
    with open(essay_path, "rb") as f:
        essay_bytes = f.read()

    resp = client.post(
        "/report/scan",
        data={"file": (io.BytesIO(essay_bytes), essay_filename), "criterion": criterion, "section": ""},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200

    upload_dir = app_module.UPLOAD_FOLDER
    report_jsons = sorted(
        (p for p in os.listdir(upload_dir) if p.endswith("_report.json")),
        key=lambda p: os.path.getmtime(os.path.join(upload_dir, p)),
    )
    with open(os.path.join(upload_dir, report_jsons[-1]), encoding="utf-8") as f:
        return json.load(f)


def test_no_scope_mismatch_on_real_pipeline_run():
    """Phase 1's main invariant: runs the REAL pipeline, confirms
    n_intrinsic_outside_sc2_scope == 0 -- if > 0, the 2 scopes have split apart
    again (a regression back to exactly the fixed bug)."""
    ctx = _capture_real_context(criterion="System design quality -- does the solution address scalability challenges?")
    if ctx is None:
        print("test_no_scope_mismatch_on_real_pipeline_run -- SKIPPED (Ollama not reachable)")
        return

    score = ctx["score"]
    assert score["n_intrinsic_outside_sc2_scope"] == 0, (
        f"Expected 0 (scopes unified in the new architecture), got "
        f"{score['n_intrinsic_outside_sc2_scope']} -- possible regression to the old "
        f"flagged_claims-scoped D2/SC2 logic."
    )
    print("test_no_scope_mismatch_on_real_pipeline_run -- passed (n_intrinsic_outside_sc2_scope == 0)")


def test_cross_scope_warning_markup_removed_from_template():
    """The cross-scope warning markup (.cross-scope-warning) has been removed from
    report_result.html -- confirms the template NO LONGER renders this class even
    when passed a simulated n_intrinsic_outside_sc2_scope > 0 (simulating a
    data-layer regression where the template must still be safe)."""
    import app as app_module
    from flask import render_template

    ctx = _capture_real_context()
    if ctx is None:
        print("test_cross_scope_warning_markup_removed_from_template -- SKIPPED (Ollama not reachable)")
        return

    ctx["score"] = dict(ctx["score"])
    ctx["score"]["n_intrinsic_outside_sc2_scope"] = 5  # simulates a data-layer regression

    with app_module.app.test_request_context():
        html = render_template("report_result.html", **ctx)
    assert "cross-scope-warning" not in html, (
        "The cross-scope-warning markup was intentionally removed from report_result.html "
        "in Giai Doan 1 -- it should not render even if the backend value were nonzero."
    )
    print("test_cross_scope_warning_markup_removed_from_template -- passed")


def test_banner_and_score_breakdown_count_the_same_claims():
    """Confirms DIRECTLY (not inferred via n_intrinsic_outside_sc2_scope) that the
    "Suspicious-Passage Index" banner and the "Show claims used for SC1/SC2"
    block count over the SAME claim set: the number of claims with a non-"ok"
    status in result["retrieval"] (the banner's source) must equal the number of
    unsupported+intrinsic claims in sc1_sc2_claim_details (the score breakdown's
    source)."""
    ctx = _capture_real_context()
    if ctx is None:
        print("test_banner_and_score_breakdown_count_the_same_claims -- SKIPPED (Ollama not reachable)")
        return

    banner_flagged = sum(1 for r in ctx["retrieval"] if r["status"] in ("unsupported", "intrinsic"))
    breakdown_flagged = sum(
        1 for cd in ctx["score"]["sc1_sc2_claim_details"]
        if not cd["excluded_subjective"] and cd["hallucination_type"] in ("intrinsic",) or
           (not cd["excluded_subjective"] and cd["supported"] is False and cd["hallucination_type"] != "intrinsic")
    )
    assert banner_flagged == breakdown_flagged, (
        f"Banner counts {banner_flagged} flagged claim(s) but score breakdown counts {breakdown_flagged} -- "
        "the two sections must describe the exact same set now."
    )
    # NOTE: does NOT compare against ctx["summary"]["unsupported"]+["intrinsic"] here --
    # that summary is measured over "escalated" CHUNKS (several claims may point at the same chunk,
    # and the summary counts that chunk only once), while banner_flagged/breakdown_flagged above
    # count PER CLAIM -- a different unit of measure, so this difference is STRUCTURAL, not
    # a scope mismatch (the problem this file guards against).
    print(f"test_banner_and_score_breakdown_count_the_same_claims -- passed "
          f"(both count {banner_flagged} flagged claim(s))")


if __name__ == "__main__":
    # 2F-2 task 0b: all 3 tests run the REAL pipeline through /report/scan (the old /report flow — pipeline 3, whose
    # D1/D2 formulas are retired) -> only run when RUN_LEGACY_REPORT_TESTS=1.
    if os.environ.get("RUN_LEGACY_REPORT_TESTS") != "1":
        print("test_scope_cross_warning.py: SKIPPED — belongs to the old /report flow (pipeline 3); set RUN_LEGACY_REPORT_TESTS=1 to run it")
        raise SystemExit(0)
    test_no_scope_mismatch_on_real_pipeline_run()
    test_cross_scope_warning_markup_removed_from_template()
    test_banner_and_score_breakdown_count_the_same_claims()
    print("\nAll test_scope_cross_warning.py tests passed.")
