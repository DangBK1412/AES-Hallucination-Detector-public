# -*- coding: utf-8 -*-
"""
Tests citation_inbody_check.py (round "2A-2b", task 6) on SELF-AUTHORED fixtures (eval/fixtures/seeded/): an essay with no
in-body citations at all (no_intext_citations.pdf, matching /compliance's CITE-DUTY-01 verdict "0 in-body citations" for
this same file) -> EVERY entry (legal documents included) is labeled "not cited in the essay", in_body_rate = 0; the control
base.pdf (with APA in-body citations) -> has cited entries. Also: only the body is scanned, never the reference list
(2026-11-06 fix).
2026-11-06 fix: this used to use a real essay in uploads/ (now lost, not recoverable); it now uses only self-authored fixtures.
    python test_citation_inbody_check.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdf_to_md import pdf_to_markdown  # noqa: E402
from step01_parse_sections import parse_sections, attach_full_text  # noqa: E402
from citation_extractor import parse_references_from_sections  # noqa: E402
from citation_inbody_check import annotate_in_body, reference_list_summary, NOT_CITED_LABEL  # noqa: E402
from checker import compliance_checks_v1 as cc  # noqa: E402

SEEDED = ROOT / "tests" / "fixtures" / "seeded"
NO_CITES_PDF = SEEDED / "no_intext_citations.pdf"
BASE_PDF = SEEDED / "base.pdf"


def _is_legal(c):
    return (c.get("raw") or "").startswith(("Luật ", "Nghị định "))


def _annotated(pdf):
    with tempfile.TemporaryDirectory() as d:
        tmp_md = Path(d) / "inbody.md"
        pdf_to_markdown(str(pdf), str(tmp_md))
        md = tmp_md.read_text(encoding="utf-8")
    sections = parse_sections(md)
    attach_full_text(sections)
    citations = parse_references_from_sections(sections)
    # simulated results (no real CrossRef call needed -- just the right shape for annotate_in_body to work)
    results = [{"quality_score": 90} for _ in citations]
    annotate_in_body(citations, results, md)
    return citations, results


def test_no_intext_citations_matches_cite_duty_01():
    citations, results = _annotated(NO_CITES_PDF)
    assert len(citations) == 10, len(citations)
    assert sum(1 for c in citations if _is_legal(c)) == 2      # «Luật số 68/2014/QH13», «Nghị định số 23/2015/NĐ-CP»
    # every entry (8 APA + 2 legal documents): not cited in the body. 2026-11-06 fix: the 2 legal entries used to count as
    # «cited» because the checker also scanned the reference list (the legal-document pattern matched right on that entry).
    for c, r in zip(citations, results):
        assert r["in_body_cited"] is False, (c.get("title"), r)
        assert r["in_body_label"] == NOT_CITED_LABEL, (c.get("title"), r)

    summary = reference_list_summary(results)
    assert summary["n"] == 10 and summary["n_in_body"] == 0 and summary["in_body_rate"] == 0.0, summary
    assert summary["avg_quality_score"] == 90, "the quality number is still computed normally, NOT changed by task 6"

    # cross-checked against /compliance's real CITE-DUTY-01 on this SAME file -- must reach the same "0 citations" verdict
    findings = cc.run_all(str(NO_CITES_PDF))
    presence = next(f for f in findings if f["clause_id"] == "CITE-DUTY-01" and f.get("sub") == "presence")
    assert "0 trích dẫn trong thân bài" in presence["message"], presence
    print("test_no_intext_citations_matches_cite_duty_01: pass (10/10 entries not cited, including 2 legal documents; "
          "matches CITE-DUTY-01: 0 in-body citations)")


def test_base_has_cited_entries():
    """Control: same builder, base.pdf has in-body citations -> the check has discriminating power (doesn't label everything)."""
    citations, results = _annotated(BASE_PDF)
    summary = reference_list_summary(results)
    assert summary["n"] == len(citations) > 0 and summary["n_in_body"] > 0, summary
    assert any(r["in_body_cited"] is True for r in results)
    print(f"test_base_has_cited_entries: pass ({summary['n_in_body']}/{summary['n']} entries cited in the body)")


# SELF-AUTHORED markdown text: 2 legal documents, only Law 68 is cited in the body; Decree 23 is only in the reference list
_LEGAL_MD = """# CHƯƠNG 1. CƠ SỞ PHÁP LÝ

Doanh nghiệp được thành lập theo Luật số 68/2014/QH13 về doanh nghiệp.

# TÀI LIỆU THAM KHẢO

Luật Doanh nghiệp (Luật số 68/2014/QH13) ngày 26/12/2014.

Nghị định số 23/2015/NĐ-CP của Chính phủ ngày 16/02/2015 về cấp bản sao từ sổ gốc.

# PHỤ LỤC

Bảng tổng hợp.
"""


def test_reference_list_not_scanned():
    from citation_inbody_check import body_without_references, in_body_citation_flags
    body = body_without_references(_LEGAL_MD)
    assert "Luật số 68/2014/QH13 về doanh nghiệp" in body and "CHƯƠNG 1" in body and "PHỤ LỤC" in body
    assert "TÀI LIỆU THAM KHẢO" not in body and "Nghị định số 23/2015" not in body and "ngày 26/12/2014" not in body
    cits = [{"raw": "Luật Doanh nghiệp (Luật số 68/2014/QH13) ngày 26/12/2014."},
            {"raw": "Nghị định số 23/2015/NĐ-CP của Chính phủ ngày 16/02/2015 về cấp bản sao từ sổ gốc."}]
    assert in_body_citation_flags(cits, _LEGAL_MD) == [True, False]
    # no reference-list heading -> scans the whole text (doesn't guess where to cut)
    assert body_without_references("Theo Luật số 68/2014/QH13.") == "Theo Luật số 68/2014/QH13."
    # a text with no heading at all -> kept as-is
    assert in_body_citation_flags(cits[:1], "Theo Luật số 68/2014/QH13, doanh nghiệp ...") == [True]
    print("test_reference_list_not_scanned: pass (Law 68 cited in the body -> cited; Decree 23 only in the reference "
          "list -> not cited; the part after the reference list is still scanned)")


if __name__ == "__main__":
    test_no_intext_citations_matches_cite_duty_01()
    test_base_has_cited_entries()
    test_reference_list_not_scanned()
    print("\nAll test_citation_inbody_check.py tests passed.")
