# -*- coding: utf-8 -*-
"""3C: bilingual UI text (ui_i18n.py, static/i18n/vi.json + en.json). Under eval/net_guard, a dedicated Flask app,
a TEMPORARY upload folder, a self-authored demo essay + REPLAYED lookups.
    python eval/test_ui_i18n.py
  a. both dictionaries share the same key set, no empty values, same {…} placeholders for each key
  b. every key used by templates / UI code exists in the dictionary (no key is missing)
  c. defaults to Vietnamese; ?lang=en switches to English and sets a cookie; the cookie keeps the choice next time; an unknown value -> default
  d. the visible text (tags, script, style stripped) of the input / waiting / result pages contains no internal codes, in both languages
  e. each source's reason is built from structured fields (the reason string itself is not translated): every status of the demo essay
     produces a sentence in both languages, with no token_sort_ratio or internal codes; the "Suspicious" case is hand-crafted; missing
     data -> shows the raw reason
"""
import contextlib
import html.parser
import io
import json
import os
import re
import shutil
import string
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from flask import Flask  # noqa: E402

import rubric_web  # noqa: E402
import ui_i18n  # noqa: E402
import unified_web  # noqa: E402
from tests import net_guard  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_responses.json"
TMP = tempfile.mkdtemp(prefix="test_ui_i18n_")
INTERNAL = ("HALLUCINATED", "NOT_FOUND", "SUSPICIOUS", "NEEDS_VERIFICATION", "UNVERIFIABLE", "VERIFIED", "claim_type",
            "token_sort", "partial_ratio", "best_match", "author_year_match", "strict_score", "None", "null", "st-red")
STATE_VALUES_VI = ("đang chạy", "bỏ qua", "đang tắt")      # values stored in state.json: must not leak into the English version
_app = Flask("test_ui_i18n", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
_app.secret_key = "test-ui-i18n"
_app.config["TESTING"] = True
_app.context_processor(lambda: {"lab_mode": False})
rubric_web.register(_app, TMP)
unified_web.register(_app, TMP)


def dicts():
    return {lang: json.loads((ROOT / "static" / "i18n" / f"{lang}.json").read_text(encoding="utf-8")) for lang in ui_i18n.LANGS}


def fields(s):
    return sorted({f for _, f, _, _ in string.Formatter().parse(s) if f})


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        for k, v in attrs:                       # text users see / screen readers read
            if k in ("aria-label", "title", "alt", "placeholder") and v:
                self.out.append(v)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def visible(page):
    p = _Text()
    p.feed(page)
    return " ".join(" ".join(p.out).split())


def used_keys():
    keys = set()
    for p in list((ROOT / "templates").glob("unified_*.html")) + [ROOT / "templates" / "_unified_base.html"]:
        keys |= set(re.findall(r"""ui\(\s*['"]([\w.\- ]+)['"]""", p.read_text(encoding="utf-8")))
    for p in (ROOT / "unified_web.py", ROOT / "ui_view.py"):
        if p.exists():
            src = p.read_text(encoding="utf-8")
            keys |= set(re.findall(r"""["']((?:flash|ly_do|loi|kq|dc|cho|buoc|cc|nguon|kl|trang_thai|ai|nd|pdf|chung|rong)\.[\w.\- ]+)["']""", src))
    return keys


def test_a_same_keys():
    d = dicts()
    vi, en = d["vi"], d["en"]
    assert set(vi) == set(en), ("thiếu ở en", sorted(set(vi) - set(en)), "thiếu ở vi", sorted(set(en) - set(vi)))
    for k in vi:
        assert vi[k].strip() and en[k].strip(), f"giá trị rỗng: {k}"
        assert fields(vi[k]) == fields(en[k]), (k, fields(vi[k]), fields(en[k]))
    labels = {k: (vi[k], en[k]) for k in vi if k.startswith("kl.")}
    assert [v[0] for v in labels.values()] == ["Bịa", "Không tìm thấy", "Nghi vấn", "Cần xác minh", "Không kiểm được",
                                              "Đã xác minh"], labels
    assert [v[1] for v in labels.values()] == ["Fabricated", "Not found", "Doubtful", "Needs verification", "Unverifiable",
                                              "Verified"], labels
    print(f"a. both dictionaries share {len(vi)} keys, same placeholders; 6 labels correct in both languages -- pass")


def test_b_no_missing_key():
    d = dicts()["vi"]
    keys = used_keys()
    dyn = {k for k in keys if k.endswith(".")}                 # dynamically-composed prefix (e.g. "kl." + code) — checked separately below
    # error prefix (ui_view.error_view appends .tieu_de / .goi_y): both sub-keys must be present
    loi = {k for k in keys if k.startswith("loi.") and k not in d and f"{k}.tieu_de" in d}
    for k in loi:
        assert f"{k}.goi_y" in d, k
    import ui_view
    for step in ui_view.ERROR_STEPS:
        assert f"loi.{step}.tieu_de" in d and f"loi.{step}.goi_y" in d, step
    miss = sorted(k for k in keys - dyn - loi if k not in d)
    assert not miss, miss
    for code in ("HALLUCINATED", "NOT_FOUND", "SUSPICIOUS", "NEEDS_VERIFICATION", "UNVERIFIABLE", "VERIFIED"):
        assert f"kl.{code}" in d
    for st in unified_web.STATE_CSS:
        assert f"trang_thai.{st}" in d, st
    for key, _label, _steps in unified_web.UI_STEPS:
        assert f"buoc.{key}" in d, key
    print(f"b. all {len(keys - dyn)} keys used in templates / code exist in the dictionary -- pass")


def test_c_lang_choice():
    c = _app.test_client()
    h = c.get("/").get_data(as_text=True)
    assert '<html lang="vi">' in h and "Tải bài lên để kiểm tài liệu tham khảo" in h
    r = c.get("/?lang=en")
    h = r.get_data(as_text=True)
    assert '<html lang="en">' in h and "Upload an essay to check its references" in h
    assert "lang=en" in r.headers.get("Set-Cookie", ""), r.headers.get("Set-Cookie")
    h = c.get("/").get_data(as_text=True)                       # cookie keeps the choice
    assert '<html lang="en">' in h, "cookie không giữ tiếng Anh"
    h = c.get("/?lang=vi").get_data(as_text=True)
    assert '<html lang="vi">' in h
    h = _app.test_client().get("/?lang=xx").get_data(as_text=True)
    assert '<html lang="vi">' in h, "giá trị lạ phải về mặc định tiếng Việt"
    assert 'href="/?lang=en"' in h and 'href="/?lang=vi"' in h
    print("c. defaults to vi; ?lang=en switches language + sets cookie; cookie keeps the choice; unknown value -> vi -- pass")


def _done_job(online=True):
    c = _app.test_client()
    data = {"pdf": (open(PDF, "rb"), "bai_demo.pdf")}
    if online:
        data["online_lookup"] = "on"
    r = c.post("/run", data=data, content_type="multipart/form-data")
    data["pdf"][0].close()
    job = r.headers["Location"].rstrip("/").split("/r/")[1]
    t0 = time.time()
    while time.time() - t0 < 600:
        st = c.get(f"/r/{job}/status").get_json()
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.5)
    assert st["status"] == "done", st
    return job


def _bad_words(text):
    return [w for w in INTERNAL if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text)]


def test_d_no_internal_codes():
    os.environ["CITATION_REPLAY"] = str(REPLAY)
    try:
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            jobs = [_done_job(True), _done_job(False)]
    finally:
        os.environ.pop("CITATION_REPLAY", None)
    assert att == [], att
    wjob = "1" * 32
    os.makedirs(os.path.join(TMP, "unified", wjob), exist_ok=True)
    st = unified_web._new_state("x.pdf", None, True)
    st.update(status="running", n_refs=12, verify={"done": 5, "total": 12})
    st["steps"]["verify"]["state"] = "đang chạy"
    unified_web._write_state(TMP, wjob, st)
    n = 0
    for lang in ui_i18n.LANGS:
        for path in ["/", f"/r/{wjob}"] + [f"/r/{j}" for j in jobs]:
            page = _app.test_client().get(f"{path}?lang={lang}").get_data(as_text=True)
            text = visible(page)
            assert not _bad_words(text), (lang, path, _bad_words(text), text[:300])
            if lang == "en":
                assert not [w for w in STATE_VALUES_VI if w in text], (path, text[:300])
            n += 1
    print(f"d. {n} pages (input, waiting, result with/without lookup) x 2 languages: no internal codes in visible text -- pass")
    return jobs


def test_e_reasons(jobs):
    """Refinement of C: the reason is built from structured fields; every status of the demo essay produces a sentence in both languages."""
    import ui_view
    seen = set()
    for job in jobs:
        res = json.loads((Path(TMP) / "unified" / job / "result.json").read_text(encoding="utf-8"))
        online = res["run"]["online_lookup"]
        for c in res["citations"]:
            assert ui_view.reason_key(c, online) is not None, (c["status"], "không dựng được câu cho mục demo")
            for lang in ui_i18n.LANGS:
                s = ui_view.reason_text(c, online, lang)
                assert s and s != c.get("reason") and not _bad_words(s) and "token_sort" not in s, (lang, c["status"], s)
                assert "{" not in s and "}" not in s, s
            seen.add(c["status"])
    assert seen == {"VERIFIED", "NEEDS_VERIFICATION", "NOT_FOUND", "HALLUCINATED", "UNVERIFIABLE"}, seen
    # hand-crafted case for a status missing from the demo (Suspicious) + a case with insufficient data -> raw reason
    bm = {"title": "Example study", "source": "CrossRef", "similarity": 1.0}
    aym = {"author": False, "year": True, "candidate_author": "Smithson", "candidate_year": 2020}
    c = {"status": "SUSPICIOUS", "raw": "Nguyen, A. (2020). Example study.", "year": "2020", "best_match": bm,
         "author_year_match": aym, "reason": "x"}
    assert ui_view.reason_text(c, True, "vi").startswith("Tên khớp bản ghi trên Crossref, nhưng tác giả đầu khác")
    assert ui_view.reason_text(c, True, "en").startswith("The title matches a record on Crossref, but the first author differs")
    c2 = dict(c, author_year_match=dict(aym, author=True, year=True))
    assert "DOI hoặc liên kết" in ui_view.reason_text(c2, True, "vi")
    c3 = {"status": "HALLUCINATED", "best_match": None, "author_year_match": {}, "reason": "lý do gốc"}
    assert ui_view.reason_text(c3, True, "en") == "lý do gốc", "không dựng được -> reason gốc"
    print(f"e. reason built from structured fields: {len(seen)} demo statuses x 2 languages all produce a sentence, no internal codes; "
          "hand-crafted Suspicious case; missing data -> raw reason -- pass")


if __name__ == "__main__":
    try:
        test_a_same_keys()
        test_b_no_missing_key()
        with net_guard.block_external() as attempts:
            test_c_lang_choice()
        assert attempts == [], attempts
        jobs = test_d_no_internal_codes()
        test_e_reasons(jobs)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("ALL PASS")
