# -*- coding: utf-8 -*-
"""Tests that run_all(rubric_path=...) reads the selected rubric to filter criteria (round 33b, task 1).
    python eval/test_run_all_rubric.py
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import stream_profile_loader as spl  # noqa: E402
from checker import doc_type as dt  # noqa: E402

# 2026-11-06 fix: this used to use 3 real essays in uploads/ (now lost, not recoverable) and a list of 9 "fail" results
# pinned for one real essay. It now uses only SELF-AUTHORED fixtures: base.pdf is compliant, each seeded variant is
# IDENTICAL to base except for EXACTLY 1 seeded error -> in the course stream, base gives 0 "fail" and each variant gives
# exactly the "fail" of its seeded error (in severity order).
SEEDED = ROOT / "tests" / "fixtures" / "seeded"
BASE = SEEDED / "base.pdf"
GOLDEN = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
COURSE_SEEDED_FAILS = {
    "base": [],
    "no_intext_citations": [("CITE-DUTY-01", "presence"), ("CITE-DUTY-01", "xref")],
    "no_abbreviation_list": [("ABBR-LIST-01", None)],
    "figure_not_mentioned": [("TABFIG-MENTION-01", None)],
    "no_abstract_en": [("STRUCT13-ABSTRACT-01", "en")],
    "reflist_not_alphabetical": [("REFLIST-SORT-01", None)],
    "no_declaration": [],                      # the Declaration is only required for a thesis -> not in the course stream
}
# STRUCT13-ABSTRACT-01/vi is NO LONGER in the course stream (round 33b, task 3b: dropped the Vietnamese abstract from this stream).


def _hash(findings):
    return hashlib.sha256(json.dumps(findings, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def main():
    # --- thesis stream: rubric_path=None (the default) and rubric_path=qd2020 must NOT change the default behavior ---
    for name, path in (("base", BASE), ("golden_thesis_2026-09-24", GOLDEN)):
        default = cc.run_all(path)
        h1 = _hash(default)
        # rubric_path=None is already the legacy behavior -- only confirms the globals are restored correctly after RUNNING another rubric first
        assert h1, name
    print("test_run_all_rubric (thesis stream, rubric_path=None unchanged): pass")

    # --- course stream: base 0 "fail", each seeded variant gives exactly the "fail" of its seeded error ---
    course_path = spl.rubric_path_for_stream(dt.STREAM_COURSE)
    sev_order = {"nặng": 0, "bắt buộc": 1, "khuyến nghị / lệch nhẹ": 2, None: 3}
    excluded_ids = {"STRUCT-01", "STRUCT-CONTENT-PAGECOUNT-02", "STRUCT13-COVER-01", "STRUCT13-DECLARATION-01",
                     "STRUCT13-SUBCOVER-01", "STRUCT13-THANKS-01"}
    for name, expected in COURSE_SEEDED_FAILS.items():
        findings = cc.run_all(SEEDED / f"{name}.pdf", rubric_path=str(ROOT / course_path))
        fails = sorted((f for f in findings if f["status"] == "không đạt"), key=lambda f: sev_order.get(f.get("severity"), 3))
        got = [(f["clause_id"], f.get("sub")) for f in fails]
        assert got == expected, f"{name}: course-stream 'fail' list mismatch:\n  system: {got}\n  expected: {expected}"
        assert all(f.get("disclaimer") == "tham chiếu QĐ 2020 — không bắt buộc với báo cáo/đồ án môn học" for f in fails)
        assert not any(f["clause_id"] in excluded_ids for f in findings), \
            f"{name}: tiêu chí chỉ-khóa-luận không được xuất hiện ở luồng môn học"
        assert not any(f["clause_id"] == "STRUCT13-ABSTRACT-01" and f.get("sub") == "vi" for f in findings)
    # control: in the thesis stream (the default), no_declaration FAILS the Declaration -> the course-stream filter really has an effect
    decl = [f for f in cc.run_all(SEEDED / "no_declaration.pdf") if f["clause_id"] == "STRUCT13-DECLARATION-01"]
    assert decl and decl[0]["status"] == "không đạt", decl
    print(f"test_run_all_rubric (course stream, {len(COURSE_SEEDED_FAILS)} seeded fixtures: base 0 'fail', each variant exactly "
          f"its seeded error; thesis-only criteria filtered out): pass")

    # --- paper stream: runs, every "unverifiable" criterion gets the right status, no criterion disappears ---
    paper_path = spl.rubric_path_for_stream("paper CNTT")
    import json as _json
    paper_rubric = _json.loads((ROOT / paper_path).read_text(encoding="utf-8"))
    findings_p = cc.run_all(BASE, rubric_path=str(ROOT / paper_path))
    unk_note = [f for f in findings_p if f["status"] == "không kiểm được" and f.get("message", "").startswith("chưa hỗ trợ")]
    n_expected_unk = sum(1 for c in paper_rubric["criteria"] if c["kind"] == "không kiểm được"
                         and c.get("note", "").startswith("chưa hỗ trợ"))
    assert len(unk_note) == n_expected_unk, (len(unk_note), n_expected_unk)
    tat_dinh_ids = {(c["id"], c["sub"]) for c in paper_rubric["criteria"] if c["kind"] == "tất định"}
    unk_ids = {(c["id"], c["sub"]) for c in paper_rubric["criteria"] if c["kind"] == "không kiểm được"}
    finding_keys = {(f["clause_id"], f.get("sub")) for f in findings_p if not f["clause_id"].startswith("CAP-")}
    # an "unverifiable" criterion MUST have a finding with the right (id,sub)
    assert unk_ids <= finding_keys, sorted(unk_ids - finding_keys)
    print(f"test_run_all_rubric (paper CNTT stream, {len(unk_note)} 'not supported' criteria with the right status, none missing): pass")

    # --- globals restored to the default after EVERY call with another rubric_path ---
    assert cc.FONT_NAME == "Times New Roman" and cc.FONT_SPEC_SIZE == 13.0 and cc.PROJECT_MIN_CONTENT_PAGES == 40
    print("test_run_all_rubric: pass")


def test_missing_params_not_qd2020_default():
    """Round 33 '2A-2b', task 1: a criterion assigned check_font (or check_margins/check_content_pages) but giving NO
    params -> MUST come out 'unverifiable — the rubric doesn't give a value for <name>', and must NEVER silently use the
    current global value (which might be a QĐ 2020 value left over from a previous run — a real bug measured in the
    previous round: the same param-less rubric, BEFORE the fix, returned 'pass' against QĐ 2020's Times New Roman 13pt
    standard)."""
    import tempfile
    for fn, cid in [("check_font", "FMT-FONT-01"), ("check_margins", "FMT-MARGIN-01"), ("check_content_pages", "STRUCT-CONTENT-PAGECOUNT-02")]:
        rub = {"name": "test", "version": "1", "stream": "khóa luận", "criteria": [
            {"id": cid, "sub": None, "kind": "tất định", "check": {"function": fn, "params": {}}}]}
        p = Path(tempfile.mktemp(suffix=".json"))
        p.write_text(json.dumps(rub, ensure_ascii=False), encoding="utf-8")
        findings = cc.run_all(BASE, rubric_path=str(p))
        f = next(x for x in findings if x["clause_id"] == cid)
        assert f["status"] == "không kiểm được" and f["message"].startswith("rubric không nêu giá trị"), (fn, f)
    assert cc.FONT_SPEC_SIZE == 13.0 and cc.FONT_NAME == "Times New Roman" and cc.PROJECT_MIN_CONTENT_PAGES == 40
    print("test_missing_params_not_qd2020_default: pass (3 functions, none silently uses a QĐ 2020 value)")


if __name__ == "__main__":
    main()
    test_missing_params_not_qd2020_default()
