# -*- coding: utf-8 -*-
"""
Tests the /check page (stage 2C-1, the one-step flow) via the Flask test client, with Ollama:
uploads a rubric (a copy of the xlsx fixture with its own content -> a new file hash, no reviewer version -> the
machine interprets it) + a PDF report -> results per row, a page header "Rubric do máy tự hiểu, chưa có người duyệt"
(machine-interpreted rubric, not yet reviewed); editing the interpretation of 1 row -> a new interpretation version
(append-only log, round-trip check), ONLY that row reruns; rerunning the same rubric file -> reuses the saved
interpretation (edits included); a failed round-trip check -> reported on screen, not saved.
Saves interpretations to a TEMP FOLDER (never touches the real feedback/).
    python test_check_web.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/
# 3B-4: /check is now a LAB page (user mode redirects /check to the unified UI "/") -> the test turns on CITATION_LAB itself
os.environ.setdefault("CITATION_LAB", "1")
import app as app_module  # noqa: E402
from checker import ollama_local as ol  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker import rubric_review_log as rrl  # noqa: E402

FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # a clean clone: the fixture folder is gitignored -> build it when missing
REPORT_PDF = FIXTURES / "table_3col.pdf"   # a small PDF with a text layer -- only for testing the web mechanics (not a real report)
client = app_module.app.test_client()
cw = app_module.check_web


def _unique_xlsx():
    import openpyxl
    src = FIXTURES / "table_rubric_alt_labels.xlsx"
    if not src.is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()
    tmp = Path(tempfile.mkdtemp()) / "r.xlsx"
    shutil.copy(src, tmp)
    wb = openpyxl.load_workbook(tmp)
    wb["GradingSheet"]["H1"] = f"test {uuid.uuid4().hex}"   # changes the file hash, not the criterion table
    wb.save(tmp)
    return tmp.read_bytes()


def _wait(job_id, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = cw._load(app_module.UPLOAD_FOLDER, job_id)
        if s["status"] not in ("queued", "running"):
            return s
        time.sleep(2)
    raise AssertionError(f"job {job_id} not finished after {timeout}s")


def _post_run(xlsx_bytes):
    resp = client.post("/check/run", data={"rubric": (io.BytesIO(xlsx_bytes), "rubric.xlsx"),
                                           "report": (io.BytesIO(REPORT_PDF.read_bytes()), "report.pdf"),
                                           "disable_crossref": "on", "reviewer": "test"},
                       content_type="multipart/form-data")
    assert resp.status_code == 302, resp.status_code
    return resp.headers["Location"].rstrip("/").split("/")[-1]


def test_one_step_flow():
    if not ol.is_server_reachable():
        print("test_one_step_flow: SKIPPED (Ollama isn't running on this machine)")
        return
    store = Path(tempfile.mkdtemp())
    ri.INTERP_DIR, ri.INTERP_LOG = store / "interp", store / "interp_log.jsonl"
    page = client.get("/check").get_data(as_text=True)
    assert 'name="rubric"' in page and 'name="report"' in page and "Kiểm tra</button>" in page and "chế độ nâng cao" in page

    xlsx = _unique_xlsx()
    job = _post_run(xlsx)
    s = _wait(job)
    assert s["status"] == "done", s.get("detail") or s
    res = s["result"]
    assert res["interpretation"]["based_on_review"] is None and res["interpretation"]["version"] == 1
    assert [p["role"] for p in res["interpretation"]["sheet_selection"]] == [ri.ROLE_RUBRIC]
    assert len(res["rows"]) == 2
    page = client.get(f"/check/{job}").get_data(as_text=True)
    assert "Rubric do máy tự hiểu, chưa có người duyệt" in page
    assert page.count('class="check-row"') == 2 and "Sửa cách hiểu" in page
    assert ("chưa chắc" in page) == any(x["row"]["unsure"] for x in res["rows"])

    # Edit row 1: assign group "trich_dan" -> version 2, only row 1 reruns
    rid0, rid1 = res["rows"][0]["row"]["row_id"], res["rows"][1]["row"]["row_id"]
    before_other = json.dumps(res["rows"][1]["result"], ensure_ascii=False, sort_keys=True)
    n_log = len(rrl.read_all(ri.INTERP_LOG))
    resp = client.post(f"/check/{job}/edit", data={"row_id": rid0, "op": "groups", "groups": ["trich_dan", "muc_luc"]},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert "Đã lưu cách hiểu phiên bản 2" in html, html[:2000]
    s2 = cw._load(app_module.UPLOAD_FOLDER, job)
    r0 = s2["result"]["rows"][0]
    assert r0["row"]["kind"] == ri.KIND_GROUP and r0["row"]["groups"] == ["muc_luc", "trich_dan"]
    assert r0["row"]["decisions"]["groups"]["source"] == "người sửa trên trang kết quả"
    assert r0["result"]["type"] == "group" and "cite_duty" in r0["result"] and r0["result"]["citation_numbers"] is not None
    assert json.dumps(s2["result"]["rows"][1]["result"], ensure_ascii=False, sort_keys=True) == before_other
    log = rrl.read_all(ri.INTERP_LOG)[n_log:]
    assert [r["action"] for r in log] == ["interp_edit"] and log[0]["detail"]["row_id"] == rid0
    assert ri.list_versions(res["interpretation"]["rubric_file_hash"]) == [1, 2]
    assert "Rubric do máy tự hiểu, chưa có người duyệt — có 1 sửa trên trang kết quả" in html

    # A failed round-trip check -> reported on screen, not saved
    orig = ri.roundtrip_diffs
    ri.roundtrip_diffs = lambda e, a: ["giả lập lệch"]
    try:
        html = client.post(f"/check/{job}/edit", data={"row_id": rid1, "op": "reason", "reason": "cần vấn đáp"},
                           follow_redirects=True).get_data(as_text=True)
    finally:
        ri.roundtrip_diffs = orig
    assert "KIỂM KHỨ HỒI THẤT BẠI" in html and ri.list_versions(res["interpretation"]["rubric_file_hash"]) == [1, 2]
    assert cw._load(app_module.UPLOAD_FOLDER, job)["result"]["rows"][1]["row"]["kind"] == res["rows"][1]["row"]["kind"]

    # Drop 1 question / change the reason (valid) on row 2
    html = client.post(f"/check/{job}/edit", data={"row_id": rid1, "op": "reason", "reason": "cần vấn đáp"},
                       follow_redirects=True).get_data(as_text=True)
    assert "Đã lưu cách hiểu phiên bản 3" in html and "Gợi ý cho hội đồng" in html

    # Rerun the SAME rubric file -> reuses the saved interpretation (version 3, with both edits)
    job2 = _post_run(xlsx)
    s3 = _wait(job2)
    assert s3["status"] == "done", s3.get("detail")
    assert s3["result"]["interpretation"]["version"] == 3 and "dùng lại" in s3["result"]["how"]
    rows = {x["row"]["row_id"]: x["row"] for x in s3["result"]["rows"]}
    assert rows[rid0]["groups"] == ["muc_luc", "trich_dan"] and rows[rid1]["reason"] == "cần vấn đáp"
    print("test_one_step_flow -- passed")


def test_result_page_render_synthetic():
    """No LLM needed: builds a result state from 1 fake reviewer version + fake check results -> the page must show the
    "reviewed" header, the "out of scope" row in a collapsed section, "Gợi ý cho hội đồng" (suggestions for the
    committee, verbatim), BOTH citation numbers side by side, readable group names, issues, and an edit form on every row."""
    from checker import one_step_check as osc
    from tests import test_rubric_interpret as T
    it = ri.interpretation_from_reviewed(T._fake_review(Path(tempfile.mkdtemp())), "sha256:file", "f.xlsx")
    it["version"] = 1
    it["rows"].append(dict(it["rows"][3], row_id="SRC-R!A9:B9", source="R!A9:B9", quote="Chuyên cần",
                           reason="ngoài phạm vi file báo cáo"))
    findings = [{"clause_id": "REFLIST-SORT-01", "status": "không đạt", "message": "chưa sắp xếp"},
                {"clause_id": "CITE-DUTY-01", "sub": "presence", "status": "không đạt", "message": "0 trích dẫn"}]
    cites = {"avg_quality_score": 88, "in_body_rate": 0.0, "n": 6, "n_in_body": 0, "error": None, "use_crossref": False}
    from tests.test_content_evidence import fake_index
    res = {"status": "done", "interpretation": it, "how": "test", "header": osc.header_text(it), "stacked_qd2020": True,
           "stacked_groups": osc.linked_groups(it), "findings": findings, "citations": cites,
           "rows": osc.evaluate_all(it, findings, cites, fake_index())}
    cw.JOBS["synthetic-test"] = {"status": "done", "report_name": "r.pdf", "rubric_name": "f.xlsx", "result": res}
    html = client.get("/check/synthetic-test").get_data(as_text=True)
    assert "CHỈ các nhóm được liên kết: Mục lục và các danh mục, Danh mục tài liệu tham khảo và APA, Định dạng trang và chữ" in html
    assert "Chưa kiểm chứng" in html and 'class="content-q"' in html and html.count('class="search-form"') == 2
    assert 'data-result="có bằng chứng"' in html or 'data-result="không tìm thấy"' in html
    # 2C-7 task 2: new display text; the old labels no longer appear as a verdict
    assert ("tìm thấy đoạn có thể liên quan (trang " in html and "— hãy đọc để xác nhận" in html) \
        or "máy chưa tìm thấy đoạn phù hợp — có thể bỏ sót, cần người kiểm" in html
    assert "<strong>có bằng chứng</strong>" not in html and "<strong>không tìm thấy</strong>" not in html
    assert "tìm thấy đoạn có thể liên quan " in html and "máy chưa tìm thấy đoạn phù hợp " in html   # the count line
    main, oos = html.split('class="oos"')
    assert "Rubric đã được duyệt (phiên bản 4" in html
    assert main.count('class="check-row"') == 4 and oos.count('class="check-row"') == 1 and "Ngoài phạm vi file báo cáo (1 dòng)" in html
    assert "Gợi ý cho hội đồng" in html and "<li>Vấn đáp" in html
    assert "chất lượng danh mục <strong>88/100</strong>" in html and "được trích trong thân bài <strong>0/6</strong>" in html
    assert "Mục lục và các danh mục" in html and "REFLIST-SORT-01" in html and html.count("<summary>Sửa cách hiểu") == 5
    # 2C-3 task 4: a TABLE rubric (xlsx) -> no label; a FREE-TEXT rubric (pdf/docx) -> the "experimental" label
    assert ri.FREE_TEXT_LABEL not in html
    it_pdf = dict(it, file_name="rubric.pdf")
    it_pdf.pop("rubric_format", None)
    cw.JOBS["synthetic-test-pdf"] = {"status": "done", "report_name": "r.pdf", "rubric_name": "rubric.pdf",
                                     "result": dict(res, interpretation=it_pdf)}
    assert ri.FREE_TEXT_LABEL in client.get("/check/synthetic-test-pdf").get_data(as_text=True)
    page = client.get("/check").get_data(as_text=True)
    assert "Tải mẫu rubric (xlsx)" in page and "hãy chép rubric vào mẫu này" in page
    r = client.get("/check/template")
    assert r.status_code == 200 and "mau_rubric.xlsx" in r.headers.get("Content-Disposition", "")
    print("test_result_page_render_synthetic -- passed")


def test_edit_search_spec():
    """Editing the SEARCH SPEC of 1 question on the result page -> a new interpretation version (interp_edit log,
    round-trip check), only that row reruns with the new search spec. No LLM needed (a prebuilt state); the report = a
    small fixture PDF."""
    from checker import one_step_check as osc
    from tests import test_rubric_interpret as T
    store = Path(tempfile.mkdtemp())
    ri.INTERP_DIR, ri.INTERP_LOG = store / "interp", store / "interp_log.jsonl"
    it = ri.interpretation_from_reviewed(T._fake_review(Path(tempfile.mkdtemp())), "sha256:edit-search", "f.xlsx")
    it = ri.save_new_version(it, "job-edit-search", "test")
    res = {"status": "done", "interpretation": it, "how": "test", "header": osc.header_text(it), "stacked_qd2020": False,
           "stacked_groups": [], "findings": [], "citations": None, "rows": osc.evaluate_all(it, [], None, None)}
    cw.JOBS["edit-search"] = {"status": "done", "report_name": "r.pdf", "rubric_name": "f.xlsx", "result": res,
                              "report_path": str(REPORT_PDF), "use_crossref": False}
    rid = "SRC-R!A5:B6"
    other_before = json.dumps(res["rows"][0]["result"], ensure_ascii=False, sort_keys=True)
    html = client.post("/check/edit-search/edit", data={"row_id": rid, "op": "search", "index": "1",
                                                        "heading_keywords": "Kết luận, Conclusion", "body_keywords": "đóng góp; contribution",
                                                        "require_table": "on"}, follow_redirects=True).get_data(as_text=True)
    assert "Đã lưu cách hiểu phiên bản 2" in html, html[:1500]
    s = cw._load(app_module.UPLOAD_FOLDER, "edit-search")
    row = next(x for x in s["result"]["rows"] if x["row"]["row_id"] == rid)
    sp = row["row"]["question_search"][1]
    assert sp["heading_keywords"] == ["Kết luận", "Conclusion"] and sp["body_keywords"] == ["đóng góp", "contribution"]
    assert sp["require"] == {"table": True, "figure": False, "citation": False} and sp["source"] == "người sửa trên trang kết quả"
    assert row["result"]["type"] == "content" and row["result"]["questions"][1]["spec"] == sp   # that row was rerun
    assert json.dumps(s["result"]["rows"][0]["result"], ensure_ascii=False, sort_keys=True) == other_before
    log = rrl.read_all(ri.INTERP_LOG)
    assert [r["action"] for r in log] == ["interp_save", "interp_edit"] and log[1]["detail"]["op"] == "search"
    print("test_edit_search_spec -- passed")


def test_rejects_bad_uploads():
    resp = client.post("/check/run", data={"rubric": (io.BytesIO(b"x"), "r.txt"), "report": (io.BytesIO(b"x"), "b.pdf")},
                       content_type="multipart/form-data", follow_redirects=True)
    assert "Hãy chọn tệp rubric PDF, XLSX hoặc DOCX." in resp.get_data(as_text=True)
    resp = client.post("/check/run", data={"rubric": (io.BytesIO(b"x"), "r.xlsx"), "report": (io.BytesIO(b"x"), "b.docx")},
                       content_type="multipart/form-data", follow_redirects=True)
    assert "Hãy chọn tệp báo cáo PDF." in resp.get_data(as_text=True)
    print("test_rejects_bad_uploads -- passed")


if __name__ == "__main__":
    test_rejects_bad_uploads()
    test_result_page_render_synthetic()
    test_edit_search_spec()
    test_one_step_flow()
    print("\nAll test_check_web.py tests passed.")
