# -*- coding: utf-8 -*-
"""
Tests `checker/rubric_loader.py` (round 32, item 2) and `compliance_checks_v1.py` reading parameters from the
rubric (item 3).
    python eval/test_rubric_loader.py
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import rubric_loader as rl  # noqa: E402

# Fix 2026-11-06: previously used a real essay in uploads/ (36 content pages; lost, not recoverable). Now uses a
# HANDWRITTEN fixture base.pdf: 5 content pages (CHAPTER 1 p.4 -> before REFERENCES p.9), Times New Roman 13.
BASE = ROOT / "tests" / "fixtures" / "seeded" / "base.pdf"
BASE_CONTENT_PAGES = 5


def _write(d):
    p = Path(tempfile.mkdtemp()) / "r.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return p


def main():
    # --- valid default rubric (QĐ 2020) ---
    rubric, errors = rl.load_rubric(rl.DEFAULT_RUBRIC_PATH)
    assert not errors, errors
    assert rubric["stream"] == "khóa luận" and len(rubric["criteria"]) == 76  # round 33b: STRUCT13-ABSTRACT-01 split into 4 subs (vi/en/length-vi/length-en)
    assert rl.params_for(rubric, "check_content_pages") == {"min_pages": 40}
    assert rl.params_for(rubric, "check_abbreviations") == {"acronym_threshold": 5, "min_uses": 3}, "must MERGE params from 2 different criteria calling the same function"
    assert rl.content_hash(rubric) == rubric["content_hash"], "content_hash must be computed correctly on its own"

    # --- test battery: invalid schema ---
    _, errs = rl.load_rubric(_write({"name": "x"}))  # missing version/stream/criteria
    assert errs and any("version" in e for e in errs) and any("stream" in e for e in errs)

    _, errs = rl.load_rubric(_write({"name": "x", "version": "1", "stream": "khóa luận",
                                     "criteria": [{"id": "A", "kind": "linh tinh"}]}))
    assert errs and any("kind=" in e and "criteria[0]" in e for e in errs)

    _, errs = rl.load_rubric(_write({"name": "x", "version": "1", "stream": "khóa luận",
                                     "criteria": [{"id": "A", "kind": "tất định"}]}))   # missing check
    assert errs and any("check.function" in e for e in errs)

    # --- parameter with wrong type ---
    _, errs = rl.load_rubric(_write({"name": "x", "version": "1", "stream": "khóa luận", "criteria": [
        {"id": "A", "kind": "tất định", "check": {"function": "check_content_pages", "params": {"min_pages": "bốn mươi"}}}]}))
    assert errs and any("min_pages" in e and "phải là số" in e for e in errs)

    # --- pointing to a check function that does not exist ---
    _, errs = rl.load_rubric(_write({"name": "x", "version": "1", "stream": "khóa luận", "criteria": [
        {"id": "A", "kind": "tất định", "check": {"function": "check_khong_ton_tai", "params": {}}}]}))
    assert errs and any("check_khong_ton_tai" in e and "criteria[0]" in e for e in errs)

    # --- valid params but for a function NOT YET parameterized (empty dict in the registry) ---
    _, errs = rl.load_rubric(_write({"name": "x", "version": "1", "stream": "khóa luận", "criteria": [
        {"id": "A", "kind": "tất định", "check": {"function": "check_page_number", "params": {"vi_tri": "giữa"}}}]}))
    assert errs and any("vi_tri" in e and "không được khai báo" in e for e in errs)

    print("test_rubric_loader (valid test battery): pass")

    # --- Item 3: change min_pages 40 -> 5 in the TEST rubric (does not change the real rubric) -> base.pdf (5 pages) flips "không đạt" -> "đạt" ---
    live = json.loads(rl.DEFAULT_RUBRIC_PATH.read_text(encoding="utf-8"))
    for c in live["criteria"]:
        if c["id"] == "STRUCT-CONTENT-PAGECOUNT-02":
            c["check"]["params"]["min_pages"] = BASE_CONTENT_PAGES
    test_rubric_path = _write(live)
    try:
        f_before = next(x for x in cc.run_all(BASE) if x["clause_id"] == "STRUCT-CONTENT-PAGECOUNT-02")
        assert f_before["status"] == "không đạt", f_before   # default (40 pages): base has 5 pages -> fails
        assert f"chỉ {BASE_CONTENT_PAGES} trang" in f_before["message"], f_before
        cc.reload_rubric_params(test_rubric_path)
        f_after = next(x for x in cc.run_all(BASE) if x["clause_id"] == "STRUCT-CONTENT-PAGECOUNT-02")
        assert f_after["status"] == "đạt", f_after           # test rubric (5 pages): 5 >= 5 -> passes
        assert cc.PROJECT_MIN_CONTENT_PAGES == BASE_CONTENT_PAGES
    finally:
        cc.reload_rubric_params()   # RESTORE the default -- the test rubric must not leak into other tests that run later in the same process
    assert cc.PROJECT_MIN_CONTENT_PAGES == 40, "must restore the correct default (must not alter the real rubric on disk)"
    rubric_on_disk, errs2 = rl.load_rubric(rl.DEFAULT_RUBRIC_PATH)
    assert not errs2 and rl.params_for(rubric_on_disk, "check_content_pages") == {"min_pages": 40}, "the REAL rubric file on disk must not be overwritten by the test"
    print("test_rubric_loader (Item 3, min_pages 40->5 on the test rubric, base.pdf flips không đạt -> đạt, real rubric unchanged): pass")

    # --- round 33, item 2: TNR_SINGLE_LINE_RATIO is only calibrated for Times New Roman 13pt -- rubric requires Arial 12
    # -> check_line_spacing (FMT-LINESPACING-01) must return "không kiểm được", must NOT use the wrong-font constant to conclude ---
    live2 = json.loads(rl.DEFAULT_RUBRIC_PATH.read_text(encoding="utf-8"))
    for c in live2["criteria"]:
        if c["id"] == "FMT-FONT-01":
            c["check"]["params"]["font_name"] = "Arial"
            c["check"]["params"]["font_size_pt"] = 12
    arial_rubric_path = _write(live2)
    try:
        f_before = next(x for x in cc.run_all(BASE) if x["clause_id"] == "FMT-LINESPACING-01")
        assert f_before["status"] in ("đạt", "không đạt"), f_before   # QĐ 2020 rubric (Times 13): reaches a conclusion (đạt/không đạt)
        cc.reload_rubric_params(arial_rubric_path)
        f_after = next(x for x in cc.run_all(BASE) if x["clause_id"] == "FMT-LINESPACING-01")
        assert f_after["status"] == "không kiểm được", f_after
        assert "Times New Roman" in f_after["message"] and "13" in f_after["message"] and "Arial" in f_after["message"] and "12" in f_after["message"], f_after
    finally:
        cc.reload_rubric_params()
    assert cc.FONT_NAME == "Times New Roman" and cc.FONT_SPEC_SIZE == 13.0, "must restore the correct default"
    print("test_rubric_loader (Item 2 round 33, blocks the wrong-font TNR constant -- Arial 12 rubric -> FMT-LINESPACING-01 'không kiểm được'): pass")


if __name__ == "__main__":
    main()
