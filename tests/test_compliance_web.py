# -*- coding: utf-8 -*-
"""
test_compliance_web.py -- the /compliance page.

A DRIFT guard: for the same PDF, the web path (POST /compliance/scan -> thread -> /compliance/<id>/result.json) and the eval
script (checker.compliance_checks_v1.run_all) must give IDENTICAL RESULTS, finding by finding (comparing the whole JSON,
not just the status).
Plus: the page has every clause_id, the 4 counts, the HEAVY block with the verbatim sanction, no total score; a PDF with
no text layer -> a clear message, NO findings at all; the Markdown/HTML export has the same content.

    python test_compliance_web.py
"""
import os as _os_lab
_os_lab.environ.setdefault("CITATION_LAB", "1")   # 2F-2 task 0c: this test opens a measurement/testing page (development mode, 2F-1)
import contextlib
import io
import json
import re
import sys
import time
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-06: a temporary, self-cleaning upload folder; never writes to the real uploads/
import app as app_module  # noqa: E402
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import doc_type as dt  # noqa: E402
from checker import stream_profile_loader as spl  # noqa: E402

SEEDED = ROOT / "tests" / "fixtures" / "seeded"
GOLDEN = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
client = app_module.app.test_client()
app_module.app.config["TESTING"] = True


def _post(path, name=None, stream=None):
    data = open(path, "rb").read()
    form = {"file": (io.BytesIO(data), name or Path(path).name)}
    if stream is not None:
        form["stream"] = stream
    resp = client.post("/compliance/scan", data=form, content_type="multipart/form-data")
    assert resp.status_code == 302, resp.status_code
    return resp.headers["Location"].rstrip("/").split("/")[-1]


def _wait(job_id, timeout=400):
    t0, seen = time.time(), []
    while time.time() - t0 < timeout:
        s = client.get(f"/compliance/{job_id}/status").get_json()
        seen.append(s)
        if s["status"] not in ("queued", "running"):
            return s, seen
        time.sleep(0.5)
    raise AssertionError("the job didn't finish within the wait time")


@contextlib.contextmanager
def _corpus_entry(pdf, stream):
    """2026-11-06 fix: this test used to rely on the hash of a REAL essay in uploads/ listed in eval/corpus_doc_type.json
    (the file is lost, not recoverable). It now TEMPORARILY adds a FAKE entry for a self-authored fixture to the lookup
    table (in memory only, never writing the real corpus file) to test exactly the branch «an essay in the dataset ->
    always uses its eval_stream»."""
    from checker import feedback_store as fs
    saved = dt.registry
    fake = {fs.report_key(pdf): {"name": "fixture-tu-soan", "doc_type": "báo cáo môn học", "doc_type_source": "test",
                                 "eval_stream": stream, "eval_stream_source": "test", "cover_evidence": ""}}
    dt.registry = lambda: {**saved(), **fake}
    try:
        yield
    finally:
        dt.registry = saved


def _norm(findings):
    return json.dumps(findings, ensure_ascii=False, sort_keys=True)


def test_parity_web_vs_eval_script():
    """Round 33b, task 2: /compliance now runs through run_all(rubric_path=...) for the CHOSEN stream (defaulting to the
    thesis stream when nothing is chosen, EXCEPT an essay matching corpus_doc_type.json by content hash — e.g. the WPS
    golden sample is TEMPORARILY assigned to the course stream via _corpus_entry, so it automatically uses the course
    stream, ignoring that no stream was chosen on the form). The 'direct' comparison must use EXACTLY that rubric_path
    (no longer the parameterless cc.run_all(pdf) as before — the /compliance finding count went from 58 to 65 for essays
    with NO corpus hash match, because 7 'unverifiable' criteria hidden on the legacy path became visible, see the
    changes file)."""
    from checker import feedback_store as fs
    cases = [SEEDED / "base.pdf", SEEDED / "no_intext_citations.pdf", SEEDED / "cover_labor_spelling.pdf", SEEDED / "reflist_unparsable.pdf",
             GOLDEN]
    with _corpus_entry(GOLDEN, dt.STREAM_COURSE):
        assert dt.lookup(fs.report_key(GOLDEN))["eval_stream"] == dt.STREAM_COURSE
        _parity(cases)
    print("test_parity_web_vs_eval_script -- passed")


def _parity(cases):
    from checker import feedback_store as fs
    for pdf in cases:
        job = _post(pdf)
        s, seen = _wait(job)
        assert s["status"] == "done", (pdf.name, s)
        # round 33b: _run_job now also calls _resolve_stream() (reads the hash + doc_type_detect) before setting "running" -- the
        # job can finish within 1 poll cycle (0.5s) WITHOUT ever exposing the "running" state (measured: 2 polls,
        # "queued" then straight to "done") -- not a bug, just faster than the poll window. ≤2 polls are accepted like 1.
        assert any(x["status"] == "running" and x.get("step") for x in seen) or len(seen) <= 2, "no progress seen"
        web = client.get(f"/compliance/{job}/result.json").get_json()["findings"]
        entry = dt.lookup(fs.report_key(pdf))
        expected_stream = entry["eval_stream"] if entry else dt.STREAM_THESIS
        direct = cc.run_all(pdf, rubric_path=spl.rubric_path_for_stream(expected_stream))
        assert _norm(web) == _norm(direct), f"{pdf.name}: the web path differs from the eval script (stream {expected_stream})"
        html = client.get(f"/compliance/{job}").get_data(as_text=True)
        body = [f for f in direct if not f["clause_id"].startswith("CAP-")]
        for f in body:
            assert cc.label(f) in html, f"{pdf.name}: trang thieu {cc.label(f)}"
        counts = {st: sum(1 for f in body if f["status"] == st) for st in ("đạt", "không đạt", "không áp dụng", "không kiểm được")}
        for st, n in counts.items():
            assert re.search(rf"<b>{n}</b>", html), f"{pdf.name}: thieu con so {st}={n}"
        assert not re.search(r"\d+\s*/\s*10\b", html) and "score" not in html.lower(), "the page must not have a total score"
        md = client.get(f"/compliance/{job}/export.md").get_data(as_text=True)
        eh = client.get(f"/compliance/{job}/export.html").get_data(as_text=True)
        for f in body:
            assert f"`{cc.label(f)}`" in md, f"md thieu {cc.label(f)}"
            assert cc.label(f) in eh, f"html export thieu {cc.label(f)}"
        if pdf.name == "no_intext_citations.pdf":
            assert "không được duyệt để bảo vệ" in html and "Chế tài (nguyên văn)" in html, "missing the HEAVY block + sanction"
            assert html.index("Vi phạm NẶNG") < html.index("Mức: bắt buộc"), "the HEAVY block must be at the top"
        if pdf.name == "reflist_unparsable.pdf":
            assert "Chưa kiểm được" in html and "CAP-REFLIST-PARSE" in html
        assert "🔸" in html and "mức độ do DỰ ÁN suy đoán" in html
        print(f"  parity OK: {pdf.name} ({len(direct)} findings, stream {expected_stream})")


def _scanned_pdf(src, dst):
    doc = fitz.open(str(src))
    out = fitz.open()
    for page in doc:
        pix = page.get_pixmap(dpi=60)
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, pixmap=pix)
    out.save(str(dst))


def test_no_text_layer_stops_without_findings(tmp=Path(UPLOADS) / "_scanned_test.pdf"):
    _scanned_pdf(SEEDED / "base.pdf", tmp)
    try:
        job = _post(tmp, "scan.pdf")
        s, _ = _wait(job, 120)
        assert s["status"] == "no_text_layer", s
        assert "KHÔNG phải kết luận" in s["message"]
        assert client.get(f"/compliance/{job}/result.json").status_code == 404
        html = client.get(f"/compliance/{job}").get_data(as_text=True)
        assert "không có lớp chữ" in html and "Không có kết quả “vi phạm” nào" in html
        assert "không đạt" not in html and "STRUCT13" not in html and "FMT-" not in html, "must return no finding at all"
        assert client.get(f"/compliance/{job}/export.md").status_code == 302
        print("test_no_text_layer_stops_without_findings -- passed")
    finally:
        tmp.unlink(missing_ok=True)


def test_non_pdf_rejected():
    resp = client.post("/compliance/scan", data={"file": (io.BytesIO(b"# x"), "a.md")}, content_type="multipart/form-data",
                       follow_redirects=True)
    assert "Chỉ kiểm tra được tệp PDF" in resp.get_data(as_text=True)
    print("test_non_pdf_rejected -- passed")


def test_stream_override_notice_shown():
    """Round 33 '2A-2', task 0: choosing a stream different from a dataset essay's eval_stream -> the result page must
    report CLEARLY that it was overridden, never switch silently. The WPS golden sample is TEMPORARILY given
    eval_stream='báo cáo/đồ án môn học' (_corpus_entry), and 'paper CNTT' is chosen."""
    with _corpus_entry(GOLDEN, dt.STREAM_COURSE):
        job = _post(GOLDEN, stream="paper CNTT")
        s, _ = _wait(job)
        assert s["status"] == "done"
        html = client.get(f"/compliance/{job}").get_data(as_text=True)
    assert "Bạn chọn luồng" in html and "đã được xếp luồng" in html and "báo cáo/đồ án môn học" in html
    print("test_stream_override_notice_shown -- passed")


def test_stream_selection_changes_criteria():
    """Round 33b, task 2: the same PDF, two different streams chosen -> two different criterion lists, exactly per the
    matching rubric. Uses base.pdf (NOT matching corpus_doc_type.json) so the choice on the form really takes effect."""
    pdf = SEEDED / "base.pdf"
    job_thesis = _post(pdf, stream=dt.STREAM_THESIS)
    job_course = _post(pdf, stream=dt.STREAM_COURSE)
    s1, _ = _wait(job_thesis)
    s2, _ = _wait(job_course)
    assert s1["status"] == "done" and s2["status"] == "done"
    f1 = client.get(f"/compliance/{job_thesis}/result.json").get_json()["findings"]
    f2 = client.get(f"/compliance/{job_course}/result.json").get_json()["findings"]
    ids1 = {(f["clause_id"], f.get("sub")) for f in f1}
    ids2 = {(f["clause_id"], f.get("sub")) for f in f2}
    assert ids1 != ids2, "two streams must give two different criterion sets"
    assert ("STRUCT-01", None) in ids1 and ("STRUCT-01", None) not in ids2, "STRUCT-01 only exists in the thesis stream"
    html1 = client.get(f"/compliance/{job_thesis}").get_data(as_text=True)
    html2 = client.get(f"/compliance/{job_course}").get_data(as_text=True)
    assert dt.STREAM_THESIS in html1 and dt.STREAM_COURSE in html2, "the result page must state which stream is in use"
    assert "tham chiếu QĐ 2020" in html2, "the course stream must attach a disclaimer on the page"
    print("test_stream_selection_changes_criteria -- passed")


if __name__ == "__main__":
    test_no_text_layer_stops_without_findings()
    test_non_pdf_rejected()
    test_parity_web_vs_eval_script()
    test_stream_override_notice_shown()
    test_stream_selection_changes_criteria()
    print("\nAll test_compliance_web.py tests passed.")
