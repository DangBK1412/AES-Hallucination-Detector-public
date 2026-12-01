# -*- coding: utf-8 -*-
"""
Tests the role-assignment mechanism + the "2A-3" task 2/3 pipeline on self-authored fixtures (NO real LLM -- mocked).
The department's REAL xlsx rubric file is tested separately, behind a guard, in eval/test_rubric_table_parse.py.
    python eval/test_rubric_role_assignment.py
"""
import json
import sys
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT))

import rubric_web as rw  # noqa: E402
from checker import ollama_local as ol  # noqa: E402
from checker import rubric_office_reader as ror  # noqa: E402
from checker import rubric_table_parse as rtp  # noqa: E402
from checker import rubric_criterion_rewrite as rcr  # noqa: E402
from checker import rubric_unit_split as rus  # noqa: E402

FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # a clean clone: the fixture folder is gitignored -> build it when missing


def _ensure_fixtures():
    if not (FIXTURES / "rubric_fixture.xlsx").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()


def test_sheet_role_suggestion():
    """Task 1: a sheet named "Rubric", or with a criterion×level table structure, is SUGGESTED as "rubric chấm" (the
    grading rubric); other sheets are suggested as "hướng dẫn/bối cảnh" (guidance/context) -- ONLY SUGGESTED, never
    run automatically."""
    _ensure_fixtures()
    path = FIXTURES / "table_rubric_alt_labels.xlsx"
    classify, extracted = ror.classify_and_extract(path)
    preview = rw._build_role_preview(path, classify)
    assert preview["unit"] == "sheet"
    item = next(i for i in preview["sheets"] if i["key"] == "GradingSheet")
    assert item["suggested"] == "rubric chấm", item  # has a criterion x level table structure -- recognized on its own
    print("test_sheet_role_suggestion: pass")


def test_ignored_sheet_not_sent_to_llm():
    """Task 1: a sheet set to "bỏ qua" (skip) is COMPLETELY excluded from what's sent to the LLM/displayed."""
    _ensure_fixtures()
    path = FIXTURES / "rubric_fixture.xlsx"
    classify, extracted = ror.classify_and_extract(path)
    roles = {"DeCuong": "bỏ qua"}
    by_role = rw._split_pages_by_role_xlsx(extracted, roles)
    assert by_role["bỏ qua"]["pages"] == extracted["pages"]
    assert by_role["rubric chấm"]["pages"] == [] and by_role["hướng dẫn/bối cảnh"]["pages"] == []
    print("test_ignored_sheet_not_sent_to_llm: pass")


def test_table_criteria_full_pipeline_mocked():
    """Tasks 2+3 end-to-end on the alternate-label fixture (table_rubric_alt_labels.xlsx), a fake LLM: splits exactly 2
    criteria by structure, each criterion goes through rewrite_and_classify + _finalize_table_criterion without errors,
    and its status is computed correctly via _criterion_status."""
    _ensure_fixtures()
    path = FIXTURES / "table_rubric_alt_labels.xlsx"
    criteria = rtp.parse_xlsx_table_rubric(path, "GradingSheet")
    assert len(criteria) == 2

    def fake_call(prompt, num_ctx=None, use_cache=True):
        return json.dumps({"short_sentence": "Kiểm định dạng theo tiêu chí.", "classification": "khong_kiem_duoc",
                           "function": None, "linked_criterion": None, "questions": None, "reason": "khác"})
    with mock.patch.object(ol, "is_server_reachable", return_value=True), mock.patch.object(ol, "call", fake_call):
        enriched = [rcr.rewrite_and_classify(c, None, []) for c in criteria]
    finalized = [rw._finalize_table_criterion(e) for e in enriched]
    assert len(finalized) == 2
    for c in finalized:
        assert c["kind"] == "không kiểm được" and c["status"] == "no_check"
        assert c["criterion_key"]
    print("test_table_criteria_full_pipeline_mocked: pass")


def test_guidance_units_not_criteria():
    """Task 3: guidance units are split like PDF units (rubric_unit_split) but do NOT become machine-extracted criteria
    -- only used as context for linking."""
    _ensure_fixtures()
    path = FIXTURES / "rubric_fixture.xlsx"
    classify, extracted = ror.classify_and_extract(path)
    roles = {"DeCuong": "hướng dẫn/bối cảnh"}
    by_role = rw._split_pages_by_role_xlsx(extracted, roles)
    guidance_units = rus.split_units(by_role["hướng dẫn/bối cảnh"])
    assert len(guidance_units) > 0
    assert all("criterion_key" not in u for u in guidance_units)
    print("test_guidance_units_not_criteria: pass")


def main():
    for fn in [test_sheet_role_suggestion, test_ignored_sheet_not_sent_to_llm,
               test_table_criteria_full_pipeline_mocked, test_guidance_units_not_criteria]:
        fn()
    print("test_rubric_role_assignment: pass")


if __name__ == "__main__":
    main()
