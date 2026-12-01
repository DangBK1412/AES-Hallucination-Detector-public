# -*- coding: utf-8 -*-
"""
Test for the heading layer (checker/semantic_headings.py) + the keyword file eval/semantic_heading_keywords_2026-09-26.json.
1. Keywords: the VERBATIM sample headings from the regulation (Template 6 in Vietnamese, Template 6E in English) must match
   the correct requirements; confusable headings must NOT match.
2. Integration: a PDF built per Template 6 / 6E (chapter 1 with 1.1-1.5) -> the Introduction requirements pass; dropping a
   section -> "not checkable", NEVER "fail".
    python eval/test_semantic_headings.py
"""
import sys
import tempfile
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.build_seeded_fixtures import BASE_LAYOUT, render  # noqa: E402
from checker.semantic_headings import check_headings, load_keywords  # noqa: E402

KW = load_keywords()


def hit(cid, title):
    t = title.lower()
    return any(k in t for k in KW[cid]["vi"] + KW[cid]["en"])


# (code, title, expected match) — first 12 lines = VERBATIM sample table-of-contents headings from the regulation
CASES = [
    ("SEM-INTRO-REASON-01", "1.1 Lý do chọn đề tài", True),
    ("SEM-INTRO-REASON-01", "1.1 Reason for choosing topic", True),
    ("SEM-INTRO-PURPOSE-01", "1.2 Mục tiêu thực hiện đề tài", True),
    ("SEM-INTRO-PURPOSE-01", "1.2 Target implementation", True),
    ("SEM-INTRO-OBJECT-01", "1.3 Đối tượng và phạm vi nghiên cứu", True),
    ("SEM-INTRO-SCOPE-01", "1.3 Đối tượng và phạm vi nghiên cứu", True),
    ("SEM-INTRO-OBJECT-01", "1.3 Object and scope of the study", True),
    ("SEM-INTRO-SCOPE-01", "1.3 Object and scope of the study", True),
    ("SEM-INTRO-SIGNIF-PRAC-01", "1.5 Ý nghĩa thực tiễn của đề tài", True),
    ("SEM-INTRO-SIGNIF-PRAC-01", "1.5 Practical significance", True),
    ("SEM-RESULTS-DISCUSS-01", "5.1 Nhận xét 1", True),
    ("SEM-RESULTS-DISCUSS-01", "5.1 Comment 1", True),
    # confusable headings must NOT match
    ("SEM-INTRO-REASON-01", "1.1 Background", False),                  # background != reason for choosing the topic (deliberately excluded)
    ("SEM-INTRO-SIGNIF-SCI-01", "1.5 Ý nghĩa thực tiễn của đề tài", False),   # practical != scientific
    ("SEM-INTRO-SIGNIF-SCI-01", "1.4 Practical significance", False),
    ("SEM-INTRO-SIGNIF-PRAC-01", "1.4 Ý nghĩa khoa học", False),
    ("SEM-INTRO-SCOPE-01", "1.2 Mục tiêu", False),
    ("SEM-OVERVIEW-ANALYZE-01", "2.1 Giới thiệu", False),
    ("SEM-OVERVIEW-ANALYZE-01", "2.2 AI System Overview", False),      # technical overview != literature overview
    ("SEM-CONC-RESULTS-01", "6.2 Hướng phát triển", False),
]

TEXT = "Nội dung của mục này gồm nhiều từ để vượt ngưỡng tối thiểu của một mục không rỗng trong phép kiểm."


def _pdf(vi=True, drop=()):
    if vi:
        heads = [("chapter", "CHƯƠNG 1. MỞ ĐẦU"), ("h", "1.1 Lý do chọn đề tài"), ("h", "1.2 Mục tiêu thực hiện đề tài"),
                 ("h", "1.3 Đối tượng và phạm vi nghiên cứu"), ("h", "1.4 Phương pháp nghiên cứu"), ("h", "1.5 Ý nghĩa thực tiễn của đề tài")]
        rest = [("chapter", "CHƯƠNG 2. TỔNG QUAN"), ("h", "2.1 Giới thiệu"), ("chapter", "CHƯƠNG 6. KẾT LUẬN"), ("h", "6.1 Kết luận")]
    else:
        heads = [("chapter", "CHAPTER 1. INTRODUCTION"), ("h", "1.1 Reason for choosing topic"), ("h", "1.2 Target implementation"),
                 ("h", "1.3 Object and scope of the study"), ("h", "1.4 Research method"), ("h", "1.5 Practical significance")]
        rest = [("chapter", "CHAPTER 2. OVERVIEW"), ("h", "2.1 Introduction"), ("chapter", "CHAPTER 6. CONCLUSION"), ("h", "6.1 Conclusion")]
    content = []
    for kind, t in heads + rest:
        if t in drop:
            continue
        if kind == "chapter" and content:
            content.append(("pagebreak",))
        content.append((kind, t))
        content.append(("p", TEXT))
    d = Path(tempfile.mkdtemp()) / "h.pdf"
    render(d, [("title", "MỤC LỤC" if vi else "CONTENTS"), ("line", "x"), ("pagebreak",)], content, BASE_LAYOUT)
    return d


def status(pdf):
    return {f["clause_id"]: f["status"] for f in check_headings(fitz.open(str(pdf)))}


def main():
    bad = 0
    for cid, title, want in CASES:
        got = hit(cid, title)
        ok = got == want
        bad += not ok
        if not ok:
            print(f"[FAIL] {cid} <- {title!r}: match={got}, expected {want}")
    print(f"keywords: {len(CASES) - bad}/{len(CASES)} correct")
    for vi in (True, False):
        st = status(_pdf(vi))
        want = ["SEM-INTRO-REASON-01", "SEM-INTRO-PURPOSE-01", "SEM-INTRO-OBJECT-01", "SEM-INTRO-SCOPE-01", "SEM-INTRO-SIGNIF-PRAC-01"]
        for cid in want:
            if st[cid] != "đạt":
                bad += 1
                print(f"[FAIL] {'VI' if vi else 'EN'} {cid}: {st[cid]}")
        for cid in ("SEM-INTRO-SIGNIF-SCI-01", "SEM-OVERVIEW-ANALYZE-01", "SEM-CONC-NOCOMMENT-01", "SEM-ABSTRACT-PROBLEM-01"):
            if st[cid] != "không kiểm được":
                bad += 1
                print(f"[FAIL] {'VI' if vi else 'EN'} {cid}: {st[cid]} (expected không kiểm được)")
        drop = ("1.3 Đối tượng và phạm vi nghiên cứu",) if vi else ("1.3 Object and scope of the study",)
        st2 = status(_pdf(vi, drop))
        for cid in ("SEM-INTRO-OBJECT-01", "SEM-INTRO-SCOPE-01"):
            if st2[cid] != "không kiểm được":
                bad += 1
                print(f"[FAIL] dropped section 1.3: {cid} = {st2[cid]} (expected không kiểm được, NOT fail)")
        if any(v == "không đạt" for v in list(st.values()) + list(st2.values())):
            bad += 1
            print("[FAIL] the heading layer must never report không đạt (fail)")
    print("GREEN" if not bad else f"RED ({bad})")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
