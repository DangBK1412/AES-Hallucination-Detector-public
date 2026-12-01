# -*- coding: utf-8 -*-
"""
test_score_ui.py  (REWRITTEN 2026-09-25: new contract = NO score shown anywhere)
=====================================================================================
This file used to assert that a 0-10 score (SC1/SC2/SC3) WAS present in the /report/scan context. Project owner's
decision (2026-09-25): the final product is an ISSUE LIST, with no total number anywhere -- the 0-10 scale, D1/D2/D3, and the
"Suspicious-Passage Index" (%) are removed from the UI and context. This test guards the NEW contract:

1. test_context_has_no_score            -- /report/scan context (file <id>_report.json) has no "score" key, and summary has no
                                            "similarity_index".
2. test_template_has_no_score_markup    -- rendering report_result.html from a real context, even when "score" is DELIBERATELY
                                            injected into the context: no score/D1/D2/D3/"/ 10"/percentage-circle markup; the
                                            "Automated comment -- not verified" label IS present.

Runs the REAL pipeline through /report/scan (needs Ollama + MongoDB + MiniCheck + Z3); SKIPS if Ollama is unreachable.

    python test_score_ui.py
"""
import os as _os_lab
_os_lab.environ.setdefault("CITATION_LAB", "1")   # 2F-2 task 0c: this test opens the dev/measurement page (dev mode, 2F-1)
import io
import json
import os

import verifier as _verifier_mod  # noqa: F401
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: temporary uploads folder, self-cleaning; does not write to the real uploads/

_CTX = None


def _capture():
    global _CTX
    import app as app_module
    if _CTX is not None:
        return _CTX
    if not app_module.ollama_is_reachable():
        return None
    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()
    essay = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_reports", "report_01_good_match.md")
    with open(essay, "rb") as f:
        data = f.read()
    resp = client.post("/report/scan", data={"file": (io.BytesIO(data), "report_01_good_match.md"), "criterion": "", "section": ""},
                       content_type="multipart/form-data")
    assert resp.status_code == 200, resp.status_code
    up = app_module.UPLOAD_FOLDER
    js = sorted((p for p in os.listdir(up) if p.endswith("_report.json")), key=lambda p: os.path.getmtime(os.path.join(up, p)))
    with open(os.path.join(up, js[-1]), encoding="utf-8") as f:
        _CTX = json.load(f)
    return _CTX


def test_context_has_no_score():
    ctx = _capture()
    if ctx is None:
        print("test_context_has_no_score -- SKIPPED (Ollama not reachable)")
        return
    assert "score" not in ctx, "context must not contain 'score' (the 0-10/D1/D2/D3 score was removed from the web UI)"
    assert "similarity_index" not in ctx["summary"], "summary must not contain the overall % figure"
    print("test_context_has_no_score -- passed")


FORBIDDEN = ["score-banner", "score-breakdown", "Score breakdown", "Criterion Score", "SC1", "SC2", "SC3", "/ 10", "similarity-pct",
             "similarity-circle"]


def test_template_has_no_score_markup():
    import app as app_module
    from flask import render_template
    ctx = _capture()
    if ctx is None:
        print("test_template_has_no_score_markup -- SKIPPED (Ollama not reachable)")
        return
    poisoned = dict(ctx, score={"score_0_10": 7, "sc1_ratio": 0.8, "sc2_status": True, "sc3_status": True, "score_band": "3-10"})
    for label, c in (("real context", ctx), ("context with score injected", poisoned)):
        with app_module.app.test_request_context():
            html = render_template("report_result.html", **c)
        bad = [t for t in FORBIDDEN if t in html]
        assert not bad, f"{label}: score markup still present: {bad}"
        assert "Nhận xét tự động — chưa kiểm chứng" in html, "missing the labeled automated-comment block"
        if c.get("minicheck"):
            assert "feedback_map" in c and c["feedback_map"]["sentences"], "context is missing feedback_map"
            assert "↳" in html, "the MiniCheck label must sit right below the comment sentence (feedback_map)"
    print("test_template_has_no_score_markup -- passed")


if __name__ == "__main__":
    test_context_has_no_score()
    test_template_has_no_score_markup()
    print("\nAll test_score_ui.py tests passed (or skipped if Ollama unreachable).")
