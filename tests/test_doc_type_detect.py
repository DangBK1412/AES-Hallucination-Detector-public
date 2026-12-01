# -*- coding: utf-8 -*-
"""
Tests the doc_type detector (round 33, task 0e) on SELF-AUTHORED fixtures. Does NOT guess eval_stream (that's a human
decision, see eval/corpus_doc_type.json) — only checks doc_type_guess.
2026-11-06 fix: this used to use 3 real essays in uploads/ (now lost, not recoverable). Now: fake cover pages built
with fitz in a temp folder (each cover is exactly one of the detector's cases) + committed fixtures.
    python eval/test_doc_type_detect.py
"""
import sys
import tempfile
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import doc_type_detect as dd  # noqa: E402

# fake covers: (the text lines on page 1, the expected result). Unaccented text so fitz's default font keeps every character.
COVERS = {
    "bia_khoa_luan": (["EXAMPLE UNIVERSITY", "UNDERGRADUATE THESIS OF", "INFORMATION TECHNOLOGY"], dd.THESIS),
    "bia_mon_hoc": (["EXAMPLE UNIVERSITY", "FINAL REPORT", "Course: Software Engineering"], dd.COURSE_REPORT),
    # an "INFORMATION TECHNOLOGY PROJECT 2" cover: 'PROJECT' on its own is NOT a signal -> "unclear" is correct
    "bia_project_2": (["EXAMPLE UNIVERSITY", "INFORMATION TECHNOLOGY PROJECT 2", "Topic: Example system"], dd.UNCLEAR),
    "bia_mau_thuan": (["UNDERGRADUATE THESIS OF", "MIDTERM REPORT"], dd.UNCLEAR),          # matches BOTH groups -> no guess
}


def _cover_pdf(path, lines):
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((72, 120 + 28 * i), line, fontsize=16)
    doc.new_page().insert_text((72, 120), "CHAPTER 1. INTRODUCTION", fontsize=13)
    doc.save(str(path))
    doc.close()


def main():
    with tempfile.TemporaryDirectory() as d:
        for name, (lines, expect) in COVERS.items():
            pdf = Path(d) / f"{name}.pdf"
            _cover_pdf(pdf, lines)
            r = dd.detect(pdf)
            print(f"{name}: {r['doc_type_guess']} (expected {expect}) | thesis={len(r['thesis_signals_found'])} "
                  f"| course={len(r['course_report_signals_found'])}")
            assert r["doc_type_guess"] == expect, (name, r)
            assert not any(s["text"] == "PROJECT" for s in r["thesis_signals_found"] + r["course_report_signals_found"]), \
                "'PROJECT' đứng một mình không được là dấu hiệu"

    base = dd.detect(ROOT / "tests" / "fixtures" / "seeded" / "base.pdf")
    assert base["doc_type_guess"] == dd.THESIS, base   # the base fixture uses exactly template 1E "UNDERGRADUATE THESIS OF"
    golden = dd.detect(ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf")
    assert golden["doc_type_guess"] == dd.UNCLEAR, golden   # the golden sample has no cover page -> matches no signal

    print("test_doc_type_detect: pass")


if __name__ == "__main__":
    main()
