# -*- coding: utf-8 -*-
"""
Tests reference-list splitting (TASK 3, 3rd feedback round): parse_references()
(citation_extractor.py) merged several entries into 1 when an author wrote their
full name with no initial, or the year came with a month ("(October 2015)") --
seen on a real essay (8 real entries -> 4 "entries", 1 entry containing 4 sources).

Each scenario uses reportlab (build_seeded_fixtures.Doc) to build a PDF with an
N-entry reference list, with different line-break styles; the test asserts that
checker.compliance_checks_v1.reference_entries() returns EXACTLY N entries, each
containing exactly 1 "(Year)" marker. Written BEFORE fixing the parser (as the
reviewer requested).

    python eval/test_reference_parsing.py
"""
import sys
import tempfile
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.build_seeded_fixtures import BASE_FRONT, BASE_LAYOUT, render
from checker.compliance_checks_v1 import reference_entries, _ENTRY_HEADER

# 3B-7: SELF-AUTHORED entries (not taken from any real essay), KEEPING EXACTLY THE SHAPE of the 7 entry types seen in
# real reference lists (same positions): a conference with a month + IEEE; glued-together abbreviated authors + curly
# quotes + Vol./No./pp.; 'and' between 2 authors; straight quotes; a full name + a comma before (month year) + 'At:';
# several full-name authors + 'no.'; full names with no abbreviation + an article code.
SAMPLE_REFS = [
    "Varga, T., Lindqvist, H., & Osei, K. M. (2014, October). Document stores vs relational engines for course portals. In 2014 second international conference on example data systems and web technologies (pp. 210-218). IEEE.",
    "Dorn, R.K. (1993). “From routine practice to reflective teaching: notes on peer review”, Journal of Example Pedagogy, Vol. 11 No. 2, pp. 44-58.",
    "Hale, C.T. and Moon, S.Y. (2006). “An exploratory study on the adoption factors of campus tutoring apps”, The Example Journal of Learning Systems, Vol. 9 No. 4, pp. 201-219.",
    'Petrov, D. (2011). "Introduction to graph stores." Example Open Software Developers Meeting (EOSDM).',
    "Lukas Brönner, (March 2016). Learner Engagement and Feedback in Flashcard Apps, Example Computing – EXC 2016 9th International Conference Proceedings At: Bergen, Norway.",
    'Ortega, Lucia, Ravi Anand, Mei Tanaka, and Omar Haddad (2020). "Full-stack JavaScript for student projects." Example Review of Applied Software Studies 12, no. 3 4410-4421.',
    "Priya Natarajan, Arun Menon, Kavya Ramesh Iyer, Sunil K (2019). “Survey Paper on Mobile Frameworks, Caches and App Stacks” EXJRT-V6123456.",
]
# Other forms: a full-name author, an organization name, a short title (a short line, an early line break)
EXTRA = [
    "Nguyen Van An and Tran Thi Binh (2019). Kiem thu phan mem. Ha Noi, Viet Nam: Nxb Khoa hoc.",
    "World Wide Web Consortium (2018). Web Content Accessibility Guidelines 2.1.",
    "Le, H. (2022, March 5). Short title. Blog.",
    "Pham Minh Duc, Hoang Anh, Do Van Nam, Vu Lan, and Bui Hoa (2020). A very long title that certainly wraps across at least three physical lines of the page so that the next entry starts on a fresh line right after a wrapped tail line. Journal of Testing, 5(2), 1-20.",
]


def _render(entries, blank_between=False, sub=None):
    content = [("chapter", "CHƯƠNG 1. MỞ ĐẦU"),
               ("p", "Nội dung mở đầu ngắn dùng để tách phần thân bài khỏi danh mục tham khảo trong bài kiểm tra này."),
               ("pagebreak",), ("reftitle", "DANH MỤC TÀI LIỆU THAM KHẢO")]
    if sub:
        content.append(("refsub", sub))
    for e in entries:
        content.append(("ref", e))
        if blank_between:
            content.append(("refgap",))
    d = Path(tempfile.mkdtemp()) / "refs.pdf"
    render(d, BASE_FRONT, content, BASE_LAYOUT)
    return d


# VERBATIM APA examples from the regulation (docs/huong_dan_extracted_text.txt lines 90-144), including an
# ORGANIZATION author ("Department of Finance and Administration. (2006).", line 136).
from tests.test_reflist_style import APA as REGULATION_APA
ORG_ENTRY = "Department of Finance and Administration. (2006). Delivering Australian Government services: Managing multiple channels. Canberra, Australia: Author."

SCENARIOS = {
    "regulation_examples_11": dict(entries=REGULATION_APA),
    "org_author_between_person_entries": dict(entries=[SAMPLE_REFS[1], ORG_ENTRY, SAMPLE_REFS[2]]),
    "sample_7_entries": dict(entries=SAMPLE_REFS),
    "sample_with_language_subheading": dict(entries=SAMPLE_REFS, sub="English"),
    "sample_blank_line_between": dict(entries=SAMPLE_REFS, blank_between=True),
    "mixed_short_and_long_entries": dict(entries=EXTRA + SAMPLE_REFS[:3]),
    "single_entry": dict(entries=SAMPLE_REFS[:1]),
    "two_entries_fullname_no_initials": dict(entries=[SAMPLE_REFS[4], SAMPLE_REFS[6]]),
}


def run():
    failures = []
    for name, sc in SCENARIOS.items():
        pdf = _render(**sc)
        doc = fitz.open(str(pdf))
        entries, method, _ = reference_entries(doc)
        want = len(sc["entries"])
        bad = [e[:70] for e in entries if len(_ENTRY_HEADER.findall(e)) != 1]
        ok = len(entries) == want and not bad
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: expected {want} entries, got {len(entries)} ({method})"
              + (f"; {len(bad)} entries without exactly 1 marker" if bad else ""))
        if not ok:
            failures.append(name)
            for e in entries:
                print("      -", e[:110])
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    run()
