# -*- coding: utf-8 -*-
"""A long step-error detail on the wait page: it is clipped for display only AFTER translation, so the English UI still
shows English (before the fix the stored detail was cut at 160 characters, the closing ")." was lost and message_en no
longer matched). Checks the status JSON and the server-rendered wait page, in VI and EN. No network, no PDF processing.
    python tests/test_wait_detail_lang.py
"""
import html as _html
import os
import re
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()
from flask import Flask  # noqa: E402

import ui_view  # noqa: E402
import unified_web  # noqa: E402

TMP = tempfile.mkdtemp(prefix="test_wait_detail_")
_app = Flask("test_wait_detail", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
_app.secret_key = "test-wait-detail"
_app.config["TESTING"] = True
_app.context_processor(lambda: {"lab_mode": False})
unified_web.register(_app, TMP)
client = _app.test_client()

# a realistic extract failure: the wrapper from checker/unified_run + a long multi-line technical detail (stderr)
TECH = "RuntimeError: pdf_to_markdown failed (exit code 1): " + "Traceback line\n" * 30 + "OpenBLAS error…"
MSG_VI = f"Không trích được nội dung bài nộp từ PDF ({TECH})."
VI_WRAPPER = "Không trích được nội dung bài nộp từ PDF"
EN_WRAPPER = "Could not extract the submission's content from the PDF"
VN = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯẠ-ỹ]")


def _job_with_error():
    job_id = uuid.uuid4().hex
    os.makedirs(os.path.join(TMP, "unified", job_id))
    st = unified_web._new_state("bai.pdf", None, online_lookup=False)
    st["status"] = "running"
    unified_web._write_state(TMP, job_id, st)
    unified_web._on_progress(TMP, job_id, {"step": "extract", "phase": "error", "message": MSG_VI})
    return job_id


def test_a_stored_in_full():
    job_id = _job_with_error()
    st = unified_web._read_state(TMP, job_id)
    assert st["steps"]["pdf"]["detail"] == MSG_VI, st["steps"]["pdf"]
    print("a. the stored step detail keeps the full message (no cut before translation) -- pass")
    return job_id


def test_b_status_json(job_id):
    d = client.get(f"/r/{job_id}/status").get_json()["steps"]["pdf"]
    assert d["detail"].startswith(VI_WRAPPER) and len(d["detail"]) <= ui_view.DETAIL_MAX, d["detail"]
    assert d["detail_en"].startswith(EN_WRAPPER) and len(d["detail_en"]) <= ui_view.DETAIL_MAX, d["detail_en"]
    assert not VN.search(d["detail_en"]), d["detail_en"]
    print("b. status JSON: detail (VI) and detail_en (EN) both clipped to", ui_view.DETAIL_MAX, "chars; EN has no Vietnamese -- pass")


def test_c_wait_page(job_id):
    for lang, wrapper, other in (("vi", VI_WRAPPER, EN_WRAPPER), ("en", EN_WRAPPER, VI_WRAPPER)):
        html = client.get(f"/r/{job_id}?lang={lang}").get_data(as_text=True)
        m = re.search(r'<li data-step="pdf"[^>]*>.*?<span class="state">(.*?)</span>', html, re.S)
        assert m, html[:2000]
        shown = _html.unescape(m.group(1))
        assert wrapper in shown and other not in shown, (lang, shown)
        assert len(shown.split(": ", 1)[1]) <= ui_view.DETAIL_MAX + 20, (lang, len(shown))
        if lang == "en":
            assert not VN.search(re.sub(r"&#\d+;|&\w+;", "", shown)), shown
    print("c. wait page (server-rendered): VI shows the Vietnamese wrapper, EN the English one, both clipped -- pass")


def test_d_clip_after_translate():
    long_vi = "Lỗi khi tra cứu nguồn (" + "x" * 300 + ")."
    assert unified_web.message_en(ui_view.clip_detail(long_vi)) == ui_view.clip_detail(long_vi), "cutting first breaks the match"
    assert ui_view.clip_detail(unified_web.message_en(long_vi)).startswith("Error while looking up sources")
    print("d. clip_detail(message_en(x)) translates; message_en(clip_detail(x)) would not -- pass")


if __name__ == "__main__":
    jid = test_a_stored_in_full()
    test_b_status_json(jid)
    test_c_wait_page(jid)
    test_d_clip_after_translate()
    print("test_wait_detail_lang: all pass")
