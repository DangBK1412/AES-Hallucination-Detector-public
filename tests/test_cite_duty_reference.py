# -*- coding: utf-8 -*-
"""1.2.0: CITE-DUTY-01 is for reference only in the rubric part (one_step_check.REFERENCE_ONLY): not counted as pass /
fail, not listed as «not met», shown with one reason sentence (VI / EN) because the in-text matcher's flags are not
shown (in_text.display = "links_only"). Self-authored findings; the result page rendered with the demo essay's
result (tests/fixtures/demo_essay.pdf, recorded lookups replayed) and the demo rubric's content block."""
import contextlib
import copy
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
import ui_i18n  # noqa: E402
import unified_web  # noqa: E402
from checker import lookup_replay  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests import net_guard  # noqa: E402

FINDINGS = [   # self-authored, in the form compliance_checks_v1 returns
    {"clause_id": "CITE-DUTY-01", "sub": "presence", "status": "không kiểm được", "message": "x"},
    {"clause_id": "CITE-DUTY-01", "sub": "xref", "status": "không đạt",
     "message": "10 mục (source_checker; 0 mục nghi bị gộp), 9 nguồn được trích trong bài: 1 mục trong danh mục KHÔNG "
                "được trích, 2 trích dẫn KHÔNG có trong danh mục."},
    {"clause_id": "REFLIST-SORT-01", "sub": None, "status": "không đạt",
     "message": "2 cặp mục liên tiếp KHÔNG xếp ABC theo họ tác giả (so sánh bỏ dấu, trong từng khối ngôn ngữ)."},
    {"clause_id": "REFLIST-APA-STYLE-01", "sub": None, "status": "đạt", "message": "y"},
]


def test_evaluate_row():
    row = {"kind": ri.KIND_GROUP, "groups": ["tai_lieu_tham_khao", "trich_dan"]}
    res = osc.evaluate_row(row, FINDINGS, None)
    assert res["counts"] == {"đạt": 1, "không đạt": 1, "không kiểm được": 0, "không áp dụng": 0}, res["counts"]
    assert [i["clause_id"] for i in res["issues"]] == ["REFLIST-SORT-01"]
    assert all(u["clause_id"] != "CITE-DUTY-01" for u in res["unchecked"])
    assert sum(sum(g["counts"].values()) for g in res["per_group"]) == 2
    assert [(r["clause_id"], r["sub"], r["status"], r["reason"]) for r in res["reference_only"]] == [
        ("CITE-DUTY-01", "presence", "không kiểm được", "links_only"), ("CITE-DUTY-01", "xref", "không đạt", "links_only")]
    # a row that does not link the citation group: no reference line
    res2 = osc.evaluate_row({"kind": ri.KIND_GROUP, "groups": ["tai_lieu_tham_khao"]}, FINDINGS, None)
    assert res2["reference_only"] == [] and res2["counts"]["không đạt"] == 1


def test_page():
    tmp = tempfile.mkdtemp(prefix="test_cite_duty_")
    app = Flask("test_cite_duty", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "t"
    app.context_processor(lambda: {"lab_mode": False})
    rubric_web.register(app, tmp)
    unified_web.register(app, tmp)
    client = app.test_client()
    with net_guard.block_external() as att, lookup_replay.replay(str(ROOT / "tests/fixtures/demo_essay_responses.json")), \
            contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(ROOT / "tests/fixtures/demo_essay.pdf", online_lookup=True)
    assert att == [], att
    content = json.loads((ROOT / "tests/fixtures/demo_rubric_content.json").read_text(encoding="utf-8"))
    row = next(r for r in content["rows"] if r["evaluation"]["type"] == "group")
    row["evaluation"] = osc.evaluate_row({"kind": ri.KIND_GROUP, "groups": ["tai_lieu_tham_khao", "trich_dan"]},
                                         FINDINGS, None)
    res = dict(copy.deepcopy(res), content=content)
    job = uuid.uuid4().hex
    d = Path(tmp) / "unified" / job
    d.mkdir(parents=True)
    res["run"]["files"] = {"pdf": "demo_essay.pdf", "rubric": "demo_rubric.xlsx"}
    (d / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    st = unified_web._new_state("demo_essay.pdf", "demo_rubric.xlsx", True)
    st["status"] = "done"
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    for lang in ("vi", "en"):
        html = client.get(f"/r/{job}?lang={lang}").get_data(as_text=True)
        line = ui_i18n.text("nd.tham_khao", lang, ma="CITE-DUTY-01") + " " + ui_i18n.text("nd.tham_khao_ly_do.links_only", lang)
        assert html.count('class="muted reference-only"') == 1 and line in html, lang
        assert "CITE-DUTY-01/xref:" not in html and "2 trích dẫn KHÔNG có trong danh mục" not in html, lang
        assert ui_i18n.text("nd.khong_dat", lang, n=1) in html, lang
    print("CITE-DUTY-01: not counted, not listed as not met, one reference line with its reason in VI and EN")


if __name__ == "__main__":
    test_evaluate_row()
    test_page()
    print("test_cite_duty_reference: ALL PASS")
