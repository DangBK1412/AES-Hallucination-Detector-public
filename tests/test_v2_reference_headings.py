# -*- coding: utf-8 -*-
"""3A-7 (v2) fix 3 — the reference-list heading in more forms. Self-authored Markdown, offline.
    python tests/run_all.py tests/test_v2_reference_headings.py
  a. Vietnamese «Tài liệu tham khảo», «Danh mục tài liệu tham khảo», «DANH MỤC CÁC TÀI LIỆU THAM KHẢO», «Danh sách tài liệu
     tham khảo», «Nguồn tham khảo»; numbered («6. Tài liệu tham khảo», «Chương 6. Danh mục tài liệu tham khảo»); with the
     accents DECOMPOSED (NFD) — found both as a Markdown heading (step01 classify_title -> parse_references_from_sections)
     and as a plain line (find_reference_section / parse_references)
  b. French, German, Spanish, Portuguese headings: «Références», «Références bibliographiques», «Bibliographie», «Literatur»,
     «Literaturverzeichnis», «Quellenverzeichnis», «Referencias», «Referencias bibliográficas», «Bibliografía», «Referências»
  c. not a heading: a body sentence starting with «References» / «Tài liệu tham khảo», «Literatur und Kultur»
"""
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import citation_extractor as ce  # noqa: E402
from step01_parse_sections import attach_full_text, classify_title, parse_sections  # noqa: E402

ENTRIES = ('[1] A. Doe, "Example title of the first source," Example J., vol. 1, 2020.\n\n'
           '[2] B. Roe, "Example title of the second source," Example Conf., 2021.\n')
VI = ["Tài liệu tham khảo", "TÀI LIỆU THAM KHẢO", "Danh mục tài liệu tham khảo", "DANH MỤC CÁC TÀI LIỆU THAM KHẢO",
      "Danh sách tài liệu tham khảo", "Nguồn tham khảo", "6. Tài liệu tham khảo", "Chương 6. Danh mục tài liệu tham khảo"]
OTHER = ["Références", "Références bibliographiques", "Bibliographie", "Literatur", "Literaturverzeichnis",
         "Quellenverzeichnis", "Referencias", "Referencias bibliográficas", "Bibliografía", "Referências", "VI. References"]


def _md(heading, hashes="## "):
    return f"# Mở đầu\n\nNội dung mẫu của bài [1], [2].\n\n{hashes}{heading}\n\n{ENTRIES}"


def _found(heading):
    """-> (classified as references, entries via sections, entries via a plain-line heading)"""
    secs = parse_sections(_md(heading))
    attach_full_text(secs)
    cls = any(s.section_type == "references" for s in secs)
    via_sections = len(ce.parse_references_from_sections([s.__dict__ for s in secs], repair=True))
    via_line = len(ce.parse_references(_md(heading, hashes=""), repair=True))
    return cls, via_sections, via_line


def test_a_vietnamese():
    for h in VI:
        for form in (h, unicodedata.normalize("NFD", h)):
            assert _found(form) == (True, 2, 2), (form, _found(form))
    print("a. Vietnamese headings (also NFD, numbered) found as a section and as a plain line -- pass")


def test_b_other_languages():
    for h in OTHER:
        assert _found(h) == (True, 2, 2), (h, _found(h))
    print("b. French / German / Spanish / Portuguese headings found -- pass")


def test_c_not_headings():
    for line in ("References to earlier work are discussed below.", "Tài liệu tham khảo được liệt kê ở cuối bài.",
                 "Literatur und Kultur"):
        assert not ce.REFERENCES_HEADER_PATTERN.search(line), line
    assert classify_title("Literatur und Kultur") == "content"
    print("c. body sentences / other titles are not headings -- pass")


if __name__ == "__main__":
    test_a_vietnamese()
    test_b_other_languages()
    test_c_not_headings()
    print("ALL PASS")
