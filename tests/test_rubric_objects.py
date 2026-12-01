# -*- coding: utf-8 -*-
"""2C-3 (after the out-of-sample QCE trial) -- tests the GENERAL fixes to the free-text rubric reader, on SELF-AUTHORED
FIXTURES (no QCE content):
- joining PDF lines into whole sentences, including a bullet that wraps mid-sentence (task 3);
- keeping noun-phrase criteria under a "criteria/tiêu chí/evaluation/đánh giá" heading (task 3);
- blocking silent mis-assignment (task 1): a flag when a unit doesn't mention the check's object / the same check for
  several units; /rubric doesn't show "all params present — will check" for a flagged criterion;
- object classification (task 2): an LLM error -> keeps the unit (default A); a content question that's about the rubric
  itself is blocked;
- (with Ollama) really runs extract_criteria_v2 on the fixture.
    python eval/test_rubric_objects.py
"""
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import ollama_local as ol  # noqa: E402
from checker import rubric_llm_extract as rle  # noqa: E402
from checker import rubric_pdf_reader as rpr  # noqa: E402
from checker import rubric_unit_filter as ruf  # noqa: E402
from checker import rubric_unit_split as rus  # noqa: E402

FIXTURE = ROOT / "eval_scratch" / "rubric_fixtures" / "bullets_wrapped.pdf"
# Physical lines as if a PDF had wrapped them automatically ("full" line length ~ 80 characters); NOT taken from any real file.
LINES = [
    "FIXTURE — TỰ SOẠN, KHÔNG DÙNG ĐỂ ĐÁNH GIÁ",
    "Submission requirements",
    "Each submitted report must not exceed fifteen pages including all figures and the",
    "appendices, and it must use the official template provided by the department.",
    "● Every source used in the report shall be cited in the text and listed in the reference",
    "list at the end of the report.",
    "● The use of generative AI tools shall be disclosed in a short statement placed in the",
    "acknowledgements section of the report.",
    "Evaluation criteria:",
    "● Clarity of the problem statement",
    "● Soundness of the method",
    "● Quality of the written presentation",
    "Notes for graders",
    "Graders should read the whole report before writing comments and should keep each comment",
    "polite, specific and short.",
    "The grading committee meets on the second Monday of each month.",
]


# Each PARAGRAPH (the lines of one text block, like a real PDF) -- line indices into LINES
BLOCKS = [[0], [1], [2, 3], [4, 5], [6, 7], [8], [9, 10, 11], [12], [13, 14], [15]]
from tests.build_seeded_fixtures import font_path as _font_path  # noqa: E402  -- 1.0.0: Arial (Windows) or Liberation Sans (Linux)
FONT_FILE = _font_path("Arial") or Path("C:/Windows/Fonts/arial.ttf")   # has "●" and Vietnamese diacritics; helv (the default) doesn't


def build_fixture():
    import fitz
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    kw = {"fontfile": str(FONT_FILE), "fontname": "F0"} if FONT_FILE.is_file() else {"fontname": "helv"}
    y = 60
    for block in BLOCKS:
        page.insert_text((40, y), "\n".join(LINES[i] for i in block), fontsize=9, lineheight=1.4, **kw)
        y += 13 * len(block) + 14
    doc.save(str(FIXTURE))
    doc.close()
    return FIXTURE


def _norm(t):
    return re.sub(r"\s+", " ", t).strip()   # Arial inserts a non-breaking space ( ) instead of a regular space


def _units():
    ex = rpr.extract_rubric(build_fixture())
    return ex, rus.split_units(ex)


def test_line_joining():
    ex, units = _units()
    texts = [_norm(u["text"]) for u in units]
    assert any(t.startswith("Each submitted report must not exceed fifteen pages") and t.endswith("by the department.")
               for t in texts), texts
    assert any(t.startswith("● Every source") and t.endswith("at the end of the report.") for t in texts), texts
    assert any(t.startswith("● The use of generative AI") and t.endswith("section of the report.") for t in texts), texts
    crit = [_norm(u["text"]) for u in units if u["bullet"] and _norm(u["text"]).startswith("● ") and len(u["text"].split()) <= 7]
    assert crit == ["● Clarity of the problem statement", "● Soundness of the method",
                                         "● Quality of the written presentation"], crit
    assert any(t.startswith("Graders should read") and t.endswith("specific and short.") for t in texts), texts
    # covers the full text (no characters lost)
    covered = re.sub(r"\s+", "", "".join(u["text"] for u in units))
    assert Counter(covered) == Counter(re.sub(r"\s+", "", rpr.full_text(ex)))
    print("test_line_joining: pass")


def test_filter_keeps_noun_phrase_criteria():
    _ex, units = _units()
    kept, _out = ruf.filter_units(units)
    kept_txt = [_norm(u["text"]) for u in kept]
    for c in ("● Clarity of the problem statement", "● Soundness of the method", "● Quality of the written presentation"):
        assert c in kept_txt, kept_txt
    assert all(u.get("keep_reason") for u in kept if _norm(u["text"]).startswith("● ") and len(u["text"].split()) <= 7)
    assert any("fifteen pages" in t for t in kept_txt)
    assert not any(t.startswith("The grading committee") for t in kept_txt)   # not normative, no bullet
    print("test_filter_keeps_noun_phrase_criteria: pass")


def test_assignment_flags_and_status():
    cs = [{"quote": "Graders should keep each comment short", "function": "check_intext_citation_and_xref"},
          {"quote": "AI use shall be disclosed in the acknowledgements", "function": "check_intext_citation_and_xref"},
          {"quote": "Every source shall be cited in the text", "function": "check_intext_citation_and_xref"},
          {"quote": "Lề trái 3,5 cm", "function": "check_margins"}]
    rle.assignment_flags(cs)
    assert cs[0]["assignment_flags"] and cs[1]["assignment_flags"] and cs[2]["assignment_flags"], cs
    assert any("không nhắc đối tượng" in f for f in cs[0]["assignment_flags"])
    assert any("cùng phép kiểm" in f for f in cs[2]["assignment_flags"]) and not any("không nhắc" in f for f in cs[2]["assignment_flags"])
    assert cs[3]["assignment_flags"] == []
    import rubric_web as rw
    st, label, _m = rw._criterion_status(dict(cs[0], kind="tất định", params={}))
    assert st == "assign_unsure" and "sẽ kiểm" not in label, label
    st, label, _m = rw._criterion_status(dict(cs[3], kind="tất định", params={"margin_spec_cm": {}}))
    assert st != "assign_unsure"
    # 2C-7: dropped the 2C-5 task 0b demotion rule — a criterion flagged for an object mismatch KEEPS its check, it's just "unsure"
    assert not hasattr(rle, "demote_mismatched")
    assert cs[0]["function"] == "check_intext_citation_and_xref" and "llm_proposed_function" not in cs[0]
    print("test_assignment_flags_and_status: pass")


def test_object_fallback_and_question_block():
    units = [{"n": 1, "text": "a"}, {"n": 2, "text": "b"}]
    orig = ol.call
    ol.call = lambda *a, **k: '[{"unit": 1, "object": "C"}, {"unit": 2, "object": "Z"}]'
    try:
        objs = rle.classify_unit_objects(units)
    finally:
        ol.call = orig
    assert objs[1] == {"object": "C", "source": "LLM"} and objs[2]["object"] == "A" and "mặc định" in objs[2]["source"]
    ex = {"pages": [{"page": 1, "text": "The report must include an evaluation section with experiments.", "tables": []}]}
    ol.call = lambda *a, **k: ('[{"question": "Có mục đánh giá với thực nghiệm không?", "quote": "The report must include an evaluation section with experiments."},'
                               ' {"question": "Có bao nhiêu reviewer cho mỗi track?", "quote": "The report must include an evaluation section with experiments."}]')
    try:
        qs, rej = rle._extract_content_questions(ex, source_text="The report must include an evaluation section with experiments.")
    finally:
        ol.call = orig
    assert [q["question"] for q in qs] == ["Có mục đánh giá với thực nghiệm không?"], qs
    assert any("chính tài liệu rubric" in r["reason"] for r in rej), rej
    print("test_object_fallback_and_question_block: pass")


def test_fixture_end_to_end_llm():
    if not ol.is_server_reachable():
        print("test_fixture_end_to_end_llm: SKIPPED (Ollama isn't running)")
        return
    ex = rpr.extract_rubric(build_fixture())
    r = rle.extract_criteria_v2(ex)
    objs = {u["text"][:40]: u.get("object") for u in r["units"]}
    quotes = [_norm(c["quote"]) for c in r["criteria"]]
    for c in ("● Clarity of the problem statement", "● Soundness of the method", "● Quality of the written presentation"):
        assert c in quotes, (quotes, objs)
    assert not any(q.startswith("Graders should") for q in quotes), quotes
    assert not any("committee meets" in q for q in quotes), quotes
    for c in r["criteria"]:
        if c.get("function") and c.get("assignment_flags"):
            import rubric_web as rw
            assert rw._criterion_status(dict(c, kind="tất định"))[0] == "assign_unsure"
    for q in r["content_questions"]:
        assert not any(rle._kw_hit(q["question"], t) for t in rle._object_config()["rubric_self_terms"]), q
    print(f"test_fixture_end_to_end_llm: pass ({len(r['criteria'])} criteria)")


def test_template_rubric():
    """Task 4: the 'one criterion per row' rubric template can be read; the 3-row table rubric (fixture) still goes through the old splitter."""
    import shutil
    import tempfile
    import openpyxl
    from tests import build_rubric_template as brt
    from checker import rubric_interpret as ri
    from checker import rubric_table_parse as rtp
    p = Path(tempfile.mkdtemp()) / "mau.xlsx"
    brt.build(p)
    assert rtp.parse_xlsx_rubric_any(p, "Rubric") == []          # an empty template: no criteria
    wb = openpyxl.load_workbook(p)
    wb["Rubric"].append(["Trích dẫn nguồn", "Mọi nguồn đều được trích", "Đủ", "Thiếu", None, None, "ghi chú"])
    wb["Rubric"].append(["Originality and novelty"])
    wb.save(p)
    cs = rtp.parse_xlsx_rubric_any(p, "Rubric")
    assert [c["quote"] for c in cs] == ["Trích dẫn nguồn: Mọi nguồn đều được trích", "Originality and novelty"], cs
    assert cs[0]["levels"] == {"C": {"value": None, "desc": "Đủ"}, "D": {"value": None, "desc": "Thiếu"}}
    assert cs[0]["source"] == "Rubric!A2:G2" and cs[0]["admin_note"] == "ghi chú"
    assert [(x["sheet"], x["role"]) for x in ri.select_parts(p)] == [("Rubric", ri.ROLE_RUBRIC), ("Hướng dẫn", ri.ROLE_SKIP)]
    fx = ROOT / "eval_scratch" / "rubric_fixtures" / "table_rubric_alt_labels.xlsx"
    if fx.is_file():
        assert rtp.parse_xlsx_rubric_any(fx, "GradingSheet") == rtp.parse_xlsx_table_rubric(fx, "GradingSheet")
    shutil.rmtree(p.parent, ignore_errors=True)
    print("test_template_rubric: pass")


def main():
    test_template_rubric()
    test_line_joining()
    test_filter_keeps_noun_phrase_criteria()
    test_assignment_flags_and_status()
    test_object_fallback_and_question_block()
    test_fixture_end_to_end_llm()
    print("test_rubric_objects: pass")


if __name__ == "__main__":
    main()
