# -*- coding: utf-8 -*-
"""
test_rubric_web.py -- end-to-end test of the /rubric page (round 33 "2A-2", task 4): upload -> confirm flow -> extract
criteria (real LLM, local Ollama) -> review (accept/delete/add) -> save -> saved rubric usable by run_all(rubric_path=...).
Uses a SELF-AUTHORED fixture (eval/build_rubric_fixtures.py) -- see the "DO NOT use as evidence" warning there.

    python test_rubric_web.py
"""
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-06: temporary upload directory, self-cleaning; does not write to the real uploads/
import app as app_module  # noqa: E402
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import ollama_local as ol  # noqa: E402
from checker import rubric_review_log as rrl  # noqa: E402

FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # clean clone: the fixture directory is .gitignore'd -> build it when missing
client = app_module.app.test_client()
app_module.app.config["TESTING"] = True

# 2C-7 task 3: this test does NOT call the real model. The table-criterion classification prompt
# (rubric_criterion_rewrite) used to contain a "LINKED CATALOG" block pulled from checker/rubrics/uploaded/ (file name =
# random job id, appended on every test run) -> the cache key changed every time -> 2 real model calls (~100 s) for
# EVERY table flow build (9 per file) -> over 180 s. Now every LLM call returns from a pre-recorded FAKE CACHE
# (STUB_PATH, the real responses were recorded once with eval/record_rubric_web_llm_stub.py), keyed by the
# sha256 of the prompt with the "LINKED CATALOG" block stripped out. A prompt not in the fake cache -> a clear error, no model call.
import hashlib  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402

STUB_PATH = ROOT / "tests" / "test_rubric_web_llm_stub.json"


def _stub_key(prompt):
    stable = re.sub(r"DANH MỤC LIÊN KẾT.*?(?=TIÊU CHÍ cần xử lý:)", "DANH MỤC LIÊN KẾT <bỏ>\n", prompt, flags=re.S)
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _install_llm_stub():
    stub = json.loads(STUB_PATH.read_text(encoding="utf-8"))

    def fake_call(prompt, *a, **k):
        key = _stub_key(prompt)
        if key not in stub:
            raise ol.OllamaUnavailable(f"test_rubric_web fake cache has no prompt {key} — re-record it with "
                                       f"eval/record_rubric_web_llm_stub.py on branch archive/thesis-2026-11-10 (this test does not call the real model)")
        return stub[key]
    ol.call = fake_call
    ol.is_server_reachable = lambda *a, **k: True


if os.environ.get("RECORD_RUBRIC_WEB_LLM_STUB") != "1":
    _install_llm_stub()

# 2C-8: this test does NOT write to the real checker/rubrics/uploaded/ — each run uses its own temp directory for saved rubrics
import tempfile  # noqa: E402
from checker import rubric_criterion_rewrite as _rcr  # noqa: E402

TMP_RUBRICS_DIR = tempfile.mkdtemp(prefix="test_rubric_web_uploaded_")
app_module.rubric_web.RUBRICS_DIR = TMP_RUBRICS_DIR
_rcr.RUBRICS_DIR = Path(TMP_RUBRICS_DIR)


def _wait(job_id, until_status, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = client.get(f"/rubric/{job_id}/status.json").get_json()
        if s["status"] == until_status or s["status"] == "error":
            return s
        time.sleep(1)
    raise AssertionError(f"job {job_id} did not reach status {until_status} within {timeout}s")


def test_full_flow():
    if not ol.is_server_reachable():
        print("test_full_flow: SKIPPED (Ollama is not running on this machine)")
        return
    if not (FIXTURES / "table_3col.pdf").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()
    data = (FIXTURES / "table_3col.pdf").read_bytes()
    resp = client.post("/rubric/scan", data={"file": (io.BytesIO(data), "table_3col.pdf")}, content_type="multipart/form-data")
    assert resp.status_code == 302
    job_id = resp.headers["Location"].rstrip("/").split("/")[-1]

    s = _wait(job_id, "role_assignment")
    assert s["status"] == "role_assignment", s
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)  # must RENDER the page (catches template errors)
    assert "Chọn phần nào là rubric chấm" in page, page[:500]
    resp = client.post(f"/rubric/{job_id}/confirm_roles", data={"reviewer": "test", "range_start": "1",
                                                                "range_end": "1", "rest_role": "bỏ qua"})
    assert resp.status_code == 302

    s = _wait(job_id, "stream_pending")
    assert s["status"] == "stream_pending", s

    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "khóa luận/đồ án tốt nghiệp (QĐ 2020)" in page

    resp = client.post(f"/rubric/{job_id}/confirm_stream", data={"stream": "khóa luận/đồ án tốt nghiệp (QĐ 2020)", "reviewer": "test"})
    assert resp.status_code == 302

    s = _wait(job_id, "review_pending")
    assert s["status"] == "review_pending", s
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "Duyệt tiêu chí máy trích được" in page

    log_before = len(rrl.read_all())
    assert any(r["action"] == "confirm_stream" and r["rubric_job_id"] == job_id for r in rrl.read_all()), "must log confirm_stream"

    # take 1 machine-extracted criterion (if any) to accept; always add 1 manual criterion too, to guarantee at least one criterion when saving
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    criteria = s_full["extract_result"]["criteria"]
    if criteria:
        key = criteria[0]["criterion_key"]
        resp = client.post(f"/rubric/{job_id}/decide", data={"do": "accept", "criterion_key": key, "reviewer": "test", "severity": "bắt buộc"})
        assert resp.status_code == 302

    resp = client.post(f"/rubric/{job_id}/decide", data={"do": "add", "reviewer": "test", "quote": "Câu tự thêm để test.",
                                                         "manual_id": "CUSTOM-TEST-01", "severity": "bắt buộc"})
    assert resp.status_code == 302
    assert any(r["action"] == "add" and r["rubric_job_id"] == job_id for r in rrl.read_all())
    assert len(rrl.read_all()) > log_before

    resp = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"})
    assert resp.status_code == 302
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    assert s_full["status"] == "saved", s_full
    assert any(r["action"] == "save_rubric" and r["rubric_job_id"] == job_id for r in rrl.read_all())

    rubric_path = s_full["rubric_path"]
    findings = cc.run_all(str(ROOT / "tests" / "fixtures" / "seeded" / "base.pdf"), rubric_path=rubric_path)   # 2026-11-06: self-authored fixture replacing the real essay lost from uploads/
    assert isinstance(findings, list) and len(findings) > 0, "a saved rubric must be usable by run_all(rubric_path=...)"
    print(f"test_full_flow -- passed ({len(findings)} finding(s) running the just-saved rubric on base.pdf)")


def test_scan_upload_rejected():
    """Round "2A-2d" task 5b: uploading a scanned PDF -> stops immediately, reports SCAN_REJECT_MESSAGE, NEVER reaches criterion extraction."""
    if not (FIXTURES / "table_3col_scanned.pdf").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()
    data = (FIXTURES / "table_3col_scanned.pdf").read_bytes()
    resp = client.post("/rubric/scan", data={"file": (io.BytesIO(data), "table_3col_scanned.pdf")}, content_type="multipart/form-data")
    assert resp.status_code == 302
    job_id = resp.headers["Location"].rstrip("/").split("/")[-1]
    s = _wait(job_id, "error")
    assert s["status"] == "error", s
    from checker import rubric_pdf_reader as rpr
    assert s["message"] == rpr.SCAN_REJECT_MESSAGE, s
    print("test_scan_upload_rejected -- passed")


def test_xlsx_upload_flow_and_set_reason():
    """Round "2A-2e": upload an xlsx -> read directly (not via PDF) -> review -> assign a structured reason to 1
    "không kiểm được" (unverifiable) criterion (or add 1 criterion by hand then assign the reason, if the machine
    extracts no criterion from this short fixture) -- choosing the reason "tham chiếu văn bản khác" (refers to another
    document) + the document name + a saved-rubric link (if any)."""
    if not ol.is_server_reachable():
        print("test_xlsx_upload_flow_and_set_reason: SKIPPED (Ollama is not running on this machine)")
        return
    if not (FIXTURES / "rubric_fixture.xlsx").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()
    data = (FIXTURES / "rubric_fixture.xlsx").read_bytes()
    resp = client.post("/rubric/scan", data={"file": (io.BytesIO(data), "rubric_fixture.xlsx")}, content_type="multipart/form-data")
    assert resp.status_code == 302
    job_id = resp.headers["Location"].rstrip("/").split("/")[-1]

    s = _wait(job_id, "role_assignment")
    assert s["status"] == "role_assignment", s
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)  # the page MUST RENDER (catches template errors)
    assert "DeCuong" in page, page[:500]
    resp = client.post(f"/rubric/{job_id}/confirm_roles", data={"reviewer": "test", "role__DeCuong": "rubric chấm"})
    assert resp.status_code == 302

    s = _wait(job_id, "stream_pending")
    assert s["status"] == "stream_pending", s
    assert s.get("classify", {}).get("kind") == "xlsx" if "classify" in s else True

    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    assert s_full["classify"]["kind"] == "xlsx"
    detected = s_full["stream_result"]["stream"]
    resp = client.post(f"/rubric/{job_id}/confirm_stream", data={"stream": detected, "reviewer": "test"})
    assert resp.status_code == 302
    s = _wait(job_id, "review_pending")
    assert s["status"] == "review_pending", s
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)  # the page MUST RENDER (catches template errors)
    assert "Duyệt tiêu chí máy trích được" in page, page[:500]

    # set_reason only acts on MACHINE-EXTRACTED criteria (extract_result["criteria"]), unlike hand-added criteria (kept
    # separately in "added") -- if the machine extracts nothing from this short fixture, a simulated "deterministic"
    # criterion is added directly to the state to test this path (independent of whether the machine extracts anything).
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    if not s_full["extract_result"]["criteria"]:
        fake_key = "test-key-xlsx-01"
        s_full["extract_result"]["criteria"].append({
            "quote": "Cỡ chữ: | 13pt, phông Times New Roman.", "page": "DeCuong!A4", "function": "check_font",
            "kind": "tất định", "params": {}, "note": None, "unit_number": 1, "criterion_key": fake_key,
            "decision": None, "status": "missing_params", "status_label": "thiếu tham số", "missing_params": [],
            "levels": None, "group": None, "weight": None, "grader": None, "admin_note": None,
            "short_sentence": None, "ungrounded_numbers_list": [], "linked_criteria": [], "guidance_links": []})
        app_module.rubric_web._update(app_module.UPLOAD_FOLDER, job_id, extract_result=s_full["extract_result"])
        target_key = fake_key
    else:
        target_key = s_full["extract_result"]["criteria"][0]["criterion_key"]

    resp = client.post(f"/rubric/{job_id}/set_reason", data={"criterion_key": target_key, "reviewer": "test",
                                                             "reason": "tham chiếu văn bản khác",
                                                             "reason_detail": "Quy định trình bày QĐ 2020"})
    assert resp.status_code == 302
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    crit = next(c for c in s_full["extract_result"]["criteria"] if c["criterion_key"] == target_key)
    assert crit["unsupported_reason"] == "tham chiếu văn bản khác"
    assert crit["unsupported_reason_detail"] == "Quy định trình bày QĐ 2020"
    assert crit["kind"] == "không kiểm được"
    assert any(r["action"] == "set_reason" and r["rubric_job_id"] == job_id for r in rrl.read_all())
    print("test_xlsx_upload_flow_and_set_reason -- passed")


def test_table_rubric_review_page_renders():
    """Round "2A-3": uploading an xlsx WITH a REAL criterion×level table (table_rubric_alt_labels.xlsx, 2 criteria) ->
    assigning the role "rubric chấm" (grading rubric) -> the review screen must RENDER with REAL data (the level table,
    groups, the rewritten sentence, changing the check...) -- this is exactly the path where a real template bug
    surfaced when the user used it (role_preview.items clashing with the dict.items() method; the old tests never
    GET this page with a real table criterion, so they didn't catch it)."""
    if not ol.is_server_reachable():
        print("test_table_rubric_review_page_renders: SKIPPED (Ollama is not running on this machine)")
        return
    if not (FIXTURES / "table_rubric_alt_labels.xlsx").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()
    data = (FIXTURES / "table_rubric_alt_labels.xlsx").read_bytes()
    resp = client.post("/rubric/scan", data={"file": (io.BytesIO(data), "table_rubric_alt_labels.xlsx")}, content_type="multipart/form-data")
    assert resp.status_code == 302
    job_id = resp.headers["Location"].rstrip("/").split("/")[-1]

    s = _wait(job_id, "role_assignment")
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "GradingSheet" in page, page[:500]
    resp = client.post(f"/rubric/{job_id}/confirm_roles", data={"reviewer": "test", "role__GradingSheet": "rubric chấm"})
    assert resp.status_code == 302

    s = _wait(job_id, "stream_pending")
    detected = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)["stream_result"]["stream"]
    resp = client.post(f"/rubric/{job_id}/confirm_stream", data={"stream": detected, "reviewer": "test"})
    assert resp.status_code == 302

    s = _wait(job_id, "review_pending")
    assert s["status"] == "review_pending", s
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    assert len(s_full["extract_result"]["criteria"]) == 2, s_full["extract_result"]["criteria"]
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)  # must RENDER with REAL TABLE data
    assert "Code Quality" in page and "Documentation Completeness" in page, page[:1000]
    print("test_table_rubric_review_page_renders -- passed")
    key1 = s_full["extract_result"]["criteria"][0]["criterion_key"]
    return job_id, key1


def test_set_links_to_qd2020():
    """Task 1 "2A-3f": linking 1 criterion to SEVERAL QĐ 2020 criteria (even though QĐ 2020 doesn't go through /rubric
    review) -- shows "tham chiếu" (reference) instead of "không kiểm được" (unverifiable)."""
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_set_links_to_qd2020: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    from checker import rubric_criterion_rewrite as rcr
    qd = rcr.list_linkable_criteria()
    cite = next(i for i in qd if i["rubric_hash"] == rcr.QD2020_HASH and i["id"] == "CITE-DUTY-01")
    reflist = next(i for i in qd if i["rubric_hash"] == rcr.QD2020_HASH and i["id"] == "REFLIST-APA-STYLE-01")
    refs = [f"{it['rubric_hash']}|{it['id']}|{it['sub'] or ''}" for it in (cite, reflist)]
    resp = client.post(f"/rubric/{job_id}/set_links", data={"criterion_key": key1, "reviewer": "test",
                                                            "link_refs": refs})
    assert resp.status_code == 302
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    crit = next(c for c in s_full["extract_result"]["criteria"] if c["criterion_key"] == key1)
    assert {lc["id"] for lc in crit["linked_criteria"]} == {"CITE-DUTY-01", "REFLIST-APA-STYLE-01"}, crit
    assert crit["status"] == "linked", crit
    assert "tham chiếu" in crit["status_label"], crit["status_label"]
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "tham chiếu" in page and "CITE-DUTY-01" in page, page[:200]
    assert any(r["action"] == "set_links" and r["rubric_job_id"] == job_id for r in rrl.read_all())
    print("test_set_links_to_qd2020 -- passed")


def test_set_reason_with_qd2020_links_user_path():
    """Round "2A-3f" requirement 3: follows EXACTLY the path the user took with A36 -- inside the "Gán lý do" (assign
    reason) form itself: choose the reason "tham chiếu văn bản khác" -> choose QĐ 2020 in the link box next to the
    button -> choose the QĐ 2020 criteria (structure, table of contents, reference list) -> click "Gán lý do". The log
    must have set_links with EXACTLY the chosen criteria. Choosing no criterion must show the warning "chưa có liên kết
    thật, tiêu chí này sẽ không được kiểm" (no real link yet, this criterion won't be checked)."""
    import re
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_set_reason_with_qd2020_links_user_path: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    from checker import rubric_criterion_rewrite as rcr
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    key2 = next(c["criterion_key"] for c in s_full["extract_result"]["criteria"] if c["criterion_key"] != key1)
    chosen_ids = ["STRUCT-01", "STRUCT13-TOC-01", "REFLIST-STRUCTURE-01"]  # structure, table of contents, reference list
    refs = [f"{rcr.QD2020_HASH}|{i}|" for i in chosen_ids]

    # Step 0: the options must be RIGHT INSIDE this criterion's "Gán lý do" form (not in a separate block)
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    forms = re.findall(r'<form[^>]*class="set-reason-form"[^>]*>.*?</form>', page, flags=re.S)
    form = next(f for f in forms if f'value="{key1}"' in f)
    assert re.search(r'<select name="linked_rubric_hash".*?value="' + re.escape(rcr.QD2020_HASH) + '"', form, flags=re.S), \
        "ô liên kết cạnh 'Gán lý do' phải có QĐ 2020"
    assert 'name="link_refs"' in form
    for r in refs:
        assert f'value="{r}"' in form, f"the 'Gán lý do' form is missing option {r}"
    assert "Gán lý do" in form

    # Steps 1-4: choose the reason + QĐ 2020 + 3 criteria, then click "Gán lý do"
    n_before = len(rrl.read_all())
    resp = client.post(f"/rubric/{job_id}/set_reason", data={
        "criterion_key": key1, "reviewer": "test", "reason": "tham chiếu văn bản khác",
        "reason_detail": "Quy định trình bày (QĐ 2020) + Mẫu báo cáo",
        "linked_rubric_hash": rcr.QD2020_HASH, "link_refs": refs})
    assert resp.status_code == 302
    new_rows = [r for r in rrl.read_all()[n_before:] if r["rubric_job_id"] == job_id]
    link_rows = [r for r in new_rows if r["action"] == "set_links" and r["detail"]["criterion_key"] == key1]
    assert len(link_rows) == 1, new_rows
    logged = link_rows[0]["detail"]["linked_criteria"]
    assert sorted(lc["id"] for lc in logged) == sorted(chosen_ids), logged
    assert all(lc["rubric_hash"] == rcr.QD2020_HASH for lc in logged), logged
    crit = next(c for c in app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)["extract_result"]["criteria"]
                if c["criterion_key"] == key1)
    assert crit["status"] == "linked", crit
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "STRUCT13-TOC-01" in page

    # The missing-link case: choosing "tham chiếu văn bản khác" without choosing any criterion -> a warning
    warn = "chưa có liên kết thật, tiêu chí này sẽ không được kiểm"
    n_before = len(rrl.read_all())
    resp = client.post(f"/rubric/{job_id}/set_reason", data={
        "criterion_key": key2, "reviewer": "test", "reason": "tham chiếu văn bản khác",
        "reason_detail": "QĐ 2020", "linked_rubric_hash": rcr.QD2020_HASH}, follow_redirects=True)
    assert warn in resp.get_data(as_text=True), "the warning must appear right after clicking (flash)"
    assert not any(r["action"] == "set_links" and r["rubric_job_id"] == job_id and r["detail"]["criterion_key"] == key2
                   for r in rrl.read_all()[n_before:])
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert warn in page, "the warning must still be on the criterion card after reloading the page"
    print("test_set_reason_with_qd2020_links_user_path -- passed")


def test_link_confirm_guard():
    """A small guard on the multi-criterion link picker (after incident A36, which wrongly linked all 76 QĐ 2020
    criteria): the page shows "đã chọn N tiêu chí" (N criteria selected) next to the "Gán lý do" button; choosing > 20
    criteria OR a content criterion (SEM-*) without confirmation (confirm_links=yes, set by a browser dialog) makes the
    server REFUSE, writing nothing and reporting the chosen groups; with confirmation it's written correctly. The <= 20
    case with no SEM-* (3 criteria) needs no confirmation -- see test_set_reason_with_qd2020_links_user_path."""
    import re
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_link_confirm_guard: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    from checker import rubric_criterion_rewrite as rcr
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    key2 = next(c["criterion_key"] for c in s_full["extract_result"]["criteria"] if c["criterion_key"] != key1)
    qd = [it for it in rcr.list_linkable_criteria() if it["rubric_hash"] == rcr.QD2020_HASH]
    ref = lambda it: f"{it['rubric_hash']}|{it['id']}|{it['sub'] or ''}"  # noqa: E731
    threshold = app_module.rubric_web.LINK_CONFIRM_THRESHOLD
    assert threshold == 20

    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    form = next(f for f in re.findall(r'<form[^>]*class="set-reason-form".*?</form>', page, flags=re.S) if f'value="{key1}"' in f)
    assert re.search(r'Gán lý do[^<]*</button>\s*<span class="link-count">đã chọn 0 tiêu chí</span>', form), \
        "there must be 'đã chọn N tiêu chí' right next to the 'Gán lý do' button"
    assert 'name="confirm_links"' in form and f'data-confirm-threshold="{threshold}"' in form

    def post(key, refs, confirm):
        data = {"criterion_key": key, "reviewer": "test", "reason": "tham chiếu văn bản khác", "reason_detail": "QĐ 2020",
                "linked_rubric_hash": rcr.QD2020_HASH, "link_refs": refs}
        if confirm:
            data["confirm_links"] = "yes"
        n_before = len(rrl.read_all())
        html = client.post(f"/rubric/{job_id}/set_reason", data=data, follow_redirects=True).get_data(as_text=True)
        rows = [r for r in rrl.read_all()[n_before:] if r["rubric_job_id"] == job_id]
        crit = next(c for c in app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)["extract_result"]["criteria"]
                    if c["criterion_key"] == key)
        return html, rows, crit

    # Case 1: 21 criteria with NO SEM-* -> over the threshold
    many = [it for it in qd if it["group"] != "nội dung/ngữ nghĩa"][:threshold + 1]
    # 2C-5 task 0c: the first criterion may already be "không kiểm được — chưa có phép kiểm phù hợp" (the LLM returned a
    # name outside the catalogue), so the initial reason may not be None -- what matters is that a REFUSAL changes NOTHING
    crit_before = next(c for c in app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)["extract_result"]["criteria"]
                       if c["criterion_key"] == key1)
    html, rows, crit = post(key1, [ref(it) for it in many], confirm=False)
    assert rows == [], rows
    assert not crit.get("linked_criteria") and crit.get("unsupported_reason") == crit_before.get("unsupported_reason"), crit
    assert "CHƯA GHI" in html and f"đã chọn {threshold + 1} tiêu chí" in html and f"nhiều hơn {threshold}" in html, html[:2000]
    assert "cấu trúc:" in html, "must list the chosen groups"
    html, rows, crit = post(key1, [ref(it) for it in many], confirm=True)
    links = [r for r in rows if r["action"] == "set_links"]
    assert len(links) == 1 and len(links[0]["detail"]["linked_criteria"]) == threshold + 1, rows
    assert "CHƯA GHI" not in html

    # Case 2: only 3 criteria but 1 is a SEM-* content criterion
    sem = next(it for it in qd if it["id"].startswith("SEM-"))
    few = [next(it for it in qd if it["id"] == i) for i in ("STRUCT-01", "STRUCT13-TOC-01")] + [sem]
    html, rows, crit = post(key2, [ref(it) for it in few], confirm=False)
    assert rows == [], rows
    assert not crit.get("linked_criteria"), crit
    assert "CHƯA GHI" in html and "có tiêu chí loại nội dung (SEM-*)" in html and "nội dung/ngữ nghĩa: 1" in html, html[:2000]
    html, rows, crit = post(key2, [ref(it) for it in few], confirm=True)
    links = [r for r in rows if r["action"] == "set_links"]
    assert len(links) == 1 and {lc["id"] for lc in links[0]["detail"]["linked_criteria"]} == {"STRUCT-01", "STRUCT13-TOC-01", sem["id"]}
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "đã chọn 3 tiêu chí" in page and f"đã chọn {threshold + 1} tiêu chí" in page
    print("test_link_confirm_guard -- passed")


def test_save_atomic_when_log_fails():
    """Saving a rubric: write a TEMP file -> check -> write the log -> atomic rename. A log-write error (incident
    3f4c10cf) or an invalid rubric leaves NO rubric file behind (neither the real file nor the temp file), the state
    stays pending review, and there's no save_rubric line; a normal save afterwards gives a file + a log line matching
    the hash."""
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_save_atomic_when_log_fails: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, _ = result
    rw = app_module.rubric_web
    resp = client.post(f"/rubric/{job_id}/decide", data={"do": "add", "reviewer": "test", "quote": "Câu tự thêm để test.",
                                                         "manual_id": "CUSTOM-TEST-01", "severity": "bắt buộc"})
    assert resp.status_code == 302
    rub_dir = Path(rw.RUBRICS_DIR)
    rub_path = rub_dir / f"{job_id}.json"

    def leftovers():
        return [p.name for p in rub_dir.glob(f"{job_id}.json*")]

    def no_save_row():
        return not any(r["action"] == "save_rubric" and r["rubric_job_id"] == job_id for r in rrl.read_all())

    # Ca 1: ghi log loi
    orig_append = rrl.append

    def failing_append(action, *a, **k):
        if action == "save_rubric":
            raise OSError("giả lập lỗi ghi nhật ký")
        return orig_append(action, *a, **k)
    rw.rrl.append = failing_append
    try:
        html = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"}, follow_redirects=True).get_data(as_text=True)
    finally:
        rw.rrl.append = orig_append
    assert "KHÔNG lưu" in html and "giả lập lỗi ghi nhật ký" in html, html[:1500]
    assert leftovers() == [], leftovers()
    assert rw._load(app_module.UPLOAD_FOLDER, job_id)["status"] == "review_pending"
    assert no_save_row()

    # Case 2: an invalid rubric (check error) -> also leaves no file behind
    orig_load = rw.rl.load_rubric
    rw.rl.load_rubric = lambda p: (None, ["giả lập rubric không hợp lệ"])
    try:
        html = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"}, follow_redirects=True).get_data(as_text=True)
    finally:
        rw.rl.load_rubric = orig_load
    assert "giả lập rubric không hợp lệ" in html
    assert leftovers() == [], leftovers()
    assert no_save_row()

    # Case 3: normal -> a real file, no temp file left, the log matches the hash
    resp = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"})
    assert resp.status_code == 302
    s = rw._load(app_module.UPLOAD_FOLDER, job_id)
    assert s["status"] == "saved", s.get("status")
    assert leftovers() == [rub_path.name], leftovers()
    row = next(r for r in rrl.read_all() if r["action"] == "save_rubric" and r["rubric_job_id"] == job_id)
    loaded, errs = rw.rl.load_rubric(rub_path)
    assert not errs and row["detail"]["rubric_hash"] == loaded["content_hash"] == s["rubric_hash"]
    assert rrl.verify_chain() == []
    print("test_save_atomic_when_log_fails -- passed")


def _crit_of(job_id, key):
    s = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    return next(c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key)


def test_save_roundtrip_latest_state():
    """The 2026-10-09h save fix, requirement 4: accept 1 criterion, THEN change its links, delete 1 question, assign a
    reason, then save -> the file must contain EXACTLY the final changes (it used to save the snapshot taken when
    "accept" was clicked + the file had no room for links/reasons/questions). Plus criterion 2: "Edit" (severity
    "nặng"/heavy) and THEN change the check + fill in params (a multi-clause function -> several fan-out entries). Stable
    ids: reopening + resaving keeps the same criterion_id."""
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_save_roundtrip_latest_state: SKIPPED (Ollama is not running on this machine)")
        return None
    job_id, key1 = result
    rw = app_module.rubric_web
    from checker import rubric_criterion_rewrite as rcr
    s = rw._load(app_module.UPLOAD_FOLDER, job_id)
    key2 = next(c["criterion_key"] for c in s["extract_result"]["criteria"] if c["criterion_key"] != key1)
    # Setup (NOT the behavior under test): the LLM's classification of the 2 fixture criteria isn't stable, so criterion 1
    # is preset as "nội dung" (content) with 3 questions so the "delete a question" step can run through the real route.
    c1 = next(c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key1)
    c1.update(kind="nội dung", function=None, params={}, questions=["Q1?", "Q2?", "Q3?"], linked_criteria=[],
              unsupported_reason=None, unsupported_reason_detail=None)
    rw._update(app_module.UPLOAD_FOLDER, job_id, extract_result=s["extract_result"])
    src1, src2 = c1["source"], _crit_of(job_id, key2)["source"]
    qd_ref = lambda i: f"{rcr.QD2020_HASH}|{i}|"  # noqa: E731

    # 1) accept criterion 1; "Edit" criterion 2 with severity "nặng" (heavy)
    assert client.post(f"/rubric/{job_id}/decide", data={"do": "accept", "criterion_key": key1, "reviewer": "test",
                                                          "severity": "bắt buộc"}).status_code == 302
    assert client.post(f"/rubric/{job_id}/decide", data={"do": "edit", "criterion_key": key2, "reviewer": "test",
                                                          "severity": "nặng"}).status_code == 302
    # 2) AFTER accepting: change criterion 1's links
    assert client.post(f"/rubric/{job_id}/set_links", data={"criterion_key": key1, "reviewer": "test",
                                                            "link_refs": [qd_ref("CITE-DUTY-01")]}).status_code == 302
    # 3) xoa cau hoi thu 2 ("Q2?")
    assert client.post(f"/rubric/{job_id}/delete_question", data={"criterion_key": key1, "reviewer": "test",
                                                                  "index": "1"}).status_code == 302
    # 4) assign the reason "tham chiếu văn bản khác" + a document name + 3 links (replacing the links from step 2)
    final_ids = ["STRUCT-01", "STRUCT13-TOC-01", "REFLIST-STRUCTURE-01"]
    assert client.post(f"/rubric/{job_id}/set_reason", data={
        "criterion_key": key1, "reviewer": "test", "reason": "tham chiếu văn bản khác",
        "reason_detail": "Quy định trình bày (QĐ 2020) + Mẫu báo cáo", "linked_rubric_hash": rcr.QD2020_HASH,
        "link_refs": [qd_ref(i) for i in final_ids]}).status_code == 302
    # criterion 2: AFTER "Edit" -> change the check (5 clauses) + fill in 2 params
    assert client.post(f"/rubric/{job_id}/change_check", data={"criterion_key": key2, "reviewer": "test",
                                                               "new_function": "check_abbreviations"}).status_code == 302
    for pname, pval in (("acronym_threshold", "3"), ("min_uses", "2")):
        assert client.post(f"/rubric/{job_id}/fill_param", data={"criterion_key": key2, "reviewer": "test",
                                                                 "param_name": pname, "param_value": pval}).status_code == 302
    # The copy in `approved` is still the OLD version -> proving the test goes down the old buggy path. (The copy's
    # `questions` may ALREADY have changed along with it: dict(crit) is a SHALLOW copy, sharing the list object with the
    # in-memory state while the server hasn't restarted -- links are assigned a NEW list, so the copy keeps the old list.
    # Don't rely on that behavior.)
    s = rw._load(app_module.UPLOAD_FOLDER, job_id)
    ap = {c["criterion_key"]: c for c in s["approved"]}
    assert not ap[key1].get("linked_criteria") and ap[key1].get("unsupported_reason") is None, ap[key1]
    assert ap[key2].get("function") != "check_abbreviations" or not ap[key2].get("params"), ap[key2]

    # A HAND-ADDED criterion (its own content each run -> a different rubric hash between test runs)
    import uuid as _uuid
    manual_quote = f"Tiêu chí thêm tay {_uuid.uuid4().hex[:8]}"
    assert client.post(f"/rubric/{job_id}/decide", data={"do": "add", "reviewer": "test", "quote": manual_quote,
                                                         "severity": "khuyến nghị / lệch nhẹ"}).status_code == 302
    manual_key = rw._load(app_module.UPLOAD_FOLDER, job_id)["added"][-1]["criterion_key"]

    # 5) luu
    html = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"}, follow_redirects=True).get_data(as_text=True)
    s = rw._load(app_module.UPLOAD_FOLDER, job_id)
    assert s["status"] == "saved", html[:3000]
    raw = json.loads(Path(s["rubric_path"]).read_text(encoding="utf-8"))
    e1 = [e for e in raw["criteria"] if e.get("criterion_id") == f"SRC-{src1}"]
    assert len(e1) == 1, raw["criteria"]
    e1 = e1[0]
    assert e1["id"] == f"SRC-{src1}" and e1["kind"] == "không kiểm được", e1
    assert e1["unsupported_reason"] == "tham chiếu văn bản khác", e1
    assert e1["unsupported_reason_detail"] == "Quy định trình bày (QĐ 2020) + Mẫu báo cáo", e1
    assert [lc["id"] for lc in e1["linked_criteria"]] == final_ids, e1["linked_criteria"]
    assert all(lc["rubric_hash"] == rcr.QD2020_HASH for lc in e1["linked_criteria"])
    assert e1["questions"] == ["Q1?", "Q3?"], e1["questions"]
    assert e1["severity"] == "bắt buộc", e1
    e2 = [e for e in raw["criteria"] if e.get("criterion_id") == f"SRC-{src2}"]
    assert len(e2) == 5, e2
    assert all(e["kind"] == "tất định" and e["check"]["function"] == "check_abbreviations"
               and e["check"]["params"] == {"acronym_threshold": 3, "min_uses": 2} and e["severity"] == "nặng" for e in e2), e2
    em = [e for e in raw["criteria"] if e.get("criterion_id") == f"KEY-{manual_key}"]
    assert len(em) == 1 and em[0]["id"] == f"KEY-{manual_key}" and em[0]["quote"] == manual_quote, em
    assert em[0]["severity"] == "khuyến nghị / lệch nhẹ", em
    assert not any("CUSTOM" in str(e["id"]) for e in raw["criteria"]), [e["id"] for e in raw["criteria"]]
    loaded, errs = app_module.rubric_web.rl.load_rubric(s["rubric_path"])
    assert not errs
    row = next(r for r in rrl.read_all() if r["action"] == "save_rubric" and r["rubric_job_id"] == job_id)
    assert row["detail"]["rubric_hash"] == loaded["content_hash"] == s["rubric_hash"]

    # Ids stable across versions: reopen + resave -> the same set of criterion_ids
    resp = client.post(f"/rubric/{job_id}/reopen", data={"reviewer": "test", "confirm": "yes"})
    new_job = resp.headers["Location"].rstrip("/").split("/")[-1]
    assert client.post(f"/rubric/{new_job}/save", data={"reviewer": "test"}).status_code == 302
    s2 = rw._load(app_module.UPLOAD_FOLDER, new_job)
    assert s2["status"] == "saved", s2.get("status")
    raw2 = json.loads(Path(s2["rubric_path"]).read_text(encoding="utf-8"))
    key_set = lambda r: sorted((e["criterion_id"], e["id"], e["sub"] or "") for e in r["criteria"])  # noqa: E731
    assert key_set(raw2) == key_set(raw)
    assert raw2["derived_from_hash"] == s["rubric_hash"] and s2["rubric_hash"] != s["rubric_hash"]
    print("test_save_roundtrip_latest_state -- passed")
    return job_id


def test_save_roundtrip_mismatch_rejected():
    """Round-trip check: if the rebuilt rubric file differs from the review page (simulating the assembler dropping the
    `questions` field), a clear error is shown on screen, and the save is NOT recorded (no file, no save_rubric line,
    still pending review)."""
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_save_roundtrip_mismatch_rejected: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    rw = app_module.rubric_web
    assert client.post(f"/rubric/{job_id}/set_reason", data={"criterion_key": key1, "reviewer": "test",
                                                             "reason": "cần vấn đáp"}).status_code == 302
    assert client.post(f"/rubric/{job_id}/decide", data={"do": "accept", "criterion_key": key1,
                                                         "reviewer": "test"}).status_code == 302
    rub_dir = Path(rw.RUBRICS_DIR)
    orig = rw.ra._review_fields
    rw.ra._review_fields = lambda c: {k: v for k, v in orig(c).items() if k != "questions"}
    try:
        html = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"}, follow_redirects=True).get_data(as_text=True)
    finally:
        rw.ra._review_fields = orig
    assert "KIỂM KHỨ HỒI THẤT BẠI" in html and "— questions:" in html and "thiếu trường trong file" in html, html[:3000]
    assert list(rub_dir.glob(f"{job_id}.json*")) == []
    assert not any(r["action"] == "save_rubric" and r["rubric_job_id"] == job_id for r in rrl.read_all())
    assert rw._load(app_module.UPLOAD_FOLDER, job_id)["status"] == "review_pending"
    # Remove the simulation -> saving works (the round-trip check raises no false error)
    assert client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"}).status_code == 302
    assert rw._load(app_module.UPLOAD_FOLDER, job_id)["status"] == "saved"
    print("test_save_roundtrip_mismatch_rejected -- passed")


def test_flagged_rubric_label_and_run_block(job_id):
    """Requirement 5: a saved rubric gets flagged (a flag_rubric line in the log) -> /rubric and the session page show
    the flag; the run step (run_all(rubric_path=...)) refuses. Uses the rubric just saved by the test (never the 3 real ones)."""
    if job_id is None:
        print("test_flagged_rubric_label_and_run_block: SKIPPED (Ollama is not running on this machine)")
        return
    rw = app_module.rubric_web
    s = rw._load(app_module.UPLOAD_FOLDER, job_id)
    import re
    label = "TEST — thiếu liên kết/lý do/câu hỏi do lỗi lưu (đã sửa ở test) — không dùng để chạy"

    def row_html():
        page = client.get("/rubric").get_data(as_text=True)
        m = re.search(r'<tr class="saved-rubric-row" data-hash="' + re.escape(s["rubric_hash"]) + r'">.*?</tr>',
                      page, flags=re.S)
        assert m, page[:2000]
        return m.group(0)
    assert label not in row_html() and "dùng được" in row_html()
    rrl.append("flag_rubric", job_id, "test", detail={"rubric_hash": s["rubric_hash"], "label": label,
                                                      "fixed_in_commit": "test", "do_not_run": True})
    assert label in row_html()
    assert label in client.get(f"/rubric/{job_id}").get_data(as_text=True)
    try:
        cc.run_all(str(ROOT / "tests" / "fixtures" / "seeded" / "base.pdf"), rubric_path=s["rubric_path"])
        raise AssertionError("run_all must refuse a flagged rubric")
    except ValueError as e:
        assert "KHÔNG dùng để chạy" in str(e), e
    print("test_flagged_rubric_label_and_run_block -- passed")


def test_question_crud():
    """Task 2 "2A-3f": add/edit/delete each sub-question of a "nội dung" (content) criterion, each action logged separately."""
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_question_crud: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    crit = next(c for c in s_full["extract_result"]["criteria"] if c["criterion_key"] == key1)
    crit["kind"] = "nội dung"
    crit["questions"] = []
    app_module.rubric_web._update(app_module.UPLOAD_FOLDER, job_id, extract_result=s_full["extract_result"])

    resp = client.post(f"/rubric/{job_id}/add_question", data={"criterion_key": key1, "reviewer": "test",
                                                                "question_text": "Báo cáo có rõ ràng không?"})
    assert resp.status_code == 302
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    crit = next(c for c in s_full["extract_result"]["criteria"] if c["criterion_key"] == key1)
    assert crit["questions"] == ["Báo cáo có rõ ràng không?"], crit
    page = client.get(f"/rubric/{job_id}").get_data(as_text=True)
    assert "có dấu hiệu đánh giá chất lượng" in page, "a quality-judging question must be warned about"

    resp = client.post(f"/rubric/{job_id}/edit_question", data={"criterion_key": key1, "reviewer": "test",
                                                                "index": "0", "question_text": "Báo cáo có nêu số liệu cụ thể không?"})
    assert resp.status_code == 302
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    crit = next(c for c in s_full["extract_result"]["criteria"] if c["criterion_key"] == key1)
    assert crit["questions"] == ["Báo cáo có nêu số liệu cụ thể không?"], crit

    resp = client.post(f"/rubric/{job_id}/delete_question", data={"criterion_key": key1, "reviewer": "test", "index": "0"})
    assert resp.status_code == 302
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    crit = next(c for c in s_full["extract_result"]["criteria"] if c["criterion_key"] == key1)
    assert crit["questions"] == [], crit
    for act in ("add_question", "edit_question", "delete_question"):
        assert any(r["action"] == act and r["rubric_job_id"] == job_id for r in rrl.read_all()), act
    print("test_question_crud -- passed")


def test_change_check_rejects_empty():
    """Task 3 "2A-3f": clicking "Đổi phép kiểm" (change check) with no function chosen is REFUSED, nothing changes."""
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_change_check_rejects_empty: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    s_before = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    func_before = next(c for c in s_before["extract_result"]["criteria"] if c["criterion_key"] == key1).get("function")
    resp = client.post(f"/rubric/{job_id}/change_check", data={"criterion_key": key1, "reviewer": "test", "new_function": ""})
    assert resp.status_code == 302
    s_after = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    func_after = next(c for c in s_after["extract_result"]["criteria"] if c["criterion_key"] == key1).get("function")
    assert func_after == func_before, (func_before, func_after)
    assert not any(r["action"] == "change_check" and r["rubric_job_id"] == job_id for r in rrl.read_all())
    print("test_change_check_rejects_empty -- passed")


def test_reopen_saved_session():
    """Reopening a SAVED session: does NOT overwrite the old version (the old file + hash stay intact), creates a NEW
    job_id, editing (set_links) + saving again creates a NEW version with a DIFFERENT hash, recording derived_from_hash.
    The reopen action is refused without the confirmation checkbox."""
    if not ol.is_server_reachable():
        print("test_reopen_saved_session: SKIPPED (Ollama is not running on this machine)")
        return
    result = test_table_rubric_review_page_renders()
    if result is None:
        print("test_reopen_saved_session: SKIPPED (Ollama is not running on this machine)")
        return
    job_id, key1 = result
    s_full = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    for c in s_full["extract_result"]["criteria"]:
        resp = client.post(f"/rubric/{job_id}/decide", data={"do": "accept", "criterion_key": c["criterion_key"],
                                                              "reviewer": "test", "severity": "bắt buộc"})
        assert resp.status_code == 302
    resp = client.post(f"/rubric/{job_id}/save", data={"reviewer": "test"})
    assert resp.status_code == 302
    s_saved = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    assert s_saved["status"] == "saved", s_saved
    old_hash = s_saved["rubric_hash"]
    old_rubric_path = s_saved["rubric_path"]
    old_rubric_content_before = Path(old_rubric_path).read_text(encoding="utf-8")

    # Missing the confirmation checkbox -> refused, no new job created
    resp = client.post(f"/rubric/{job_id}/reopen", data={"reviewer": "test"})
    assert resp.status_code == 302
    s_still_saved = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    assert s_still_saved["status"] == "saved" and "reopened_into_job_id" not in s_still_saved, s_still_saved
    assert not any(r["action"] == "reopen_rubric" and r["rubric_job_id"] == job_id for r in rrl.read_all())

    # With the checkbox -> a new job is created, redirecting to the new job
    resp = client.post(f"/rubric/{job_id}/reopen", data={"reviewer": "test", "confirm": "yes"})
    assert resp.status_code == 302
    new_job_id = resp.headers["Location"].rstrip("/").split("/")[-1]
    assert new_job_id != job_id
    s_new = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, new_job_id)
    assert s_new["status"] == "review_pending" and s_new["reopened_from_job_id"] == job_id
    assert s_new["reopened_from_hash"] == old_hash
    assert len(s_new["extract_result"]["criteria"]) == 2
    assert any(r["action"] == "reopen_rubric" and r["rubric_job_id"] == job_id
              and r["detail"]["new_job_id"] == new_job_id for r in rrl.read_all())

    # The OLD version is untouched -- the old file + hash stay exactly as they were
    s_old_after = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, job_id)
    assert s_old_after["status"] == "saved" and s_old_after["rubric_hash"] == old_hash
    assert s_old_after["reopened_into_job_id"] == new_job_id
    assert Path(old_rubric_path).read_text(encoding="utf-8") == old_rubric_content_before, "must NOT overwrite the saved file"

    # Edit in the new session then save again -- creates a NEW file, a DIFFERENT hash, recording its origin
    key_new = s_new["extract_result"]["criteria"][0]["criterion_key"]
    resp = client.post(f"/rubric/{new_job_id}/decide", data={"do": "accept", "criterion_key": key_new,
                                                              "reviewer": "test", "severity": "bắt buộc"})
    assert resp.status_code == 302
    resp = client.post(f"/rubric/{new_job_id}/save", data={"reviewer": "test"})
    assert resp.status_code == 302
    s_new_saved = app_module.rubric_web._load(app_module.UPLOAD_FOLDER, new_job_id)
    assert s_new_saved["status"] == "saved"
    new_hash = s_new_saved["rubric_hash"]
    assert new_hash != old_hash, "the new version must have a DIFFERENT hash from the old one"
    new_rubric = json.loads(Path(s_new_saved["rubric_path"]).read_text(encoding="utf-8"))
    assert new_rubric["derived_from_hash"] == old_hash, new_rubric
    assert Path(old_rubric_path).read_text(encoding="utf-8") == old_rubric_content_before, "the old file must STILL be unchanged after saving the new version"
    print("test_reopen_saved_session -- passed")


if __name__ == "__main__":
    test_full_flow()
    test_scan_upload_rejected()
    test_xlsx_upload_flow_and_set_reason()
    test_set_links_to_qd2020()
    test_set_reason_with_qd2020_links_user_path()
    test_link_confirm_guard()
    test_save_atomic_when_log_fails()
    saved_job = test_save_roundtrip_latest_state()
    test_save_roundtrip_mismatch_rejected()
    test_flagged_rubric_label_and_run_block(saved_job)
    test_question_crud()
    test_change_check_rejects_empty()
    test_reopen_saved_session()
    print("\nAll test_rubric_web.py tests passed.")
