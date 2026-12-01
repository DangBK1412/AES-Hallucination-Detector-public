# -*- coding: utf-8 -*-
"""The 2026-10-09h rubric-saving bug fix -- the part that needs NO LLM:
- the loader: an old rubric missing the review-result fields still loads; a new field with the wrong type is
  rejected; a duplicate criterion_id is rejected;
- the assembler: each criterion gets a stable id derived from its source (no more duplicate "CUSTOM-01"), carrying
  its links/reason/questions;
- the round-trip check (rubric_web._roundtrip_diffs) catches a dropped field / a wrong value.
    python eval/test_rubric_review_fields.py
"""
import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import rubric_assemble as ra  # noqa: E402
from checker import rubric_loader as rl  # noqa: E402
import rubric_web as rw  # noqa: E402


def _write(d):
    p = Path(tempfile.mkdtemp()) / "r.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return p


def _crit(source, kind, **kw):
    c = {"quote": f"Tiêu chí ở {source}", "source": source, "page": source, "criterion_key": f"k-{source}",
         "kind": kind, "function": None, "params": {}, "linked_criteria": [], "unsupported_reason": None,
         "unsupported_reason_detail": None, "questions": None}
    c.update(kw)
    return c


LINKS = [{"rubric_hash": "qd2020-system-standard", "rubric_name": "QĐ 2020", "id": i, "sub": None}
         for i in ("STRUCT-01", "STRUCT13-TOC-01", "REFLIST-STRUCTURE-01")]


def test_old_rubric_still_loads():
    for name in ("qd2020_khoaluan.json", "course_report.json", "paper_cntt.json"):
        r, errs = rl.load_rubric(ROOT / "checker" / "rubrics" / name)
        assert not errs, (name, errs)
    old = {"name": "cũ", "version": "x", "stream": "s", "criteria": [
        {"quote": "a", "location": "trang 1", "severity": "bắt buộc", "kind": "không kiểm được", "id": "CUSTOM-01", "sub": None},
        {"quote": "b", "location": "trang 2", "severity": "bắt buộc", "kind": "nội dung", "id": "CUSTOM-01", "sub": None}]}
    r, errs = rl.load_rubric(_write(old))
    assert not errs, errs   # the old format (missing the new fields, even with the duplicate CUSTOM-01 id) still loads
    print("test_old_rubric_still_loads: pass")


def test_new_fields_type_checked():
    base = {"name": "n", "version": "v", "stream": "s", "criteria": [
        {"quote": "a", "location": "l", "severity": "bắt buộc", "kind": "không kiểm được", "id": "SRC-X!A1:B2",
         "sub": None, "criterion_id": "SRC-X!A1:B2", "linked_criteria": LINKS, "unsupported_reason": "tham chiếu văn bản khác",
         "unsupported_reason_detail": "QĐ 2020", "questions": ["Có X?"]}]}
    r, errs = rl.load_rubric(_write(base))
    assert not errs, errs
    bad_cases = [
        ("questions", "không phải list"), ("questions", [1, 2]), ("linked_criteria", {"id": "x"}),
        ("linked_criteria", [{"id": "STRUCT-01"}]), ("unsupported_reason", 5), ("unsupported_reason_detail", ["x"]),
        ("criterion_id", ""),
    ]
    for field, val in bad_cases:
        d = copy.deepcopy(base)
        d["criteria"][0][field] = val
        r, errs = rl.load_rubric(_write(d))
        assert r is None and any(field in e for e in errs), (field, val, errs)
    d = copy.deepcopy(base)
    d["criteria"].append(copy.deepcopy(d["criteria"][0]))
    r, errs = rl.load_rubric(_write(d))
    assert r is None and any("trùng (criterion_id, id, sub)" in e for e in errs), errs
    print("test_new_fields_type_checked: pass")


def test_assemble_stable_ids_and_review_fields():
    crits = [
        _crit("Rubric!A17:G19", "không kiểm được", unsupported_reason="ngoài phạm vi file báo cáo"),
        _crit("Rubric!A36:E38", "không kiểm được", unsupported_reason="tham chiếu văn bản khác",
              unsupported_reason_detail="Quy định trình bày (QĐ 2020)", linked_criteria=LINKS),
        _crit("Rubric!A43:F45", "nội dung", questions=["Q1?", "Q2?", "Q3?"]),
        _crit("Rubric!A1:B2", "tất định", function="check_abbreviations", params={"acronym_threshold": 3, "min_uses": 2},
              severity="nặng"),
        {"quote": "thêm tay", "page": None, "kind": "không kiểm được", "function": None, "params": {},
         "criterion_key": "manual-ab12cd34", "manual_id": "CUSTOM-ADDED"},
    ]
    rub = ra.assemble_rubric("t", "s", "f.xlsx", crits)
    ids = [(e["criterion_id"], e["id"], e["sub"]) for e in rub["criteria"]]
    assert len(ids) == len(set(ids)), ids
    assert not any("CUSTOM" in e["id"] for e in rub["criteria"]), [e["id"] for e in rub["criteria"]]
    by_cid = {}
    for e in rub["criteria"]:
        by_cid.setdefault(e["criterion_id"], []).append(e)
    assert set(by_cid) == {"SRC-Rubric!A17:G19", "SRC-Rubric!A36:E38", "SRC-Rubric!A43:F45", "SRC-Rubric!A1:B2",
                           "KEY-manual-ab12cd34"}, set(by_cid)
    a36 = by_cid["SRC-Rubric!A36:E38"][0]
    assert a36["id"] == "SRC-Rubric!A36:E38" and [lc["id"] for lc in a36["linked_criteria"]] == [l["id"] for l in LINKS]
    assert a36["unsupported_reason_detail"] == "Quy định trình bày (QĐ 2020)"
    assert by_cid["SRC-Rubric!A43:F45"][0]["questions"] == ["Q1?", "Q2?", "Q3?"]
    fan = by_cid["SRC-Rubric!A1:B2"]
    assert len(fan) == 5 and all(e["check"]["params"] == {"acronym_threshold": 3, "min_uses": 2} for e in fan)
    assert all(e["severity"] == "nặng" for e in fan)
    # stable ids: repeating it (e.g. after reopening the session) gives the same old ids
    assert [e["criterion_id"] for e in ra.assemble_rubric("t", "s", "f.xlsx", copy.deepcopy(crits))["criteria"]] == \
           [e["criterion_id"] for e in rub["criteria"]]
    r, errs = rl.load_rubric(_write(rub))
    assert not errs, errs
    assert rw._roundtrip_diffs(crits, r) == [], rw._roundtrip_diffs(crits, r)
    print("test_assemble_stable_ids_and_review_fields: pass")
    return crits, r


def test_roundtrip_detects_mismatch():
    crits, r = test_assemble_stable_ids_and_review_fields()
    # 1) a field dropped from the file (even when the review page left it empty)
    r1 = copy.deepcopy(r)
    for e in r1["criteria"]:
        e.pop("questions", None)
    d1 = rw._roundtrip_diffs(crits, r1)
    assert d1 and all("questions" in x for x in d1) and len(d1) == 5, d1
    # 2) wrong values: an old link, a deleted question still in the file, a different reason, a different severity, a different param
    r2 = copy.deepcopy(r)
    for e in r2["criteria"]:
        if e["criterion_id"] == "SRC-Rubric!A36:E38":
            e["linked_criteria"] = []
            e["unsupported_reason_detail"] = None
        if e["criterion_id"] == "SRC-Rubric!A43:F45":
            e["questions"] = ["Q1?", "Q2?", "Q3?", "Q4 đã xóa?"]
    fan = [e for e in r2["criteria"] if e["criterion_id"] == "SRC-Rubric!A1:B2"]
    for e in fan:
        e["severity"] = "bắt buộc"
    fan[0]["check"]["params"]["min_uses"] = 9   # 1 fan-out entry differs from the rest
    d2 = rw._roundtrip_diffs(crits, r2)
    joined = "\n".join(d2)
    for needle in ("SRC-Rubric!A36:E38 — linked_criteria", "SRC-Rubric!A36:E38 — unsupported_reason_detail",
                   "SRC-Rubric!A43:F45 — questions", "SRC-Rubric!A1:B2 — severity", "fan-out"):
        assert needle in joined, (needle, d2)
    # 3) a missing / extra criterion
    r3 = copy.deepcopy(r)
    r3["criteria"] = [e for e in r3["criteria"] if e["criterion_id"] != "SRC-Rubric!A17:G19"]
    assert any("SRC-Rubric!A17:G19: có trên trang duyệt nhưng KHÔNG có trong file" in x for x in rw._roundtrip_diffs(crits, r3))
    print("test_roundtrip_detects_mismatch: pass")


def main():
    test_old_rubric_still_loads()
    test_new_fields_type_checked()
    test_roundtrip_detects_mismatch()
    print("test_rubric_review_fields: pass")


if __name__ == "__main__":
    main()
