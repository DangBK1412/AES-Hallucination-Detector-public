# -*- coding: utf-8 -*-
"""3B-2: RunContext — extracts the PDF ONCE for a whole /check run. Uses a self-authored fixture
(eval/fixtures/golden_thesis_2026-09-24.pdf) and a fake rubric interpretation (no LLM), lookup off, under
eval/net_guard (0 outbound connections).
    python eval/test_run_context.py
"""
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pdf_to_md  # noqa: E402
from checker import content_evidence as ce  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker.run_context import RunContext  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
Q = "Báo cáo có trình bày lý do chọn đề tài không?"


def _fake_interp():
    return {"rows": [
        {"row_id": "R1", "source": "giả", "quote": "Trích dẫn và tài liệu tham khảo", "kind": ri.KIND_GROUP,
         "groups": ["trich_dan"], "questions": [], "question_search": []},
        {"row_id": "R2", "source": "giả", "quote": "Lý do chọn đề tài", "kind": ri.KIND_CONTENT, "groups": [],
         "questions": [Q], "question_search": [ce.build_spec(["reason"], Q, source="test")]}]}


@contextlib.contextmanager
def _count_pdf_to_markdown():
    calls = []
    orig = pdf_to_md.pdf_to_markdown

    def spy(*a, **k):
        calls.append(a)
        return orig(*a, **k)
    pdf_to_md.pdf_to_markdown = spy
    try:
        yield calls
    finally:
        pdf_to_md.pdf_to_markdown = orig


def test_lazy_once_same_object():
    with _count_pdf_to_markdown() as calls, net_guard.block_external() as attempts:
        ctx = RunContext(PDF)
        assert calls == []                                   # lazy: nothing extracted at creation time
        s1, s2 = ctx.sections, ctx.sections
        assert s1 is s2 and ctx.md_text is ctx.md_text       # (b) two accesses -> the SAME object
        assert len(calls) == 1
        assert ctx.text_layer() is ctx.text_layer() and ctx.doc_index() is ctx.doc_index()
    assert attempts == []
    assert {"pdf_to_markdown", "parse_sections", "text_layer", "doc_index"} <= set(ctx.seconds)
    print("test_lazy_once_same_object -- passed")


def test_run_check_converts_pdf_once():
    """(a) One run_check (with a citation group + a content row) calls pdf_to_markdown exactly once; calling
    citation_numbers again with the same ctx doesn't re-extract."""
    orig = ri.get_or_build
    ri.get_or_build = lambda *a, **k: (_fake_interp(), "test")
    try:
        with _count_pdf_to_markdown() as calls, net_guard.block_external() as attempts, contextlib.redirect_stdout(io.StringIO()):
            ctx = RunContext(PDF)
            res = osc.run_check("rubric-gia.xlsx", PDF, persist=False, use_crossref=False, ctx=ctx)
            n_after_run = len(calls)
            again = osc.citation_numbers(PDF, use_crossref=False, ctx=ctx)
        assert res["status"] == "done", res.get("status")
        assert n_after_run == 1, n_after_run
        assert len(calls) == 1 and again["n"] == res["citations"]["n"]
        assert attempts == [], attempts
        assert [r["result"]["type"] for r in res["rows"]] == ["group", "content"]
    finally:
        ri.get_or_build = orig
    print(f"test_run_check_converts_pdf_once -- passed (pdf_to_markdown {n_after_run} time(s); {res['citations']['n']} reference entries)")


if __name__ == "__main__":
    test_lazy_once_same_object()
    test_run_check_converts_pdf_once()
    print("test_run_context: all pass")
