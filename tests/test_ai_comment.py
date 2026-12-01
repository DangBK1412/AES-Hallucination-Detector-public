# -*- coding: utf-8 -*-
"""3B-6: the "AI comments – for reference (experimental)" step. SIMULATED OpenAI (checker.ai_comment._chat is replaced;
the real OpenAI client is blocked), self-authored demo essay (eval/fixtures/demo_essay.pdf), under eval/net_guard
(0 outbound connections).
    python eval/test_ai_comment.py
  a. toggle off -> 0 OpenAI calls (run_unified and web)
  b. toggle on but consent not confirmed -> 0 calls, reason "consent not confirmed" (checked server-side, via web)
  c. missing key -> skipped, reason "AI service key not configured", 0 calls
  d. consent given + fake key -> items in the right shape, with pdf_boxes; annotated PDF has a purple-highlighted
     sentence "AI comment: …"
  e. citations[] and overview are identical with / without the AI step
  f. OpenAI error / timeout -> errors contains step=ai_comment, the rest of the result is still complete
  g. no new files containing essay content outside the job directory; .audit_cache unchanged; logs contain no essay content
  h. essay over the character limit -> only the beginning is sent, with a note
"""
import contextlib
import copy
import io
import json
import logging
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
import unified_web  # noqa: E402
from checker import ai_comment as aic  # noqa: E402
from checker import external_ai as xa  # noqa: E402
from tests import net_guard  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
TMP = Path(tempfile.mkdtemp(prefix="test_ai_comment_"))
# a real sentence from the demo (to detect content leaks) and a sentence in the LAST content section (to check truncation)
DEMO_MARKER = "Random forests are combinations of tree predictors"
LAST_SECTION_MARKER = "Intelligent agents perceive their environment"
FAKE_REPLY = json.dumps([{"claim": DEMO_MARKER, "claim_type": "unverified_statistic", "confidence": 0.8,
                          "reason": "no source", "reason_vi": "Câu khẳng định chưa có nguồn đi kèm (giả lập)."}])


@contextlib.contextmanager
def fake_openai(reply=FAKE_REPLY, configured=True, fail=None, delay=0.0, cfg=None):
    """Replace _chat (records the prompt) and is_configured; the real OpenAI client raises if it is ever called."""
    prompts = []

    def chat(prompt, timeout, model):
        prompts.append(prompt)
        if delay:
            time.sleep(delay)
        if fail:
            raise fail
        return reply, 120, 30

    def no_real_client():
        raise AssertionError("a real OpenAI client must not be created in a test")
    saved = (aic._chat, xa.is_configured, llm_cloud._get_client, aic.load_config)
    aic._chat, xa.is_configured, llm_cloud._get_client = chat, (lambda: configured), no_real_client
    if cfg:
        base = saved[3]()
        aic.load_config = lambda: dict(base, **cfg)
    try:
        yield prompts
    finally:
        aic._chat, xa.is_configured, llm_cloud._get_client, aic.load_config = saved


def _run(**kw):
    with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(PDF, online_lookup=False, **kw)
    assert att == [], att
    validate(res)
    return res


def _app(upload):
    app = Flask("test_ai_comment", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "test-ai-comment"
    app.config["TESTING"] = True
    app.context_processor(lambda: {"lab_mode": False})
    unified_web.register(app, upload)
    return app.test_client()


def _web_run(client, **form):
    with open(PDF, "rb") as f:
        r = client.post("/run", data=dict({"pdf": (f, "bai_demo.pdf")}, **form), content_type="multipart/form-data")
    job = r.headers["Location"].rstrip("/").split("/r/")[1]
    t0 = time.time()
    while time.time() - t0 < 600:
        st = client.get(f"/r/{job}/status").get_json()
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.3)
    assert st["status"] == "done", st
    return job, st


def test_a_toggle_off_zero_calls():
    upload = str(TMP / "a")
    client = _app(upload)
    with fake_openai() as prompts:
        res = _run(external_ai=False)
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            job, st = _web_run(client)                                   # form with no external_ai
    assert att == [] and prompts == [], (att, len(prompts))
    assert res["ai_comment"]["status"] == "off" and res["ai_comment"]["enabled"] is False
    assert st["steps"]["ai_comment"]["state"] == "đang tắt"
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)       # 3C: English mode
    assert 'data-status="off"' in html and ">Off<" in html and "The document was sent to an external service" not in html
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
    assert 'data-status="off"' in vi and ">Tắt<" in vi and "Bài đã được gửi tới dịch vụ bên ngoài" not in vi
    print("a. toggle off -> 0 OpenAI calls (run_unified + web), AI section shows \"Off\" -- pass")


def test_b_no_consent_zero_calls():
    upload = str(TMP / "b")
    client = _app(upload)
    with fake_openai() as prompts:
        res = _run(external_ai=True, ai_consent=False)
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            job, st = _web_run(client, external_ai="on")                 # toggle on, do NOT send ai_consent
    assert att == [] and prompts == [], (att, len(prompts))
    assert res["ai_comment"]["status"] == "skipped" and res["ai_comment"]["note"] == aic.REASON_NO_CONSENT
    assert st["steps"]["ai_comment"]["state"] == "bỏ qua" and st["steps"]["ai_comment"]["detail"] == aic.REASON_NO_CONSENT
    data = client.get(f"/r/{job}.json").get_json()
    assert data["ai_comment"]["note"] == aic.REASON_NO_CONSENT and data["ai_comment"]["sent_at"] is None
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)
    assert "Reason: consent not confirmed. The document was not sent." in html
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
    assert "Lý do: chưa xác nhận đồng ý. Bài không được gửi đi." in vi
    print("b. toggle on, consent missing (checked server-side) -> 0 calls, reason \"consent not confirmed\" -- pass")


def test_c_no_key():
    with fake_openai(configured=False) as prompts:
        res = _run(external_ai=True, ai_consent=True)
    assert prompts == []
    assert res["ai_comment"]["status"] == "skipped" and res["ai_comment"]["note"] == aic.REASON_NO_KEY
    assert not [e for e in res["errors"] if e["step"] == "ai_comment"]
    print("c. missing key -> skipped, reason \"AI service key not configured\", 0 calls -- pass")


def test_d_items_and_purple_marks():
    out = TMP / "d_danh_dau.pdf"
    with fake_openai() as prompts:
        res = _run(external_ai=True, ai_consent=True, annotated_pdf=out, job_dir=str(TMP / "d_job"))
    ai = res["ai_comment"]
    assert prompts and ai["status"] == "done" and ai["model"] == "gpt-4o-mini" and ai["sent_at"]
    assert ai["label"] == "Nhận xét của AI – tham khảo (thử nghiệm)"
    assert len(ai["items"]) == 1, ai["items"]
    it = ai["items"][0]
    assert set(it) >= {"sentence", "page", "claim_type", "reason_vi", "pdf_boxes"}, it
    assert it["page"] == 1 and it["sentence"].startswith(DEMO_MARKER) and it["reason_vi"].endswith("(giả lập).")
    assert it["pdf_boxes"] and all(b["kind"] == "ai" and b["page"] == 1 for b in it["pdf_boxes"])
    assert ai["usage"]["calls"] == len(prompts) and ai["usage"]["prompt_tokens"] == 120 * len(prompts)
    assert res["run"]["models"]["ai_comment"] == "gpt-4o-mini" and res["run"]["annotation"]["ai_annotated"] == 1
    with fitz.open(str(out)) as doc:
        purple = [a for p in doc for a in p.annots() if a.info["subject"] == "ai"]
        assert len(purple) == 1
        a = purple[0]
        assert tuple(round(x, 2) for x in a.colors["stroke"]) == (0.74, 0.55, 0.98)
        assert a.info["content"] == "Nhận xét AI: Câu khẳng định chưa có nguồn đi kèm (giả lập)."
    assert not os.path.exists(TMP / "d_job") or os.listdir(TMP / "d_job") == []    # the AI temp folder was deleted
    print(f"d. {len(prompts)} fake calls -> 1 flagged sentence, page 1, {len(it['pdf_boxes'])} boxes, the annotated PDF has 1 "
          "purple highlight «AI comment: …» -- pass")


def test_e_citations_unchanged():
    off = _run(external_ai=False)
    with fake_openai():
        on = _run(external_ai=True, ai_consent=True)
    assert on["ai_comment"]["items"] and off["ai_comment"]["items"] == []
    assert json.dumps(on["citations"], sort_keys=True) == json.dumps(off["citations"], sort_keys=True)
    assert on["overview"] == off["overview"]
    print(f"e. citations ({len(on['citations'])} entries) and overview identical with / without the AI step -- pass")


def test_f_error_and_timeout():
    with fake_openai(fail=RuntimeError("APIConnectionError giả lập")) as prompts:
        res = _run(external_ai=True, ai_consent=True)
    assert prompts
    errs = [e for e in res["errors"] if e["step"] == "ai_comment"]
    assert len(errs) == 1 and "mọi khối đều lỗi" in errs[0]["message"], res["errors"]
    assert res["ai_comment"]["status"] == "error" and res["ai_comment"]["items"] == []
    assert len(res["citations"]) == 10 and res["overview"]["n_refs"] == 10 and res["overview"]["citation_score"] is not None
    with fake_openai(delay=0.3, cfg={"total_timeout_s": 0.2, "max_workers": 1}):
        res2 = _run(external_ai=True, ai_consent=True)
    errs2 = [e for e in res2["errors"] if e["step"] == "ai_comment"]
    assert len(errs2) == 1 and "quá thời gian" in errs2[0]["message"], res2["errors"]
    assert len(res2["citations"]) == 10 and res2["overview"]["citation_score"] is not None
    print(f"f. OpenAI error -> errors[ai_comment] «{errs[0]['message'][:60]}…»; timeout -> «{errs2[0]['message'][:50]}…»; "
          "all 10 citations present -- pass")


def _snapshot(d):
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


def _read_or_empty(p):
    """A temp file belonging to ANOTHER process may be locked (Windows) -> skipped: it isn't this test's file."""
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return b""


def test_g_no_content_outside_job():
    upload = str(TMP / "g")
    client = _app(upload)
    audit = str(ROOT / ".audit_cache")
    tmpdir = tempfile.gettempdir()
    before_audit, before_tmp, before_root = _snapshot(audit), set(os.listdir(tmpdir)), set(os.listdir(ROOT))
    records = []
    handler = logging.Handler()
    handler.emit = lambda r: records.append(r.getMessage())
    logging.getLogger().addHandler(handler)
    logging.getLogger("citation_checker.ai_comment").setLevel(logging.INFO)
    try:
        with fake_openai() as prompts, net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            job, st = _web_run(client, external_ai="on", ai_consent="on")
    finally:
        logging.getLogger().removeHandler(handler)
    assert att == [] and prompts and st["steps"]["ai_comment"]["state"] == "xong", st["steps"]
    assert _snapshot(audit) == before_audit, ".audit_cache was changed"
    assert set(os.listdir(ROOT)) == before_root, set(os.listdir(ROOT)) ^ before_root
    for name in set(os.listdir(tmpdir)) - before_tmp:                     # new temp files (another process's are skipped)
        p = os.path.join(tmpdir, name)
        if os.path.isfile(p) and os.path.getsize(p) < 50_000_000:
            assert DEMO_MARKER.encode() not in _read_or_empty(p), f"a temp file outside the job folder contains essay content: {p}"
        elif os.path.isdir(p):
            for q in _snapshot(p):
                assert DEMO_MARKER.encode() not in _read_or_empty(q), f"a temp file outside the job folder contains essay content: {q}"
    d = os.path.join(upload, "unified", job)
    assert sorted(os.listdir(d)) == [unified_web.ANNOTATED_NAME, "result.json", "state.json"], os.listdir(d)
    assert records and all(DEMO_MARKER not in m and "tree predictors" not in m for m in records), records
    assert any("prompt token" in m for m in records)
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)
    for s in ("AI comments – for reference (experimental)", "The document was sent to an external service: OpenAI, model gpt-4o-mini",
              "AI can be wrong; do not use it to reach conclusions in place of the grader", "<details>", "Reason:",
              'class="ai-mark"'):
        assert s in html, s
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
    for s in ("Nhận xét AI: chỉ để tham khảo (thử nghiệm)", "Bài đã được gửi tới dịch vụ bên ngoài: OpenAI, mô hình gpt-4o-mini",
              "AI có thể sai; không dùng thay cho người chấm để đi đến kết luận", "<details>", "Lý do:", 'class="ai-mark"'):
        assert s in vi, s
    # 3B-7: the issue type is NOT shown on the page (still in the JSON for later measurement)
    data = client.get(f"/r/{job}.json").get_json()
    ct = data["ai_comment"]["items"][0]["claim_type"]
    assert ct and ct not in html and ct not in vi and "claim_type_vi" not in data["ai_comment"]["items"][0], ct
    for label in ("ý kiến chưa ghi nguồn", "số liệu chưa có nguồn", "khái quát quá mức"):
        assert label not in html and label not in vi, label
    print(f"g. web with consent: .audit_cache unchanged, no new file outside the job folder contains essay content, the job "
          f"folder only has {sorted(os.listdir(d))}, the log only has numbers ({records[-1][:70]}…) -- pass")


def test_h_long_input_truncated():
    with fake_openai(cfg={"max_chars": 600}) as prompts:
        res = _run(external_ai=True, ai_consent=True)
    ai = res["ai_comment"]
    assert ai["status"] == "done" and ai["usage"]["truncated"] is True and ai["usage"]["sent_chars"] <= 600
    assert ai["usage"]["total_chars"] > 600
    assert ai["note"].startswith("Bài dài hơn giới hạn 600 ký tự: chỉ phân tích "), ai["note"]
    assert prompts and all(LAST_SECTION_MARKER not in p for p in prompts)   # the last section is not sent
    with fake_openai() as full:
        _run(external_ai=True, ai_consent=True)
    assert any(LAST_SECTION_MARKER in p for p in full)                       # normally it is sent
    print(f"h. 600-character limit -> sends the first {ai['usage']['sent_chars']}/{ai['usage']['total_chars']} characters, "
          f"the last section is in no request, note «{ai['note'][:60]}…» -- pass")


if __name__ == "__main__":
    test_a_toggle_off_zero_calls()
    test_b_no_consent_zero_calls()
    test_c_no_key()
    test_d_items_and_purple_marks()
    test_e_citations_unchanged()
    test_f_error_and_timeout()
    test_g_no_content_outside_job()
    test_h_long_input_truncated()
    print("ALL PASS")
