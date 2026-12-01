# -*- coding: utf-8 -*-
"""
Tests checker/rubric_table_parse.py (round "2A-3", task 2) -- splits a table-form rubric by STRUCTURE, no LLM.
    python eval/test_rubric_table_parse.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPARTMENT_RUBRIC_JOB = "0eb81ac14b0a42aa80e6300162875309"   # the department-504091 rubric (uploads/, not committed)
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # a clean clone: the fixture folder is gitignored -> build it when missing

from checker import rubric_table_parse as rtp  # noqa: E402


def _ensure_fixtures():
    if not (FIXTURES / "table_rubric_alt_labels.xlsx").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()


def test_alt_labels_fixture_parsed_correctly():
    """Labels COMPLETELY DIFFERENT from the department's real file ("Score:"/"Level description" instead of
    "Điểm ="/"Tiêu chí =") still split correctly -- proving recognition is by structure, not hard-coded labels. A
    GROUP row with a number right on its own row (like the real file's "Điểm thái độ") isn't mistaken for a criterion."""
    _ensure_fixtures()
    criteria = rtp.parse_xlsx_table_rubric(FIXTURES / "table_rubric_alt_labels.xlsx", "GradingSheet")
    assert len(criteria) == 2, criteria
    c1, c2 = criteria
    assert c1["quote"] == "Code Quality" and c1["group"] == "Formatting Group"
    assert c1["grader"] == "Reviewer1" and c1["weight"] is None
    assert c1["levels"]["C"] == {"value": 0, "desc": "Poor structure"}
    assert c1["levels"]["E"] == {"value": 1, "desc": "Excellent"}
    assert c1["source"] == "GradingSheet!A4:E6"
    assert c2["quote"] == "Documentation Completeness" and c2["group"] == "Formatting Group"
    assert c2["grader"] == "Reviewer2"
    print("test_alt_labels_fixture_parsed_correctly: pass")


def test_real_department_rubric_if_present():
    """REPORTS THE NUMBER OF CRITERIA SPLIT OUT of the department's real rubric file (as task 2 requires) -- does NOT
    hard-code an expected number, just prints it. Skipped (not failed) if this file isn't on the machine (uploads/ is
    never committed, it's user data)."""
    # 3B-3 task 0: finds EXACTLY the department rubric by a fixed job id (0eb81ac1…, the 504091 rubric used in BASELINES
    # and the xlsx gate) — not the first *_rubric.xlsx in uploads/ (other tests upload sample rubrics there with random
    # names, which made the test pick the wrong one).
    found = ROOT / "uploads" / f"{DEPARTMENT_RUBRIC_JOB}_rubric.xlsx"
    if not found.is_file():
        print(f"test_real_department_rubric_if_present: SKIPPED (the department rubric {found.name} isn't on this machine — uploads/ "
              "is never committed, it's user data)")
        return
    criteria = rtp.parse_xlsx_table_rubric(found, "Rubric")
    assert len(criteria) > 0, "must split out at least 1 criterion from the real file"
    groups = sorted(set(c["group"] for c in criteria if c["group"]))
    print(f"test_real_department_rubric_if_present: pass -- {len(criteria)} criteria, {len(groups)} groups: {groups}")
    for c in criteria:
        print(f"   [{c['group']}] {c['quote'][:60]!r} -- {len(c['levels'])} levels, source {c['source']}")


def main():
    test_alt_labels_fixture_parsed_correctly()
    test_real_department_rubric_if_present()
    print("test_rubric_table_parse: pass")


if __name__ == "__main__":
    main()
