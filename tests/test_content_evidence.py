# -*- coding: utf-8 -*-
"""Tests checker/content_evidence.py (2C-5) on a FAKE INDEX (no PDF, no LLM — concepts chosen via build_spec or
tag_concepts(use_llm=False)):
  - no more word-splitting fallback search: a question with no tagged concept -> "không kiểm được — chưa có cách tìm cho câu
    hỏi này" (unverifiable — no search spec for this question yet), NEVER "không tìm thấy" (not found);
  - "có bằng chứng" (evidence found) needs >= 2 DIFFERENT body keywords of the SAME concept in the SAME paragraph, or 1
    specific keyword;
  - a generic heading (implementation, design, …) doesn't count as a heading match;
  - the displayed excerpt CONTAINS the matched keywords (never matching here and showing a passage from elsewhere);
  - REPRODUCES baocao2's "message broker passage" case (2C-2): the chapter "SYSTEM DESIGN AND IMPLEMENTATION" + the word
    "result" in another paragraph -> the question "is there a comparison with other studies" must NOT accept the message
    broker passage as evidence.
    python eval/test_content_evidence.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import content_evidence as ce  # noqa: E402


def _sec(chapter, title, page, text, is_chapter=False, table=False, citation=False):
    return {"chapter": chapter, "title": title, "page": page, "is_chapter": is_chapter, "words": len(text.split()),
            "has_table": table, "has_figure": False, "has_citation": citation, "text": text}


def fake_index():
    ch1, ch4, ch5 = "CHAPTER 1. INTRODUCTION", "CHAPTER 4. SYSTEM DESIGN AND IMPLEMENTATION", "CHAPTER 5. EVALUATION"
    # 3B-7b: a SELF-AUTHORED sentence with the same shape as the real essay's "message broker" passage (keeping the
    # misleading keywords: message broker, request, result) — no real-essay text copied.
    broker = ("RabbitMQ acts as the message broker handling communication between the grading service and its workers. "
              "The overall job flow begins when the client submits a request to the backend API gateway. " * 2)
    store = "The worker runs the scoring operation, and saves the result back in RabbitMQ for the backend to collect."
    secs = [
        _sec(ch1, ch1, 10, "", is_chapter=True),
        _sec(ch1, "1.1 Reason for choosing the topic", 10, "The motivation of this project is the lack of tools for students. " * 3),
        _sec(ch1, "1.2 Objectives", 11, "The main objective is a tutor; the goal is to help students practice. " * 2),
        _sec(ch4, ch4, 60, "", is_chapter=True),
        _sec(ch4, "4.1 Architecture", 65, broker),
        _sec(ch4, "4.2 Workers", 66, store),
        _sec(ch5, ch5, 70, "", is_chapter=True),
        _sec(ch5, "5.1 Comparison with related systems", 71,
             ("x " * 120) + "Compared with existing tutors, our system outperforms the baseline on accuracy (Table 5.1). ",
             table=True, citation=True),
    ]
    passages = [{"section": i, "page": s["page"], "text": s["text"]} for i, s in enumerate(secs) if s["text"]]
    return {"ok": True, "reason": None, "sections": secs, "passages": passages}


def test_no_split_fallback_unknown_question_is_uncheckable():
    ids, source = ce.tag_concepts("Mức độ tự động hóa quy trình nghiệp vụ?", use_llm=False)
    assert ids == [] and "tách" not in source
    sp = ce.make_search_spec("Mức độ tự động hóa quy trình nghiệp vụ?", use_llm=False)
    assert sp["concepts"] == [] and sp["body_keywords"] == [] and sp["heading_keywords"] == []
    r = ce.evaluate_question("Mức độ tự động hóa quy trình nghiệp vụ?", sp, fake_index())
    assert r["result"] == ce.UNCHECKABLE and r["reason"] == ce.NO_SEARCH_REASON, r
    # an old MACHINE-generated search spec from the word-splitting fallback -> rebuilt by concept (the phrase "quyết bài" isn't kept)
    old = {"heading_keywords": [], "body_keywords": ["quyết bài", "án sử"], "require": {}, "source": "dự phòng: cụm 2 âm tiết"}
    up = ce.upgrade_spec("Dự án có giải quyết bài toán đặt ra không?", old, use_llm=False)
    assert "quyết bài" not in up["body_keywords"] and up["concepts"] == ["problem"], up
    # an old search spec EDITED by a person -> keeps exactly the person's keywords (a custom concept)
    mine = {"heading_keywords": ["Kết luận"], "body_keywords": ["đóng góp"], "require": {}, "source": "người sửa trên trang kết quả"}
    up = ce.upgrade_spec("?", mine, use_llm=False)
    assert up["concepts"] == [ce.CUSTOM] and up["custom"] == {"heading": ["Kết luận"], "body": ["đóng góp"]}
    print("test_no_split_fallback_unknown_question_is_uncheckable: pass")


def test_message_broker_case_reproduced():
    idx = fake_index()
    # the fake index has no comparison section -> drops section 5.1 to reproduce baocao2's situation exactly (only design/implementation chapters)
    idx2 = dict(idx, passages=[p for p in idx["passages"] if p["section"] != 7])
    q = "Có so sánh kết quả của đề tài với các nghiên cứu khác không?"
    for concepts in (["comparison"], ["comparison", "result_analysis"], ["result_analysis"], ["experiment"]):
        r = ce.evaluate_question(q, ce.build_spec(concepts, q), idx2)
        assert r["result"] != ce.HAS_EVIDENCE, (concepts, r)
        assert r["excerpt"] is None or "message broker" not in r["excerpt"], r
    # the heading "SYSTEM DESIGN AND IMPLEMENTATION" (generic) must not count as a heading match
    r = ce.evaluate_question(q, ce.build_spec(["result_analysis"], q), idx2)
    assert "tiêu đề khớp" not in r["reason"], r
    # when the essay DOES have a real comparison passage -> evidence found, the excerpt is that passage and contains the matched keywords
    r = ce.evaluate_question(q, ce.build_spec(["comparison"], q), idx)
    assert r["result"] == ce.HAS_EVIDENCE and r["page"] == 71, r
    assert all(k.lower() in r["excerpt"].lower() for k in r["matched_keywords"]), r
    assert "message broker" not in r["excerpt"]
    print("test_message_broker_case_reproduced: pass")


def test_two_keywords_or_specific():
    idx = fake_index()
    # "1.1 Reason…": "motivation" (1 body keyword of 'reason') + a heading match -> still NOT enough (needs 2, or 1 specific)
    r = ce.evaluate_question("lý do?", ce.build_spec(["reason"], "lý do chọn đề tài?"), idx)
    assert r["result"] == ce.NOT_FOUND, r
    # "1.2 Objectives": "objective" + "goal" = 2 different keywords of 'objectives' in the same paragraph -> evidence found
    r = ce.evaluate_question("mục tiêu?", ce.build_spec(["objectives"], "mục tiêu?"), idx)
    assert r["result"] == ce.HAS_EVIDENCE and r["page"] == 11 and set(k.lower() for k in r["matched_keywords"]) >= {"objective", "goal"}, r
    assert any("tiêu đề '1.2 Objectives'" in s for s in r["signals"])
    # 1 SPECIFIC keyword ('accuracy' of 'experiment') is enough; the excerpt contains exactly that keyword
    r = ce.evaluate_question("có test?", ce.build_spec(["experiment"], "có đánh giá khoa học không?"), idx)
    assert r["result"] == ce.HAS_EVIDENCE and r["matched_keywords"] == ["accuracy"] and "accuracy" in r["excerpt"], r
    assert len(r["excerpt"]) <= ce.EXCERPT_CHARS + 2
    # a structural requirement (a figure) not met -> not found
    sp = ce.build_spec(["experiment"], "?", require={"table": False, "figure": True, "citation": False})
    assert ce.evaluate_question("có hình?", sp, idx)["result"] == ce.NOT_FOUND
    # an index with no chapters -> unverifiable
    r = ce.evaluate_question("?", ce.build_spec(["reason"], "?"), {"ok": False, "reason": "không xác định được chương"})
    assert r["result"] == ce.UNCHECKABLE and "chương" in r["reason"]
    print("test_two_keywords_or_specific: pass")


def test_normalize_and_concepts_file():
    d = ce.load_concepts()
    for g in ("implementation", "design", "system", "overview", "introduction", "chapter", "triển khai", "thiết kế", "tổng quan"):
        assert g in d["generic_headings"], g
    for c in d["concepts"]:
        for part in ("heading", "body"):
            assert c[part]["vi"] and c[part]["en"], (c["id"], part)       # bilingual in both heading and body
    sp = ce.normalize_spec({"concepts": ["comparison"], "extra_body": ["benchmark run"], "require": {"table": True}})
    assert sp["concepts"] == ["comparison", ce.CUSTOM] and sp["require"]["table"] and "benchmark run" in sp["body_keywords"]
    try:
        ce.normalize_spec({"concepts": ["khong_ton_tai"]})
        raise SystemExit("an unknown concept must be rejected")
    except ValueError:
        pass
    print("test_normalize_and_concepts_file: pass")


def test_quality_judgment_blocked():
    """2C-6 task 2: a question judging quality / degree -> 'không kiểm được — câu hỏi cần người chấm đánh giá' (unverifiable — needs a grader's judgment), no search."""
    idx = fake_index()
    for q in ("Bài toán được giải quyết ở mức độ nào (đơn giản, trung bình, phức tạp)?", "Dự án sử dụng bao nhiêu kiến thức chuyên môn?",
              "Nội dung thực hiện có thể được đánh giá là đầy đủ và hợp lý không?", "Số lượng câu hỏi được trả lời có đạt yêu cầu không?",
              "To what extent does the report evaluate results?", "How well is the method justified?"):
        sp = ce.build_spec(["result_analysis"], q)
        r = ce.evaluate_question(q, sp, idx)
        assert r["result"] == ce.UNCHECKABLE and r["reason"] == ce.QUALITY_REASON and r["excerpt"] is None, (q, r)
    for q in ("Có so sánh kết quả của đề tài với các nghiên cứu khác không?", "Mức độ tự động hóa quy trình nghiệp vụ?"):
        assert not ce.is_quality_judgment(q), q
    print("test_quality_judgment_blocked: pass")


def main():
    test_no_split_fallback_unknown_question_is_uncheckable()
    test_quality_judgment_blocked()
    test_message_broker_case_reproduced()
    test_two_keywords_or_specific()
    test_normalize_and_concepts_file()
    print("test_content_evidence: pass")


if __name__ == "__main__":
    main()
