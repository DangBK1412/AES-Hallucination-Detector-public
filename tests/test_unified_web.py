# -*- coding: utf-8 -*-
"""3B-4: the unified UI (unified_web.py): upload page -> background job -> waiting / result page, JSON download. Uses the
self-authored demo essay (eval/fixtures/demo_essay.pdf) + REAL recorded lookup responses
(eval/fixtures/demo_essay_responses.json, replayed via checker/lookup_replay), under eval/net_guard (0 outbound
connections). A dedicated Flask app with a TEMPORARY upload folder — never writes to the real uploads/.
    python eval/test_unified_web.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/
from flask import Flask  # noqa: E402

import rubric_web  # noqa: E402
import unified_web  # noqa: E402
from checker import content_evidence as ce  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker.run_context import RunContext  # noqa: E402
from tests.test_run_context import _fake_interp  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_responses.json"
TMP = tempfile.mkdtemp(prefix="test_unified_web_")
_app = Flask("test_unified_web", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
_app.secret_key = "test-unified-web"
_app.config["TESTING"] = True
_app.context_processor(lambda: {"lab_mode": False})
rubric_web.register(_app, TMP)
unified_web.register(_app, TMP)
client = _app.test_client()
LABELS = ["Fabricated", "Not found", "Doubtful", "Needs verification", "Unverifiable", "Verified"]   # 3C: the EN UI
LABELS_VI = ["Bịa", "Không tìm thấy", "Nghi vấn", "Cần xác minh", "Không kiểm được", "Đã xác minh"]
COUNTS = {"Fabricated": 2, "Not found": 1, "Doubtful": 0, "Needs verification": 3, "Unverifiable": 0, "Verified": 4}
STEPS = {"text_layer", "extract", "references", "verify", "score", "annotate", "content", "ai_comment"}


def _listing():
    """Files at the repo root + output/ (to make sure the test leaves no new files behind)."""
    out = set(os.listdir(ROOT))
    out |= {f"output/{x}" for x in os.listdir(ROOT / "output")} if (ROOT / "output").is_dir() else set()
    return out


def _run(online, rubric=None, timeout=600):
    data = {"pdf": (open(PDF, "rb"), "bai_demo.pdf")}
    if online:
        data["online_lookup"] = "on"
    if rubric:
        data["rubric"] = (io.BytesIO(b"rubric gia"), rubric)
    r = client.post("/run", data=data, content_type="multipart/form-data")
    data["pdf"][0].close()
    assert r.status_code == 302 and "/r/" in r.headers["Location"], (r.status_code, r.headers.get("Location"))
    job = r.headers["Location"].rstrip("/").split("/r/")[1]
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = client.get(f"/r/{job}/status").get_json()
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.5)
    assert st["status"] == "done", st
    return job, st


def _job_files(job):
    return sorted(os.listdir(os.path.join(TMP, "unified", job)))


def test_online_replay_result_page():
    os.environ["CITATION_REPLAY"] = str(REPLAY)
    try:
        before = _listing()
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            job, st = _run(online=True)
        assert att == [], att
        assert st["n_refs"] == 10 and st["verify"] == {"done": 10, "total": 10}, st
        assert st["steps"]["content"]["state"] == "bỏ qua" and st["steps"]["ai_comment"]["state"] == "đang tắt"
        html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)       # 3C: English mode
        for lab in LABELS:                                  # 3C, version 3: the number of sources carrying each label in the source table = the entry count
            assert html.count(f'</svg>{lab}</span>') == COUNTS[lab], (lab, html.count(f'</svg>{lab}</span>'))
        # 3C: «Hallucinated» and «Not found» sources (previously: red / orange rows)
        assert 'data-verdict="fabricated"' in html and 'data-verdict="not-found"' in html
        # 3B-4c: semantic comparison per abstract sentence + multi-edition books -> Vaswani, Russell & Norvig go up to VERIFIED: S̄ 52 -> 58
        # 3B-8 batch 1: dropping the leading «- » -> 6 entries' format score is no longer unfairly penalized: S̄ 58 -> 65
        assert '<strong id="citation-score" data-checked="true">65/100<' in html, "S̄ must be 65"
        assert "Sources not verified" not in html
        assert ">Off<" in html and "Content (rubric)" not in html
        # 3B-4b task 4: all 10 demo entries now have an in-body citing sentence (previously 3/10)
        # 3F round 2: the sentence is shown in the source's list of citing sentences (or, without one, as before)
        shown = html.count('<ol class="cite-list"') + html.count('<blockquote class="citing-sentence')
        assert shown >= 10 and "the sentence could not be located" not in html, shown
        vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)         # 3C: the Vietnamese counterpart
        for lab, n in zip(LABELS_VI, COUNTS.values()):
            assert vi.count(f'</svg>{lab}</span>') == n, (lab, vi.count(f'</svg>{lab}</span>'))
        assert '<strong id="citation-score" data-checked="true">65/100<' in vi and "Cần xem lại 6/10" in vi
        assert ">Tắt<" in vi and "Nội dung theo rubric" not in vi and (vi.count('<ol class="cite-list"') + vi.count('<blockquote class="citing-sentence')) >= 10
        assert _job_files(job) == [unified_web.ANNOTATED_NAME, "result.json", "state.json"], _job_files(job)      # the PDF was deleted
        res = client.get(f"/r/{job}.json")
        assert res.status_code == 200 and "attachment" in res.headers.get("Content-Disposition", "")
        data = res.get_json()
        validate(data)
        assert set(data["run"]["seconds"]) == STEPS and data["run"]["seconds"]["content"] == 0.0
        assert data["run"]["files"] == {"pdf": "bai_demo.pdf", "rubric": None}
        assert _listing() == before, _listing() ^ before
    finally:
        os.environ.pop("CITATION_REPLAY", None)
    print("result page (lookup on, real recorded responses): correct source counts for all 6 labels, has Hallucinated + Not found "
          "sources, S̄ 65, PDF deleted, JSON valid -- pass")


def test_offline_warning_zero_network():
    with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
        job, _ = _run(online=False)
    assert att == [], att
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)
    assert 'id="unchecked-note"' in html and "Sources not verified – the score only reflects completeness" in html
    assert 'id="citation-score" data-checked="false"' in html
    assert html.count("</svg>Unverifiable</span>") == 10
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
    assert 'id="unchecked-note"' in vi and "Chưa tra nguồn: điểm chỉ xét đủ thông tin và định dạng" in vi
    assert vi.count("</svg>Không kiểm được</span>") == 10
    print("lookup off: 0 connections, the «sources not verified» line is shown, the score is shown as unverified -- pass")


def test_with_rubric_content_matches_run_check():
    orig = ri.get_or_build
    ri.get_or_build = lambda *a, **k: (_fake_interp(), "test (cách hiểu giả)")
    try:
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            job, st = _run(online=False, rubric="rubric_gia.xlsx")
            ref = osc.run_check("rubric-gia.xlsx", PDF, persist=False, use_crossref=False, ctx=RunContext(PDF))
        assert att == [], att
        assert st["steps"]["content"]["state"] == "xong", st["steps"]
        data = client.get(f"/r/{job}.json").get_json()
        validate(data)
        rows = data["content"]["rows"]
        assert [r["evaluation"] for r in rows] == [it["result"] for it in ref["rows"]]
        html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)
        # 1.2.0 (content_i18n): an unknown system text is not shown in Vietnamese on the English page
        assert "Content (rubric)" in html and "Rubric interpretation source: (details only available in the Vietnamese "                                               "interface)" in html and "cách hiểu giả" not in html
        assert html.count('class="content-row"') == len(ref["rows"])
        vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
        assert "Nội dung theo rubric" in vi and "Nguồn cách hiểu rubric: test (cách hiểu giả)" in vi
        assert vi.count('class="content-row"') == len(ref["rows"])
        assert _job_files(job) == [unified_web.ANNOTATED_NAME, "result.json", "state.json"], _job_files(job)      # the PDF + rubric were deleted
    finally:
        ri.get_or_build = orig
    print(f"with a rubric: the Content section has {len(rows)} rows, matching run_check; uploaded files deleted -- pass")


def test_wait_page_and_status():
    job = "0" * 32
    d = os.path.join(TMP, "unified", job)
    os.makedirs(d, exist_ok=True)
    st = unified_web._new_state("x.pdf", None, True)
    st["status"] = "running"
    st["steps"]["pdf"]["state"] = "xong"
    st["steps"]["references"]["state"] = "xong"
    st["n_refs"] = 12
    st["steps"]["verify"]["state"] = "đang chạy"
    st["verify"] = {"done": 5, "total": 12}
    unified_web._write_state(TMP, job, st)
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)       # 3C: English mode
    for label in ("Read the essay", "Split the reference list", "Look up sources", "Score the citations",
                  "Check content against the rubric", "AI comments", "Annotate the PDF"):
        assert label in html, label
    assert "(12 sources)" in html and "(source 5 of 12)" in html and ">running<" in html
    # 3C: skipped / off steps are merged into one secondary line of text (still stating each status)
    assert "Not run this time: Check content against the rubric (skipped), AI comments (off)." in html
    assert "fetch(" in html and "cdn" not in html.lower()
    html = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)       # 3C: the Vietnamese counterpart
    for label in ("Đọc bài", "Tách danh mục tài liệu tham khảo", "Tra cứu nguồn", "Chấm điểm trích dẫn",
                  "Đối chiếu nội dung với rubric", "Nhận xét AI", "Tô bản PDF"):
        assert label in html, label
    assert "(12 nguồn)" in html and "(nguồn 5/12)" in html and ">đang chạy<" in html
    assert "Không chạy lần này: Đối chiếu nội dung với rubric (bỏ qua), Nhận xét AI (tắt)." in html
    assert "Bước hiện tại: Tra cứu nguồn (nguồn 5/12)" in html
    s = client.get(f"/r/{job}/status").get_json()
    assert s["status"] == "running" and s["verify"] == {"done": 5, "total": 12}
    # the API keeps the old state values, adding English labels
    assert s["steps"]["verify"]["state"] == "đang chạy" and s["steps"]["verify"]["state_en"] == "running"
    assert client.get("/r/not-a-job").status_code == 404
    print("waiting page: all 6 steps, progress re-read from state.json (12 entries, 5/12), nothing loaded from a CDN -- pass")


def test_check_redirects_to_root():
    os.environ.pop("CITATION_LAB", None)
    import app as app_module
    c = app_module.app.test_client()
    for p in ("/check", "/check/abc"):
        r = c.get(p)
        assert r.status_code == 302 and r.headers["Location"].endswith("/"), (p, r.status_code, r.headers.get("Location"))
    assert c.get("/").status_code == 200
    assert c.get("/rubric").status_code == 200
    print("/check redirects to /; /rubric unchanged -- pass")


if __name__ == "__main__":
    try:
        test_wait_page_and_status()
        test_online_replay_result_page()
        test_offline_warning_zero_network()
        test_with_rubric_content_matches_run_check()
        test_check_redirects_to_root()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("test_unified_web: all pass")
