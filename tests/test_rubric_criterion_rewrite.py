# -*- coding: utf-8 -*-
"""
Tests checker/rubric_criterion_rewrite.py (round "2A-3", item 3) -- FAKE LLM (monkeypatch, no dependency on a real
Ollama) to check the MECHANISM: the 3 classification branches, numeric constraints, and that a broken LLM reply is
caught correctly.
    python eval/test_rubric_criterion_rewrite.py
"""
import json
import sys
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from checker import ollama_local as ol  # noqa: E402
from checker import rubric_criterion_rewrite as rcr  # noqa: E402

CRITERION = {"quote": "Thiếu trích dẫn nguồn tài liệu tham khảo", "group": "Điểm hình thức bài báo cáo",
            "weight": None, "grader": None,
            "levels": {"C": {"value": -1.0, "desc": "Thiếu hầu hết"}, "E": {"value": 0.0, "desc": "Đạt yêu cầu"}},
            "source": "Rubric!A39:G41", "admin_note": None}
LINKABLE = [{"rubric_hash": "abc123", "rubric_name": "QĐ 2020", "id": "CITE-DUTY-01", "sub": None,
            "quote": "Mọi nội dung không phải của chính tác giả phải được trích dẫn nguồn."}]


def _run_with_fake(fake_obj, criterion=None, allowed_functions=None, linkable=None):
    def fake_call(prompt, num_ctx=None, use_cache=True):
        return json.dumps(fake_obj)
    with mock.patch.object(ol, "is_server_reachable", return_value=True), mock.patch.object(ol, "call", fake_call):
        return rcr.rewrite_and_classify(criterion or CRITERION, allowed_functions, linkable or [])


def test_tat_dinh_function():
    r = _run_with_fake({"short_sentence": "Kiểm báo cáo có trích dẫn nguồn tài liệu tham khảo không.",
                       "classification": "tat_dinh", "function": "check_intext_citation_and_xref",
                       "linked_criteria": None, "questions": None, "reason": None},
                       allowed_functions={"check_intext_citation_and_xref"})
    assert r["classification"] == "tat_dinh" and r["function"] == "check_intext_citation_and_xref"
    assert r["ungrounded_numbers_list"] == [] and r["llm_error"] is None
    print("test_tat_dinh_function: pass")


def test_tat_dinh_link():
    """Item 1b "2A-3f": 1 criterion links to MULTIPLE criteria of another rubric, not just 1."""
    r = _run_with_fake({"short_sentence": "Kiểm báo cáo có trích dẫn nguồn tài liệu tham khảo không.",
                       "classification": "tat_dinh", "function": None,
                       "linked_criteria": [{"rubric_hash": "abc123", "id": "CITE-DUTY-01", "sub": None},
                                          {"rubric_hash": "abc123", "id": "REFLIST-APA-STYLE-01", "sub": None}],
                       "questions": None, "reason": None},
                       linkable=LINKABLE + [{"rubric_hash": "abc123", "rubric_name": "QĐ 2020", "id": "REFLIST-APA-STYLE-01",
                                            "sub": None, "quote": "Danh mục TLTK trình bày theo kiểu APA."}])
    assert r["classification"] == "tat_dinh"
    assert {lc["id"] for lc in r["linked_criteria"]} == {"CITE-DUTY-01", "REFLIST-APA-STYLE-01"}, r["linked_criteria"]
    print("test_tat_dinh_link: pass")


def test_tat_dinh_link_partial_invalid_kept():
    """1 of several links the LLM proposed does not match the catalogue -- KEEP the valid links, report an error
    for the rest (do not discard the whole proposal just because 1 item is wrong)."""
    r = _run_with_fake({"short_sentence": "Kiểm trích dẫn.", "classification": "tat_dinh", "function": None,
                       "linked_criteria": [{"rubric_hash": "abc123", "id": "CITE-DUTY-01", "sub": None},
                                          {"rubric_hash": "abc123", "id": "KHONG-TON-TAI", "sub": None}],
                       "questions": None, "reason": None}, linkable=LINKABLE)
    assert r["classification"] == "tat_dinh"
    assert [lc["id"] for lc in r["linked_criteria"]] == ["CITE-DUTY-01"], r["linked_criteria"]
    assert r["llm_error"] is not None
    print("test_tat_dinh_link_partial_invalid_kept: pass")


def test_qd2020_in_linkable_catalogue():
    """Item 1a "2A-3f": QĐ 2020 must be selectable in the link catalogue, even though it is not reviewed via /rubric."""
    linkable = rcr.list_linkable_criteria()
    qd_entries = [i for i in linkable if i["rubric_hash"] == rcr.QD2020_HASH]
    assert len(qd_entries) == 76, len(qd_entries)
    assert all("QĐ 2020" in i["rubric_name"] and "không qua duyệt" in i["rubric_name"] for i in qd_entries)
    cite_entry = next(i for i in qd_entries if i["id"] == "CITE-DUTY-01")
    assert cite_entry["group"] == "trích dẫn", cite_entry
    toc_entry = next(i for i in qd_entries if "TOC" in i["id"])
    assert toc_entry["group"] == "mục lục", toc_entry
    print("test_qd2020_in_linkable_catalogue: pass")


def test_noi_dung():
    r = _run_with_fake({"short_sentence": "Báo cáo có trình bày rõ lý do chọn đề tài không.",
                       "classification": "noi_dung", "function": None, "linked_criteria": None,
                       "questions": ["Báo cáo có nêu lý do chọn đề tài?", "Báo cáo có nêu mục tiêu đề tài?"],
                       "reason": None})
    assert r["classification"] == "noi_dung" and len(r["questions"]) == 2
    print("test_noi_dung: pass")


def test_khong_kiem_duoc():
    r = _run_with_fake({"short_sentence": "Cần hỏi trực tiếp sinh viên về cách thực hiện.",
                       "classification": "khong_kiem_duoc", "function": None, "linked_criteria": None,
                       "questions": None, "reason": "cần vấn đáp"})
    assert r["classification"] == "khong_kiem_duoc" and r["reason"] == "cần vấn đáp"
    print("test_khong_kiem_duoc: pass")


def test_invalid_function_falls_back():
    """LLM returns a function that is NOT in the allowed catalogue -- must fall back to 'khong_kiem_duoc', must NOT
    force-accept a made-up function."""
    r = _run_with_fake({"short_sentence": "Kiểm gì đó.", "classification": "tat_dinh",
                       "function": "ham_khong_ton_tai", "linked_criteria": None, "questions": None, "reason": None},
                       allowed_functions={"check_intext_citation_and_xref"})
    assert r["classification"] == "khong_kiem_duoc" and r["reason"] == "khác"
    # 2C-5 item 0c: a name outside the catalogue = "chưa có phép kiểm phù hợp" (no matching check available), NOT an
    # error; keep the LLM-proposed name for the reviewer to see
    assert r["llm_error"] is None and r["out_of_catalog"] and r["llm_proposed_function"] == "ham_khong_ton_tai"
    assert "chưa có phép kiểm phù hợp" in r["reason_detail"]
    # allowed_functions=None (flow not yet determined) NO LONGER means "accept any name": check against the full catalogue
    for bogus in ("code_quality", "SRC-GradingSheet!A4:E6"):
        r = _run_with_fake({"short_sentence": "Kiểm gì đó.", "classification": "tat_dinh", "function": bogus,
                            "linked_criteria": None, "questions": None, "reason": None}, allowed_functions=None)
        assert r["classification"] == "khong_kiem_duoc" and r["llm_proposed_function"] == bogus and r["llm_error"] is None
    r = _run_with_fake({"short_sentence": "Kiểm gì đó.", "classification": "tat_dinh", "function": "check_intext_citation_and_xref",
                        "linked_criteria": None, "questions": None, "reason": None}, allowed_functions=None)
    assert r["classification"] == "tat_dinh" and r["function"] == "check_intext_citation_and_xref"
    print("test_invalid_function_falls_back: pass")


def test_ungrounded_numbers_detected():
    """The condensed sentence invents a number that is NOT in the original cell -- it must be listed in
    ungrounded_numbers_list so the reviewer clearly sees it (does NOT auto-discard the proposal, only warns)."""
    r = _run_with_fake({"short_sentence": "Báo cáo phải có ít nhất 99 trang trích dẫn.",
                       "classification": "khong_kiem_duoc", "function": None, "linked_criteria": None,
                       "questions": None, "reason": "khác"})
    assert "99" in r["ungrounded_numbers_list"], r["ungrounded_numbers_list"]
    print("test_ungrounded_numbers_detected: pass")


def test_grounded_numbers_not_flagged():
    r = _run_with_fake({"short_sentence": "Mức đạt yêu cầu cho điểm 0.0, mức thiếu hầu hết cho -1.0.",
                       "classification": "khong_kiem_duoc", "function": None, "linked_criteria": None,
                       "questions": None, "reason": "khác"})
    assert r["ungrounded_numbers_list"] == [], r["ungrounded_numbers_list"]
    print("test_grounded_numbers_not_flagged: pass")


def test_guidance_links_proposed():
    criteria = [dict(CRITERION, source="Rubric!A56:G58", quote="Mức độ tin cậy của kết quả")]
    guidance_units = [{"n": 1, "text": "Đánh giá kết quả: có độ đo, show được kết quả."},
                      {"n": 2, "text": "Câu không liên quan gì tới tiêu chí nào cả."}]

    def fake_call(prompt, num_ctx=None, use_cache=True):
        return json.dumps([{"unit": 1, "criterion_source": "Rubric!A56:G58"}])
    with mock.patch.object(ol, "is_server_reachable", return_value=True), mock.patch.object(ol, "call", fake_call):
        links = rcr.propose_guidance_links(criteria, guidance_units)
    assert links["Rubric!A56:G58"] == [1], links
    print("test_guidance_links_proposed: pass")


def main():
    for fn in [test_tat_dinh_function, test_tat_dinh_link, test_tat_dinh_link_partial_invalid_kept,
               test_qd2020_in_linkable_catalogue, test_noi_dung, test_khong_kiem_duoc,
               test_invalid_function_falls_back, test_ungrounded_numbers_detected, test_grounded_numbers_not_flagged,
               test_guidance_links_proposed]:
        fn()
    print("test_rubric_criterion_rewrite: pass")


if __name__ == "__main__":
    main()
