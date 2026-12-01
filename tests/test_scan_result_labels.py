# -*- coding: utf-8 -*-
"""3A-2 task 1 + 2E: the /scan result page (templates/result.html, a LAB page) shows the right label for EVERY status —
UNVERIFIABLE no longer falls into the "Verified" branch, NOT_FOUND has its own label; the summary bar has NOT_FOUND
and UNVERIFIABLE counters; a tag notes an author/year mismatch. Only renders the template with fake data, no
lookup, no PDF reading.
    python eval/test_scan_result_labels.py
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/
os.environ.setdefault("CITATION_LAB", "1")
import app as app_module  # noqa: E402

LABELS = {
    "VERIFIED": "Verified",
    "SUSPICIOUS": "Needs review",
    "NEEDS_VERIFICATION": "Needs manual check",
    "NOT_FOUND": "Không tìm thấy – cần kiểm tay",
    "HALLUCINATED": "Bịa / sai lệch với bản ghi thật",
    "UNVERIFIABLE": "Không kiểm được",
}


def _result(status, i, aym=None):
    return {"id": f"#P{i}", "year": "2020", "similarity": 0.5, "raw": f"Example raw {i}", "status": status,
            "explanation": f"lý do {status}", "in_body_label": None, "quality_score": None, "quality_breakdown": None,
            "best_match": {"title": f"Example candidate {i}", "source": "CrossRef", "url": None},
            "checked_url": None, "link_ok": None,
            "author_year_match": aym or {"author": None, "year": None, "candidate_author": None, "candidate_year": None}}


def test_every_status_label():
    results = [_result(s, i) for i, s in enumerate(LABELS, 1)]
    results[3]["author_year_match"] = {"author": False, "year": True, "candidate_author": "Smithson",
                                       "candidate_year": 2020}
    summary = {"total": len(results), "verified": 1, "suspicious": 1, "needs_verification": 1, "hallucinated": 1,
               "not_found": 1, "unverifiable": 1}
    with app_module.app.test_request_context("/"):
        html = app_module.render_template("result.html", filename="example.pdf", results=results, summary=summary,
                                          reflist_summary=None, elapsed_seconds=0.1, stage_breakdown=[])
    stamps = re.findall(r'<span class="stamp (\w+)">\s*(.*?)\s*</span>', html, re.DOTALL)
    got = {s: " ".join(t.split()) for s, t in stamps}
    assert got == LABELS, got
    assert 'summary-pill orange' in html and 'summary-pill grey' in html
    pills = dict((lab.strip(), num) for num, lab in
                 re.findall(r'<span class="num">(\d+)</span>\s*<span class="label">([^<]+)</span>', html))
    assert pills.get("Không tìm thấy – cần kiểm tay") == "1" and pills.get("Không kiểm được") == "1", pills
    assert "lệch ✘" in html and "bản ghi: Smithson" in html
    print("correct labels for all 6 statuses; NOT_FOUND / UNVERIFIABLE counters; author-mismatch tag + the record's value -- pass")


if __name__ == "__main__":
    test_every_status_label()
    print("test_scan_result_labels: all pass")
