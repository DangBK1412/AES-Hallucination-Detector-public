# -*- coding: utf-8 -*-
"""1.2.0: the QĐ 2020 reference-list clauses of the rubric part count the SAME entries as the source checker.
Cause found on the self-authored demo essay (tests/fixtures/demo_essay.pdf, 10 entries): compliance_checks_v1 split the
list itself with parse_references on the raw PyMuPDF text, where the Vaswani et al. entry breaks after «Gomez, A. N.,»
and became 2 entries («… Gomez, A. N.,» + «Kaiser, L., … (2017). Attention is all you need.»): REFLIST-APA-STYLE-01
reported «11 mục: 10 APA, …, 1 không khớp khuôn nào» on a 10-entry list. one_step_check now passes the source
checker's list (references(ctx, fallback=False), the list of run_unified) through shared_reference_entries."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fitz  # noqa: E402

from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker.run_context import RunContext  # noqa: E402
from tests import net_guard  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"


def _apa(findings):
    return next(f for f in findings if f["clause_id"] == "REFLIST-APA-STYLE-01")


def test_cause_and_fix():
    with net_guard.block_external() as att:
        ctx = RunContext(str(PDF))
        src = osc.source_entries(ctx)
        assert len(src) == 10 and src[1].startswith("Vaswani") and "Polosukhin" in src[1]
        # the cause: the compliance split of the raw text cuts the Vaswani entry in two
        doc = fitz.open(str(PDF))
        own, method, _ = cc.reference_entries(doc)
        assert method == "parse_references" and len(own) == 11 and own[2].startswith("Kaiser, L.")
        with cc.shared_reference_entries(src):
            shared, method2, _ = cc.reference_entries(doc)
        assert method2 == "source_checker" and shared == src
        assert cc.reference_entries(doc)[1] == "parse_references"     # outside the block: unchanged (/compliance)
        with cc.shared_reference_entries([]):                           # an empty list has no effect
            assert cc.reference_entries(doc)[1] == "parse_references"
        doc.close()
        groups = ["tai_lieu_tham_khao", "trich_dan"]
        before = _apa(osc.qd2020_findings(str(PDF), groups))
        after = _apa(osc.qd2020_findings(str(PDF), groups, src))
    assert att == [], att
    assert before["message"].startswith("11 mục: 10 APA, 0 IEEE, 1 không khớp") and before["status"] == cc.FAIL
    assert after["message"].startswith("10 mục: 10 APA, 0 IEEE, 0 không khớp") and after["status"] == cc.PASS, after
    print(f"REFLIST-APA-STYLE-01 on the demo: before «{before['message'][:40]}…» ({before['status']}), "
          f"after «{after['message'][:40]}…» ({after['status']})")


if __name__ == "__main__":
    test_cause_and_fix()
    print("test_shared_reference_entries: ALL PASS")
