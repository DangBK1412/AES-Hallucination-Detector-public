# -*- coding: utf-8 -*-
"""
TASK 2 (compliance-module spec report, 1st feedback round, 2026-09-23): a test
suite for APA_CITATION_PATTERN (checker/citation_presence_check.py) -- every example
MUST be taken DIRECTLY from docs/huong_dan_extracted_text.txt (the real regulation
the university provided), NEVER invented. Purpose: so whoever edits the regex later
can't silently break it -- run this file before changing the regex.

HOW TO RUN:
    python eval/test_apa_citation_pattern.py
"""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from checker.citation_presence_check import (
    APA_CITATION_PATTERN, PARENTHETICAL_CITATION_PATTERN, NARRATIVE_CITATION_PATTERN,
    LEGAL_DOC_PATTERN, has_citation,
)

# Source: docs/huong_dan_extracted_text.txt, lines 55-61 (verbatim examples in
# the regulation, section 2.5 "References and how to cite"), and lines
# 90/100/111/121/129/136/144 (examples in section 2.6.2; the single/two/
# multiple-author forms all reappear here in in-body citation form).
MUST_MATCH = [
    "Tran (2016)",                                                          # line 57, narrative form, 1 author
    "(Tran, 2016)",                                                         # line 57, parenthetical form, 1 author (a variant of the example)
    "Zhang và Hanks (2018)",                                                # line 58, narrative, 2 authors
    "(Zhang và Hanks, 2018)",                                               # line 58, parenthetical, 2 authors
    "Tran và cộng sự (2019)",                                               # line 61, narrative, >=3 authors
    "(Tran và cộng sự, 2019)",                                              # line 61, parenthetical, >=3 authors
    "(Smith, 2010)",                                                        # the form from the book reference-list example, line 90
    "(Department of Finance and Administration, 2006)",                     # line 136: the author is an organization (contains "of")
    "Department of Finance and Administration (2006)",
    "(Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009)",            # line 55, SEVERAL citations in 1 parenthesis, ordered by publication year
]
# The matching English variants (not verbatim in the regulation, but the
# regulation allows foreign languages -- section 2.6.2 line 79) -- tied to
# the "và cộng sự" ("and colleagues") entry (line 61) about "3 or more authors",
# which doesn't have to be in Vietnamese.
MUST_MATCH += [
    "Zhang and Hanks (2018)",
    "(Zhang and Hanks, 2018)",
    "Tran et al. (2019)",
    "(Tran et al., 2019)",
    "(Tran et al, 2019)",
]

# Must NOT wrongly flag strings that AREN'T APA citations -- guards against the
# regex becoming too loose after being widened.
MUST_NOT_MATCH = [
    "Bảng 1.1 cho thấy điều gì đó khác.",       # a table reference, not a citation
    "Nghị định số 23/2015/NĐ-CP",                # a legal document, a different pattern (has its own LEGAL_DOC_PATTERN)
    "Hình 3.4 minh họa kiến trúc hệ thống.",     # a figure reference
    "Xem thêm tại địa chỉ https://example.com.",  # a URL, not a citation
]

LEGAL_DOC_MUST_MATCH = [
    "Luật số 68/2014/QH13",     # line 73
    "23/2015/NĐ-CP",            # line 76
]


def run():
    failures = []

    for s in MUST_MATCH:
        if not APA_CITATION_PATTERN.search(s):
            failures.append(f"MUST_MATCH but did NOT match: {s!r}")
        if not has_citation(s):
            failures.append(f"has_citation()==False but should be True: {s!r}")

    for s in MUST_NOT_MATCH:
        if APA_CITATION_PATTERN.search(s) or PARENTHETICAL_CITATION_PATTERN.search(s) or NARRATIVE_CITATION_PATTERN.search(s):
            failures.append(f"MUST_NOT_MATCH but was WRONGLY matched: {s!r}")

    for s in LEGAL_DOC_MUST_MATCH:
        if not LEGAL_DOC_PATTERN.search(s):
            failures.append(f"LEGAL_DOC_MUST_MATCH but did NOT match: {s!r}")

    if failures:
        print(f"FAILED: {len(failures)}/{len(MUST_MATCH) + len(MUST_NOT_MATCH) + len(LEGAL_DOC_MUST_MATCH)} cases wrong")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    else:
        total = len(MUST_MATCH) + len(MUST_NOT_MATCH) + len(LEGAL_DOC_MUST_MATCH)
        print(f"OK: {total}/{total} cases correct (MUST_MATCH={len(MUST_MATCH)}, "
              f"MUST_NOT_MATCH={len(MUST_NOT_MATCH)}, LEGAL_DOC={len(LEGAL_DOC_MUST_MATCH)})")


if __name__ == "__main__":
    run()
