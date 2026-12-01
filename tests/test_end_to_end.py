# -*- coding: utf-8 -*-
"""3B-7 task 5: a FULL-FLOW REGRESSION test through the web (unified_web): upload page -> waiting -> result -> download
JSON -> download PDF -> delete. The self-authored demo essay (eval/fixtures/demo_essay.pdf), REPLAYED lookups
(CITATION_REPLAY), REPLAYED AI comments (CITATION_AI_REPLAY), under eval/net_guard (0 outbound connections). A dedicated
Flask app, a TEMPORARY upload folder.
    python eval/test_end_to_end.py
  1. no rubric + no AI
  2. with the department rubric (uploads/…_rubric.xlsx, local, with a saved interpretation — no LLM call) + replayed AI.
     A machine without the department rubric / a saved interpretation -> uses a FAKE interpretation (like
     eval/test_unified_web.py), printed clearly.
  Both: the score and the 10 entries' statuses match the demo's expectations and are THE SAME across both configurations;
  the JSON is valid; the PDF downloads, with the right number of marks (13; plus 3 purple sentences with AI). No new file
  containing essay content outside the job folder (repo root, logs/, output/, the real uploads/, the system temp folder,
  .audit_cache). Configuration 1: simulating 25 hours -> the job folder is cleaned up entirely.
  Configuration 2: the delete button -> the job folder is gone immediately.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fitz  # noqa: E402
from flask import Flask  # noqa: E402

import llm_cloud  # noqa: E402
import rubric_web  # noqa: E402
import unified_web  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from tests.build_demo_essay import UNSUPPORTED_CLAIMS  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_responses.json"
AI_REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_ai_responses.json"
DEPT_RUBRIC = ROOT / "uploads" / "0eb81ac14b0a42aa80e6300162875309_rubric.xlsx"   # the department-504091 rubric (not committed)
TMP = Path(tempfile.mkdtemp(prefix="test_end_to_end_"))
EXPECTED = ["VERIFIED", "VERIFIED", "NEEDS_VERIFICATION", "VERIFIED", "VERIFIED", "NEEDS_VERIFICATION", "NOT_FOUND",
            "NEEDS_VERIFICATION", "HALLUCINATED", "HALLUCINATED"]
CONTENT_MARKERS = [UNSUPPORTED_CLAIMS[0], "Random forests are combinations of tree predictors"]   # sentences that are in the demo


def _app(upload):
    app = Flask("test_end_to_end", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "test-end-to-end"
    app.config["TESTING"] = True
    app.context_processor(lambda: {"lab_mode": False})
    rubric_web.register(app, upload)
    unified_web.register(app, upload)
    return app.test_client()


def _files(d):
    out = {}
    if os.path.isdir(d):
        for root, _dirs, files in os.walk(d):
            for f in files:
                p = os.path.join(root, f)
                try:
                    out[p] = os.path.getmtime(p)
                except OSError:
                    pass
    return out


def _snapshot():
    return {"root": set(os.listdir(ROOT)), "logs": _files(ROOT / "logs"), "output": _files(ROOT / "output"),
            "uploads": _files(ROOT / "uploads"), "audit": _files(ROOT / ".audit_cache"),
            "tmp": set(os.listdir(tempfile.gettempdir()))}


def _assert_no_leak(before):
    after = _snapshot()
    for k in ("root", "logs", "output", "uploads", "audit"):
        assert after[k] == before[k], (k, set(after[k]) ^ set(before[k]))
    for name in after["tmp"] - before["tmp"]:                            # new temp files from this process or another one
        p = os.path.join(tempfile.gettempdir(), name)
        for q in ([p] if os.path.isfile(p) else list(_files(p))):
            try:
                data = open(q, "rb").read()
            except OSError:
                continue
            assert not any(m.encode() in data for m in CONTENT_MARKERS), f"a file outside the job folder contains essay content: {q}"


@contextlib.contextmanager
def _rubric_interp():
    """Department rubric + a saved interpretation -> used for real (no LLM). Missing -> a FAKE interpretation."""
    if DEPT_RUBRIC.is_file() and ri.latest(ri.file_sha256(DEPT_RUBRIC)):
        yield DEPT_RUBRIC, "department rubric 504091 (saved interpretation)"
        return
    from tests.test_run_context import _fake_interp
    orig = ri.get_or_build
    ri.get_or_build = lambda *a, **k: (_fake_interp(), "test (cách hiểu giả)")
    p = TMP / "rubric_gia.xlsx"
    p.write_bytes(b"rubric gia")
    try:
        yield p, "FAKE rubric (this machine has no department rubric / saved interpretation)"
    finally:
        ri.get_or_build = orig


def _flow(client, upload, rubric=None, ai=False):
    home = client.get("/")
    html = home.get_data(as_text=True)
    assert home.status_code == 200 and 'action="/run"' in html
    # 1.0.0: the «AI comments» checkbox only appears when usable (OPENAI_API_KEY or an AI replay file); otherwise a reason line
    from checker import config as _cfg
    if _cfg.features()["ai_comment"][0]:
        assert 'name="ai_consent"' in html
    else:
        assert 'id="ai-off"' in html and 'name="ai_consent"' not in html
    assert "/scan" not in html and "/report" not in html and "/compliance" not in html      # no links to the old flows
    data = {"pdf": (open(PDF, "rb"), "bai_demo.pdf"), "online_lookup": "on"}
    if rubric:
        data["rubric"] = (open(rubric, "rb"), "rubric_khoa.xlsx")
    if ai:
        data.update(external_ai="on", ai_consent="on")
    r = client.post("/run", data=data, content_type="multipart/form-data")
    for v in data.values():
        if isinstance(v, tuple):
            v[0].close()
    assert r.status_code == 302, r.status_code
    job = r.headers["Location"].rstrip("/").split("/r/")[1]
    wait = client.get(f"/r/{job}")                                        # the waiting page (or the result if already done)
    assert wait.status_code == 200
    t0 = time.time()
    while time.time() - t0 < 900:
        st = client.get(f"/r/{job}/status").get_json()
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.5)
    assert st["status"] == "done", st
    d = os.path.join(upload, "unified", job)
    assert sorted(os.listdir(d)) == [unified_web.ANNOTATED_NAME, "result.json", "state.json"], os.listdir(d)  # the upload was deleted
    page = client.get(f"/r/{job}?lang=en").get_data(as_text=True)       # 3C: English mode
    assert '<strong id="citation-score" data-checked="true">65/100<' in page   # 3B-8 batch 1: S̄ 58 -> 65 (dropped the leading «- »)
    for s in ("Download annotated PDF", "Delete this result",
              "The result and the annotated file will be deleted automatically after 24 hours. Download them if you need to keep them."):
        assert s in page, s
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)         # 3C: the Vietnamese counterpart
    assert '<strong id="citation-score" data-checked="true">65/100<' in vi
    for s in ("Tải PDF đã tô", "Xóa bài ngay", "Kết quả và bản PDF đã tô tự xóa sau 24 giờ. Tải về nếu cần giữ."):
        assert s in vi, s
    js = client.get(f"/r/{job}.json")
    assert js.status_code == 200 and "attachment" in js.headers["Content-Disposition"]
    res = js.get_json()
    js.close()
    validate(res)
    assert [c["status"] for c in res["citations"]] == EXPECTED, [c["status"] for c in res["citations"]]
    pdf = client.get(f"/r/{job}.pdf")
    assert pdf.status_code == 200 and pdf.data[:5] == b"%PDF-"
    with fitz.open(stream=pdf.data, filetype="pdf") as doc:
        kinds = [a.info["subject"] for p in doc for a in p.annots()]
    pdf.close()
    return job, d, st, page, res, kinds


def test_1_no_rubric_no_ai():
    upload = str(TMP / "u1")
    client = _app(upload)
    before = _snapshot()
    os.environ["CITATION_REPLAY"] = str(REPLAY)
    try:
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            job, d, st, page, res, kinds = _flow(client, upload)
    finally:
        os.environ.pop("CITATION_REPLAY", None)
    assert att == [], att
    assert st["steps"]["content"]["state"] == "bỏ qua" and st["steps"]["ai_comment"]["state"] == "đang tắt"
    assert res["content"] == {"rubric_used": False, "rows": []} and res["ai_comment"]["status"] == "off"
    assert len(kinds) == 13 and "ai" not in kinds, kinds
    assert 'data-status="off"' in page
    _assert_no_leak(before)
    # simulating 25 hours: every job file was written 25 hours ago -> the cleanup (app restart) wipes the job folder
    old = time.time() - 25 * 3600
    for f in os.listdir(d):
        os.utime(os.path.join(d, f), (old, old))
    _app(upload)
    assert not os.path.exists(d) and os.listdir(os.path.join(upload, "unified")) == []
    assert client.get(f"/r/{job}.json").status_code == 404 and client.get(f"/r/{job}.pdf").status_code == 404
    print(f"1. no rubric + no AI: upload -> waiting -> result (S̄ 65, 10 correct statuses) -> valid JSON -> PDF "
          f"({len(kinds)} marks); 0 outbound connections, no content leak; simulated 25 hours -> job folder cleaned up -- pass")
    return res


def test_2_rubric_and_ai_replay(ref=None):
    upload = str(TMP / "u2")
    client = _app(upload)
    before = _snapshot()
    os.environ["CITATION_REPLAY"], os.environ["CITATION_AI_REPLAY"] = str(REPLAY), str(AI_REPLAY)
    saved_client = llm_cloud._get_client
    llm_cloud._get_client = lambda: (_ for _ in ()).throw(AssertionError("không được tạo client OpenAI thật"))
    try:
        with _rubric_interp() as (rubric, which), net_guard.block_external() as att, \
                contextlib.redirect_stdout(io.StringIO()):
            job, d, st, page, res, kinds = _flow(client, upload, rubric=rubric, ai=True)
    finally:
        os.environ.pop("CITATION_REPLAY", None)
        os.environ.pop("CITATION_AI_REPLAY", None)
        llm_cloud._get_client = saved_client
    assert att == [], att
    assert st["steps"]["content"]["state"] == "xong" and st["steps"]["ai_comment"]["state"] == "xong", st["steps"]
    assert res["content"]["rubric_used"] and res["content"]["status"] == "done" and res["content"]["rows"]
    ai = res["ai_comment"]
    assert ai["status"] == "done" and ai["replayed"] is True and len(ai["items"]) == 3, ai["status"]
    norm = lambda x: " ".join(x.lower().split())  # noqa: E731
    assert all(any(norm(c)[:50] in norm(it["sentence"]) for it in ai["items"]) for c in UNSUPPORTED_CLAIMS)
    assert kinds.count("ai") == 3 and len(kinds) == 16, kinds
    for s in ("Content (rubric)", "Replaying recorded AI responses for the demo document", "AI can be wrong",
              "(click to see the context)"):
        assert s in page, s
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
    for s in ("Nội dung theo rubric", "Phát lại phản hồi AI đã ghi cho tiểu luận demo", "AI có thể sai",
              "(bấm để xem ngữ cảnh)"):
        assert s in vi, s
    assert ai["items"][0]["claim_type"] not in page                       # the issue type isn't displayed
    if ref is not None:                                                   # AI / rubric don't change the citation part
        assert json.dumps(res["citations"], sort_keys=True) == json.dumps(ref["citations"], sort_keys=True)
        assert res["overview"] == ref["overview"]
    _assert_no_leak(before)
    r = client.post(f"/r/{job}/delete")
    assert r.status_code == 302 and not os.path.exists(d)
    assert client.get(f"/r/{job}.json").status_code == 404
    print(f"2. {which} + replayed AI: {len(res['content']['rows'])} rubric rows, AI flags 3/3 unsourced sentences (purple), "
          f"PDF {len(kinds)} marks; citations/overview same as configuration 1; 0 outbound connections, no content leak; "
          "delete button -> job folder gone -- pass")


if __name__ == "__main__":
    ref = test_1_no_rubric_no_ai()
    test_2_rubric_and_ai_replay(ref)
    print("ALL PASS")
