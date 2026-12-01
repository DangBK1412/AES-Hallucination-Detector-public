# -*- coding: utf-8 -*-
"""2F-1: user mode (the default) / development mode (CITATION_LAB=1), and «lookup off = 0 network requests».
    python test_user_mode.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/

import app as app_module  # noqa: E402
from tests import net_guard  # noqa: E402

client = app_module.app.test_client()
app_module.app.config["TESTING"] = True
LAB_PATHS = ["/review", "/review/abc", "/review2d1", "/review2d6", "/review2c5", "/reviewp2p", "/verify2e", "/report",
             "/compliance", "/compliance/abc"]


def _with_env(value):
    old = os.environ.get("CITATION_LAB")
    if value is None:
        os.environ.pop("CITATION_LAB", None)
    else:
        os.environ["CITATION_LAB"] = value
    return old


def _restore(old):
    if old is None:
        os.environ.pop("CITATION_LAB", None)
    else:
        os.environ["CITATION_LAB"] = old


def test_user_mode_hides_lab_routes():
    old = _with_env(None)
    try:
        r = client.get("/?lang=en")                       # 3B-4: "/" is the unified UI; 3C: English mode
        assert r.status_code == 200 and "<h1>Upload an essay to check its references</h1>" in r.get_data(as_text=True), r.status_code
        r = client.get("/?lang=vi")                       # 3C: the default / Vietnamese mode
        assert r.status_code == 200 and "<h1>Tải bài lên để kiểm tài liệu tham khảo</h1>" in r.get_data(as_text=True)
        for p in ("/check", "/check/template", "/check/abc"):  # 3B-4: /check/* redirects to "/"
            r = client.get(p)
            assert r.status_code == 302 and r.headers["Location"].endswith("/"), (p, r.status_code, r.headers.get("Location"))
        assert client.get("/scan").status_code == 404     # the old /scan page only exists in development mode
        for p in LAB_PATHS:
            assert client.get(p).status_code == 404, p
        assert client.post("/scan").status_code == 404
        assert client.post("/report/scan").status_code == 404
        assert client.post("/review/scan").status_code == 404
        html = client.get("/?lang=en").get_data(as_text=True)
        assert "Report Grading" not in html and "Citation Verification" not in html
        assert "Only the title, authors and DOI of each source are sent to Crossref and arXiv for lookup; the essay text is never sent." in html
        html = client.get("/?lang=vi").get_data(as_text=True)
        assert "Chỉ tên tài liệu, tác giả và DOI của từng nguồn được gửi tới Crossref và arXiv để tra; nội dung bài không được gửi đi." in html
        assert client.get("/rubric").status_code == 200
        assert client.get("/static/style.css").status_code == 200
    finally:
        _restore(old)
    print("test_user_mode_hides_lab_routes -- passed")


def test_lab_mode_keeps_all_routes():
    old = _with_env("1")
    try:
        assert client.get("/").status_code == 200
        assert client.get("/scan").status_code == 200     # 3B-4: the old /scan page at GET /scan
        for p in ("/review", "/report", "/compliance"):
            assert client.get(p).status_code in (200, 302), p
        for p in ("/review2d1", "/review2d6", "/review2c5", "/reviewp2p", "/verify2e"):   # 3D: the labeling pages were removed from release/1.0
            assert client.get(p).status_code == 404, p
        assert "Report Grading" in client.get("/check").get_data(as_text=True)
    finally:
        _restore(old)
    print("test_lab_mode_keeps_all_routes -- passed")


def test_offline_citation_numbers_zero_network():
    """Lookup off: citation_numbers on a PDF with a reference list -> 0 outbound connection attempts (including
    doi.org/URLs and the HuggingFace Hub when loading an already-cached SBERT); the result spells out what wasn't checked."""
    from checker import one_step_check as osc
    pdf = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
    with net_guard.block_external() as attempts:
        out = osc.citation_numbers(pdf, use_crossref=False)
    assert attempts == [], attempts
    assert out["error"] is None and out["n"] > 0, out
    assert out["use_crossref"] is False and "không kiểm được" in out["offline_unchecked"]
    print(f"test_offline_citation_numbers_zero_network -- passed ({out['n']} entries, 0 network requests)")


def test_offline_verify_skips_link_check():
    import verifier
    calls = []
    orig = verifier.check_link_alive
    verifier.check_link_alive = lambda url: calls.append(url) or True
    try:
        from text_similarity import TextSimilarityChecker
        with net_guard.block_external() as attempts:
            r = verifier.verify_citation({"title": "Một tiêu đề", "doi": "10.1000/xyz", "raw": "A (2020). Một tiêu đề."},
                                         TextSimilarityChecker(), use_crossref=False)
        assert calls == [] and attempts == [], (calls, attempts)
        assert r["link_ok"] is None and r["checked_url"] is None and r["status"] == "UNVERIFIABLE"
    finally:
        verifier.check_link_alive = orig
    print("test_offline_verify_skips_link_check -- passed")


def test_sbert_offline_even_with_stale_hf_registry():
    """huggingface_hub fetches its «agent harnesses registry» at most once every 24 hours (even with local_files_only) —
    the first run of the day used to get its connection to huggingface.co caught by the guard. Simulates an expired
    registry cache: loading SBERT still makes 0 network requests."""
    from huggingface_hub.utils import _detect_agent as da
    from text_similarity import TextSimilarityChecker
    orig_read, orig_reg = da._read_cached_registry, getattr(da, "_registry", None)
    da._read_cached_registry = lambda path, max_age=None: None
    da._registry = None
    try:
        with net_guard.block_external() as attempts:
            TextSimilarityChecker()
        assert attempts == [], attempts
    finally:
        da._read_cached_registry, da._registry = orig_read, orig_reg
    print("test_sbert_offline_even_with_stale_hf_registry -- passed")


def test_guard_detects_external():
    import socket
    with net_guard.block_external() as attempts:
        try:
            socket.create_connection(("api.crossref.org", 443), timeout=1)
        except OSError:
            pass
    assert attempts and attempts[0][1] == "api.crossref.org"
    print("test_guard_detects_external -- passed")


if __name__ == "__main__":
    test_user_mode_hides_lab_routes()
    test_lab_mode_keeps_all_routes()
    test_guard_detects_external()
    test_sbert_offline_even_with_stale_hf_registry()
    test_offline_verify_skips_link_check()
    test_offline_citation_numbers_zero_network()
    print("\nAll test_user_mode.py tests passed.")
