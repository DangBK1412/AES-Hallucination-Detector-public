# -*- coding: utf-8 -*-
"""1.2.0: fixed UI texts of the result page, checked on the rendered page (self-authored in-text demo
tests/fixtures/demo_in_text.pdf, recorded lookups replayed, no network):
  - the «not yet matched» group's explanation (VI / EN);
  - the DOI row of a source's comparison when the found record has no DOI (the demo's LeCun et al. entry)."""
import contextlib
import io
import json
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from flask import Flask  # noqa: E402

import rubric_web  # noqa: E402
import unified_web  # noqa: E402
from checker import lookup_replay  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests import net_guard  # noqa: E402

EXPECTED = {
    "vi": ["Có thể do định dạng danh mục hoặc nguồn chưa được liệt kê — hãy tự kiểm.", "bản ghi tìm thấy không có DOI"],
    "en": ["May be caused by the reference-list format or by a source missing from the list — check by hand.",
           "the found record has no DOI"],
}
GONE = ["Thường do định dạng danh mục; không có nghĩa là thiếu nguồn.",
        "Usually caused by the reference-list format; it does not mean a source is missing.",
        "the result does not record the DOI of the record", "kết quả không ghi DOI của bản ghi"]


def _page():
    tmp = tempfile.mkdtemp(prefix="test_ui_texts_")
    app = Flask("test_ui_texts", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "t"
    app.context_processor(lambda: {"lab_mode": False})
    rubric_web.register(app, tmp)
    unified_web.register(app, tmp)
    with net_guard.block_external() as att, lookup_replay.replay(str(ROOT / "tests/fixtures/demo_essay_responses.json")), \
            contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(ROOT / "tests/fixtures/demo_in_text.pdf", online_lookup=True)
    assert att == [], att
    job = uuid.uuid4().hex
    d = Path(tmp) / "unified" / job
    d.mkdir(parents=True)
    res["run"]["files"] = {"pdf": "demo_in_text.pdf", "rubric": None}
    (d / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    st = unified_web._new_state("demo_in_text.pdf", None, True)
    st["status"] = "done"
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    client = app.test_client()
    return {lang: client.get(f"/r/{job}?lang={lang}").get_data(as_text=True) for lang in ("vi", "en")}


def test_texts():
    pages = _page()
    for lang, html in pages.items():
        for t in EXPECTED[lang]:
            assert t in html, (lang, t)
        for t in GONE:
            assert t not in html, (lang, t)
    print("fixed texts present in VI and EN, old texts gone")


if __name__ == "__main__":
    test_texts()
    print("test_ui_texts_1_2: ALL PASS")
