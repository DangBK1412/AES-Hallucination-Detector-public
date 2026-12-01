# -*- coding: utf-8 -*-
"""1.2.0: REFLIST-FORMAT-INTERNET-01 — an entry with a DOI is a published work cited with its identifier, not an internet
source (compliance_checks_v1._ref_type). Self-authored entries + the self-authored demo essay
(tests/fixtures/demo_essay.pdf: 3 entries with a https://doi.org/ link, no web page)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker.run_context import RunContext  # noqa: E402
from tests import net_guard  # noqa: E402

ENTRIES = {   # self-authored
    "Tran, A., & Le, B. (2020). A study of reading habits. Journal of Reading Studies, 12(3), 45-60. "
    "https://doi.org/10.1234/jrs.2020.003": "journal",
    "Pham, C. (2019). Notes on indexing. Library Review, 8(1), 1-9. doi:10.5555/lr.2019.1": "journal",
    "Nguyen, D. (2021). Sentence embeddings for search. In Proceedings of the Demo Workshop (pp. 10-18). "
    "https://dx.doi.org/10.9999/demo.2021.2": "conference",
    "Do, E. (2018). A web guide to citation styles. Retrieved March 3, 2024, from https://example.org/citation-guide":
        "internet",
    "Vo, F. (2022). Campus library hours. https://library.example.edu/hours": "internet",
}


def test_types():
    for e, want in ENTRIES.items():
        assert cc._ref_type(e) == want, (e, cc._ref_type(e))


def test_demo():
    with net_guard.block_external() as att:
        src = osc.source_entries(RunContext(str(ROOT / "tests" / "fixtures" / "demo_essay.pdf")))
        doi = [e for e in src if "doi.org/" in e]
        assert len(doi) == 3 and not any(cc._ref_type(e) == "internet" for e in doi), [cc._ref_type(e) for e in doi]
        f = {x["clause_id"]: x for x in osc.qd2020_findings(str(ROOT / "tests" / "fixtures" / "demo_essay.pdf"),
                                                            ["tai_lieu_tham_khao"], src)}
    assert att == [], att
    inet = f["REFLIST-FORMAT-INTERNET-01"]
    assert inet["status"] != cc.FAIL and "tài liệu internet thiếu" not in inet["message"], inet
    assert f["REFLIST-FORMAT-JOURNAL-01"]["message"].startswith("Cả 5 mục bài báo tạp chí"), f["REFLIST-FORMAT-JOURNAL-01"]
    print(f"demo: REFLIST-FORMAT-INTERNET-01 {inet['status']} (before: không đạt, 3/3 internet entries); "
          f"journal entries 3 -> 5")


if __name__ == "__main__":
    test_types()
    test_demo()
    print("test_reflist_doi_not_internet: ALL PASS")
