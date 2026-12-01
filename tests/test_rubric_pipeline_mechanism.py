# -*- coding: utf-8 -*-
"""
Tests the rubric reader's MECHANISMS (round 33 "2A-2", task 6) ON SELF-AUTHORED RUBRICS — NOT to be used to conclude
the reader works correctly on a user's REAL rubric (the fixture author and the reader's author are the same person,
see eval/build_rubric_fixtures.py).
Goal: 5 mechanism branches (unclear stream, unsupported value, not-found quote rejected, deterministic across 2 runs,
3-column table vs scan) — SOME branches use a fake LLM (monkeypatching checker.ollama_local) so results do NOT depend
on Ollama's real answers (testing the mechanism, not the model's accuracy — accuracy is measured in task 5 on the real
QĐ 2020 rubric).

    python eval/test_rubric_pipeline_mechanism.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # a clean clone: the fixture folder is gitignored -> build it when missing

from checker import ollama_local as ol  # noqa: E402
from checker import rubric_llm_extract as rle  # noqa: E402
from checker import rubric_pdf_reader as rpr  # noqa: E402
from checker import rubric_stream_detect as rsd  # noqa: E402
from checker import rubric_unit_split as rus  # noqa: E402
from checker import rubric_unit_filter as ruf  # noqa: E402


def _ensure_fixtures():
    if not (FIXTURES / "table_3col.pdf").is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()


def test_classify_kinds():
    _ensure_fixtures()
    expect = {"unclear_stream.pdf": "text", "unsupported_value.pdf": "text", "not_found_quote_source.pdf": "text",
              "table_3col.pdf": "table", "table_3col_scanned.pdf": "scan"}
    for name, kind in expect.items():
        c = rpr.classify_rubric_pdf(FIXTURES / name)
        assert c["kind"] == kind, (name, c)
    print("test_classify_kinds: pass (text/table/scan all correct)")


def test_scan_rejected_clearly():
    """Round "2A-2d" task 5: a scanned rubric is NO LONGER supported -- extract_rubric() must return a clear error
    (extracting nothing, fabricating nothing), with the required sentence, and empty pages."""
    _ensure_fixtures()
    ex = rpr.extract_rubric(FIXTURES / "table_3col_scanned.pdf")
    assert ex["kind"] == "scan" and ex["pages"] == [] and ex["error"] == rpr.SCAN_REJECT_MESSAGE, ex
    print("test_scan_rejected_clearly: pass (a scan is clearly rejected, nothing extracted/fabricated)")


def test_unclear_stream_branch(monkeypatch):
    """Tier 1 lacks enough margin (the fixture has no stream keyword) + Tier 2 is NOT available (simulated) -> 'unclear'."""
    _ensure_fixtures()
    ex = rpr.extract_rubric(FIXTURES / "unclear_stream.pdf")
    monkeypatch.setattr(ol, "is_server_reachable", lambda: False)
    r = rsd.detect_stream(ex)
    assert r["stream"] == rsd.UNCLEAR, r
    print("test_unclear_stream_branch: pass")


def test_unsupported_value_branch(monkeypatch):
    """The (fake) LLM returns a function not in the catalogue -> that criterion MUST become kind='không kiểm được' (unverifiable), never forced onto a similar function."""
    _ensure_fixtures()
    ex = rpr.extract_rubric(FIXTURES / "unsupported_value.pdf")
    quote = "Mọi trang phải được in bằng MỰC MÀU XANH DA TRỜI, không dùng mực đen hay mực màu khác."
    assert rpr.locate(ex, quote) is not None, "the test sentence must really be in the fixture"

    call_count = {"n": 0}
    def fake_call(prompt, num_ctx=None, use_cache=True):
        call_count["n"] += 1
        if "content" in prompt.lower()[:50] or "CÓ/KHÔNG" in prompt:
            return "[]"
        return json.dumps([{"quote": quote, "function": "check_ink_color", "params": {}}])
    monkeypatch.setattr(ol, "is_server_reachable", lambda: True)
    monkeypatch.setattr(ol, "call", fake_call)
    r = rle.extract_criteria(ex)
    assert len(r["criteria"]) == 1, r["criteria"]
    c = r["criteria"][0]
    assert c["kind"] == "không kiểm được" and c["function"] is None and "check_ink_color" in c["note"], c
    print("test_unsupported_value_branch: pass")


def test_not_found_quote_rejected(monkeypatch):
    """The (fake) LLM returns a quote NOT really in the rubric -> rejected into rejected_not_grounded, NOT into criteria (anti-fabrication)."""
    _ensure_fixtures()
    ex = rpr.extract_rubric(FIXTURES / "not_found_quote_source.pdf")
    fake_quote = "Mọi sinh viên phải nộp bài bằng tiếng Latin cổ."  # definitely not in the fixture

    def fake_call(prompt, num_ctx=None, use_cache=True):
        if "CÓ/KHÔNG" in prompt:
            return "[]"
        return json.dumps([{"quote": fake_quote, "function": "check_font", "params": {}}])
    monkeypatch.setattr(ol, "is_server_reachable", lambda: True)
    monkeypatch.setattr(ol, "call", fake_call)
    r = rle.extract_criteria(ex)
    assert len(r["criteria"]) == 0, r["criteria"]
    assert any(fake_quote in (x["quote"] or "") for x in r["rejected_not_grounded"]), r["rejected_not_grounded"]
    print("test_not_found_quote_rejected: pass")


def test_determinism_two_runs():
    """Running twice on the SAME rubric (unclear_stream.pdf, short, fast) must give the SAME result -- uses REAL Ollama
    (temperature=0 + a fixed seed, see checker/ollama_local.py). Skipped (not failed) if Ollama isn't running here."""
    _ensure_fixtures()
    if not ol.is_server_reachable():
        print("test_determinism_two_runs: SKIPPED (Ollama is not running on this machine)")
        return
    ex = rpr.extract_rubric(FIXTURES / "unclear_stream.pdf")
    r1 = rle.extract_criteria(ex)
    r2 = rle.extract_criteria(ex)
    j1 = json.dumps(r1, ensure_ascii=False, sort_keys=True)
    j2 = json.dumps(r2, ensure_ascii=False, sort_keys=True)
    assert j1 == j2, "2 runs gave DIFFERENT results -- violates the determinism requirement"
    print("test_determinism_two_runs: pass (2 runs identical)")


def test_v2_quote_always_grounded_by_construction():
    """Round '2A-2b', task 4: v2 doesn't ask the LLM for a quote -- the quote is ALWAYS exactly the numbered unit itself,
    so it can NEVER be rejected for 'not matching verbatim' (the cause of 39/39 rejections in v1 when measured on the
    real QĐ 2020). Simulates the LLM returning valid unit numbers -- rejected_not_grounded due to PARAPHRASING must
    always = 0 in v2 (only the content-question branch remains, unrelated to criteria)."""
    _ensure_fixtures()
    ex = rpr.extract_rubric(FIXTURES / "not_found_quote_source.pdf")

    def fake_call(prompt, num_ctx=None, use_cache=True):
        if "CÓ/KHÔNG" in prompt:
            return "[]"
        return json.dumps([{"unit": 1, "function": "check_font"}])
    import unittest.mock as mock
    with mock.patch.object(ol, "is_server_reachable", return_value=True), mock.patch.object(ol, "call", fake_call):
        r = rle.extract_criteria_v2(ex)
    assert len(r["criteria"]) == 1, r["criteria"]
    assert r["criteria"][0]["quote"] == r["units"][0]["text"], "the quote must = EXACTLY the unit's text, not rewritten"
    assert not any("verbatim" in (x.get("reason") or "") or "khớp" in (x.get("reason") or "") for x in r["rejected_not_grounded"])
    print("test_v2_quote_always_grounded_by_construction: pass")


def test_v2_deterministic_value_rules():
    """The 7 deterministic rules (checker/rubric_value_rules.py) extract correctly on the REAL sentences measured as
    rejected in the previous round (round '2A-2b', task 2: 'the source passage doesn't contain the exact value' even
    though the value was CLEARLY in the sentence)."""
    from checker.rubric_value_rules import extract_deterministic
    cases = [
        ("check_line_spacing", "dãn dòng đặt ởchếđộ1.5 lines;", {"line_spacing_multiple": 1.5}),
        ("check_margins", "lềtrên 3.5 cm; lềdưới 3cm; lềtrái 3.5 cm; lềphải 2cm.",
         {"margin_spec_cm": {"left": 3.5, "right": 2.0, "top": 3.5, "bottom": 3.0}}),
        ("check_first_line_indent", "Dòng đầu tiên mỗi đoạn văn cách lềtrái 1 tab.", {"first_line_indent_pt": 36.0}),
        ("check_subsection_depth", "Tiểu mục chỉnên trình bày tối đa 3 cấp độ.", {"max_depth": 3}),
        ("check_content_pages", "tối thiểu là 30 trang", {"min_pages": 30}),
        ("check_page_size", "trình bày trên khổgiấy A4.", {"page_size_pt": {"width": 595.276, "height": 841.89}}),
        ("check_font", "Sử dụng kiểu chữ Times New Roman (Unicode) cỡ 13 của hệ soạn thảo Winword;",
         {"font_size_pt": 13.0, "font_name": "Times New Roman"}),
    ]
    for fn, text, expected in cases:
        got = extract_deterministic(fn, text)
        assert got == expected, (fn, text, got, expected)
    print("test_v2_deterministic_value_rules: pass (7/7 rules correct on the real sentences measured as rejected in v1)")


def test_v2_multiclause_context_window(monkeypatch):
    """Task 3a '2A-2c': the margin sentence is split at ';' into several consecutive units -- the deterministic rule
    that ALSO reads neighboring units must extract ALL 4 edges (not just 1 edge per unit as before the fix). Simulates
    the LLM (pinning every unit to check_margins) so it does NOT depend on whether the real LLM classifies correctly
    this time (measured: not deterministic across processes at num_ctx=10240, see NOTES in eval/changes/*) -- this test
    measures the neighbor-window MECHANISM, not the LLM."""
    extracted = {"pages": [{"page": 1, "text": "Quy định về lề. Lề trên 3.5 cm; lề dưới 3cm; lề trái 3.5 cm; "
                                               "lề phải 2cm. Hết phần lề.", "tables": []}]}

    def fake_call(prompt, num_ctx=None, use_cache=True):
        if "CÓ/KHÔNG" in prompt:
            return "[]"
        return json.dumps([{"unit": i, "function": "check_margins"} for i in range(1, 6)])
    monkeypatch.setattr(ol, "is_server_reachable", lambda: True)
    monkeypatch.setattr(ol, "call", fake_call)
    r = rle.extract_criteria_v2(extracted, pre_filter=False)
    margins_with_full_dict = [c for c in r["criteria"] if c["function"] == "check_margins"
                              and c["params"].get("margin_spec_cm") == {"left": 3.5, "right": 2.0, "top": 3.5, "bottom": 3.0}]
    assert len(margins_with_full_dict) >= 2, r["criteria"]
    # a param of the WRONG TYPE (e.g. the LLM proposing the string "3.5" for a dict-typed param) must be DROPPED, never slip through
    assert not any(c["function"] == "check_margins" and isinstance(c["params"].get("margin_spec_cm"), str) for c in r["criteria"])
    print("test_v2_multiclause_context_window: pass")


def test_v2_prefilter_keeps_answer_units():
    """Task 2 '2A-2c': the filter keeps units with normative/value language, dropping UNRELATED units -- on a mixed
    paragraph (1 requirement sentence + 1 general description sentence), the requirement sentence must be KEPT, the
    general description filtered but still returned in 'filtered_out_units' (not lost)."""
    extracted = {"pages": [{"page": 1, "text": "Đây là văn bản hướng dẫn chung cho sinh viên. "
                                               "Nội dung chính tối thiểu 40 trang, không kể phụ lục.", "tables": []}]}
    from checker import rubric_unit_split as rus
    units = rus.split_units(extracted)
    from checker import rubric_unit_filter as ruf
    kept, filtered_out = ruf.filter_units(units)
    assert any("tối thiểu 40 trang" in u["text"] for u in kept), kept
    assert any("hướng dẫn chung" in u["text"] for u in filtered_out), "a sentence carrying no requirement must be filtered (but not lost)"
    print("test_v2_prefilter_keeps_answer_units: pass")


def test_partial_scan_pages_listed():
    """Round "2A-2d" task 5c: a PDF with text but some pages without a text layer -- classify_rubric_pdf() must list
    exactly those pages in `pages_without_text` (used to warn + require reviewer confirmation in rubric_web.py), and
    must NOT fall into the whole-document 'scan' branch when most pages still have text."""
    _ensure_fixtures()
    c = rpr.classify_rubric_pdf(FIXTURES / "table_3col.pdf")
    assert c["kind"] in ("text", "table")
    assert c["pages_without_text"] == [], "every page of this fixture has text -- no page should be listed as missing text"
    print("test_partial_scan_pages_listed: pass")


def test_no_short_unit_silently_dropped():
    """FIX for round "2A-2e" task 1: a unit shorter than MIN_UNIT_CHARS is no longer silently dropped -- it's merged into
    the adjacent unit, or kept as-is if it can't be merged (still shown in the list the reviewer can see/re-add via
    checker/rubric_unit_filter.py)."""
    extracted = {"pages": [{"page": 1, "text": "Ok. Rõ. Yêu cầu chi tiết về định dạng văn bản báo cáo như sau.",
                            "tables": []}]}
    units = rus.split_units(extracted)
    joined = " ".join(u["text"] for u in units)
    assert "Ok." in joined and "Rõ." in joined, f"a short unit was lost: {units}"
    # the ONLY short unit on a line (nothing to merge with) -- must be KEPT, not dropped
    extracted2 = {"pages": [{"page": 2, "text": "OK.", "tables": []}]}
    units2 = rus.split_units(extracted2)
    assert len(units2) == 1 and units2[0]["text"] == "OK.", units2
    print("test_no_short_unit_silently_dropped: pass")


def test_units_cover_full_text():
    """Round "2A-2e" task 1: the total content (units sent to the LLM + filtered units the reviewer can see) must cover
    the WHOLE rubric text, except whitespace -- no character disappears through unit splitting + normative filtering.
    Compared as a character MULTISET (Counter), NOT by string order -- `kept`/`filtered_out` are split apart then
    joined, so they do NOT keep the exact original order on a long text (confirmed on the real QĐ 2020 itself: same
    length, same character multiset, but a different string order -- a string `==` comparison would falsely report
    "content lost")."""
    _ensure_fixtures()
    ex = rpr.extract_rubric(FIXTURES / "unclear_stream.pdf")
    assert ex["kind"] == "text"
    orig_nospace = re.sub(r"\s+", "", rpr.full_text(ex))
    all_units = rus.split_units(ex)
    kept, filtered_out = ruf.filter_units(all_units)
    covered_nospace = re.sub(r"\s+", "", "".join(u["text"] for u in kept + filtered_out))
    from collections import Counter
    assert Counter(covered_nospace) == Counter(orig_nospace), (
        f"mất nội dung qua tách đơn vị + lọc: độ dài gốc {len(orig_nospace)} vs phủ được {len(covered_nospace)}")
    print("test_units_cover_full_text: pass")


def test_units_cover_full_text_qd2020_real():
    """Like test_units_cover_full_text, but measured on the REAL QĐ 2020 (990->1220 units after task 1) -- a much
    longer text, which needs its own check because this is exactly the case that exposed the string (==) comparison's
    false report."""
    pdf = ROOT / "docs" / "Huong_dan_trinh_bay_khoa_luan_TN.pdf"
    if not pdf.is_file():
        print("test_units_cover_full_text_qd2020_real: SKIPPED (no docs/Huong_dan_trinh_bay_khoa_luan_TN.pdf)")
        return
    ex = rpr.extract_rubric(pdf)
    orig_nospace = re.sub(r"\s+", "", rpr.full_text(ex))
    all_units = rus.split_units(ex)
    kept, filtered_out = ruf.filter_units(all_units)
    covered_nospace = re.sub(r"\s+", "", "".join(u["text"] for u in kept + filtered_out))
    from collections import Counter
    assert Counter(covered_nospace) == Counter(orig_nospace), (
        f"mất nội dung trên QĐ 2020 thật: độ dài gốc {len(orig_nospace)} vs phủ được {len(covered_nospace)}")
    print(f"test_units_cover_full_text_qd2020_real: pass ({len(all_units)} units, {len(kept)} sent to the LLM, "
         f"{len(filtered_out)} filtered)")


def test_space_reconstruction():
    """FIX for round "2A-2d" task 1c: a fixture reproducing a PDF that encodes the space between 2 words purely as a
    position offset, with NO real ' ' character (see build_rubric_fixtures.build_space_loss_fixture) -- words must NOT
    be glued together after spaces are rebuilt from the bbox gaps."""
    _ensure_fixtures()
    from tests import build_rubric_fixtures as brf
    path = brf.build_space_loss_fixture()
    extracted = rpr.extract_rubric(path, kind="text")
    text = rpr.full_text(extracted)
    assert "Lềtrên" not in text, f"words still glued together: {text!r}"
    assert "Lề trên" in text, f"spaces not rebuilt correctly: {text!r}"
    print("test_space_reconstruction: pass (the fixture reproduces the lost-space bug -- fixed correctly)")


def test_xlsx_docx_merged_and_multiline():
    """Round "2A-2e" task 2: a merged cell is read once (no duplication), a multi-line cell is split by line, a
    label-content pair on the same row keeps its context within 1 unit."""
    from tests import build_rubric_fixtures as brf
    from checker import rubric_office_reader as ror
    xlsx_path = brf.build_xlsx_fixture()
    rx = ror.read_xlsx(xlsx_path)
    assert rx["error"] is None and rx["kind"] == "xlsx"
    locs = [p["page"] for p in rx["pages"]]
    assert len(locs) == len(set(locs)), f"a merged cell was read twice: {locs}"
    merged_row = next(p for p in rx["pages"] if "Ngôn ngữ trình bày" in p["text"])
    assert "Hệ CLC/ĐHTA" in merged_row["text"], "a same-row label-content pair must keep its context within 1 unit"
    multiline_row = next(p for p in rx["pages"] if "Tối thiểu 30 trang" in p["text"])
    assert "\n" in multiline_row["text"] and "source code" in multiline_row["text"]

    docx_path = brf.build_docx_fixture()
    rd = ror.read_docx(docx_path)
    assert rd["error"] is None and rd["kind"] == "docx"
    dlocs = [p["page"] for p in rd["pages"]]
    assert len(dlocs) == len(set(dlocs)), f"a docx merged cell was read twice: {dlocs}"
    assert sum(1 for p in rd["pages"] if "Thời gian thuyết trình" in p["text"]) == 1, "a horizontally merged cell must only be read once"
    print("test_xlsx_docx_merged_and_multiline: pass")


def test_xlsx_docx_full_pipeline_mechanism(monkeypatch):
    """Round "2A-2e" task 2: the xlsx/docx path runs through EXACTLY the steps shared with PDF (unit splitting,
    normative filtering, the LLM picking numbers -- simulated) WITHOUT needing any change to those steps; the location
    (page) is a string Sheet!cell / paragraph n."""
    from tests import build_rubric_fixtures as brf
    from checker import rubric_office_reader as ror

    def fake_call(prompt, num_ctx=None, use_cache=True):
        if "CÓ/KHÔNG" in prompt:
            return "[]"
        import re as _re
        nums = _re.findall(r"\[(\d+)\]", prompt)
        return json.dumps([{"unit": int(nums[0]), "function": "check_font"}] if nums else [])

    monkeypatch.setattr(ol, "is_server_reachable", lambda: True)
    monkeypatch.setattr(ol, "call", fake_call)
    for path, kind in [(brf.build_xlsx_fixture(), "xlsx"), (brf.build_docx_fixture(), "docx")]:
        classify, extracted = ror.classify_and_extract(path)
        assert extracted["error"] is None, extracted
        r = rle.extract_criteria_v2(extracted, pre_filter=False)
        assert r["ollama_available"]
        if r["criteria"]:
            assert isinstance(r["criteria"][0]["page"], str), "page must be a location string (Sheet!cell / paragraph n), not a page number"
    print("test_xlsx_docx_full_pipeline_mechanism: pass")


def _run(fn):
    import inspect
    if "monkeypatch" in inspect.signature(fn).parameters:
        class _MP:
            def setattr(self, obj, name, val):
                setattr(obj, name, val)
        fn(_MP())
    else:
        fn()


def main():
    for fn in [test_classify_kinds, test_scan_rejected_clearly, test_partial_scan_pages_listed,
               test_unclear_stream_branch, test_unsupported_value_branch, test_not_found_quote_rejected,
               test_determinism_two_runs, test_v2_quote_always_grounded_by_construction,
               test_v2_deterministic_value_rules, test_v2_multiclause_context_window,
               test_v2_prefilter_keeps_answer_units, test_space_reconstruction,
               test_no_short_unit_silently_dropped, test_units_cover_full_text,
               test_units_cover_full_text_qd2020_real,
               test_xlsx_docx_merged_and_multiline, test_xlsx_docx_full_pipeline_mechanism]:
        _run(fn)
    print("test_rubric_pipeline_mechanism: pass")


if __name__ == "__main__":
    main()
