# -*- coding: utf-8 -*-
"""3B-4d: a failure in ONE step doesn't break the whole job; a lowercase organization name at the start of an entry.
Self-authored documents / existing fixtures, simulated lookup responses, under net_guard (0 outbound connections).
    python eval/test_step_isolation.py
  a. a rubric PDF with no text layer (self-made, like a scan) -> the citation score is complete, the Content section
     reports the scan reason, errors has exactly 1 entry with step=content
  b. verify raises from the 3rd entry on -> entries 1–2 keep their result, entries 3+ are UNVERIFIABLE with a reason,
     the job still finishes; a lookup source's network error -> UNVERIFIABLE (not NOT_FOUND)
  c. a submission with no text layer / not a PDF -> the job stops with a specific reason
  Task 2. "arXiv. (n.d.)." after an entry ending in a URL -> 2 separate entries; a lowercase continuation without
  "(year)" -> still joined
"""
import contextlib
import io
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fitz  # noqa: E402

import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests.unified_schema import validate  # noqa: E402
from tests.test_verify_author_year import _cand, _checker, _cit, _lookup  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
TMP = Path(tempfile.mkdtemp(prefix="test_step_isolation_"))


def _scanned_pdf(path, text="QUY DINH TRINH BAY KHOA LUAN - BAN SCAN (TU SOAN DE TEST)"):
    """A 'scanned' PDF: builds 1 page with text, renders it to an image, inserts the image into a new page -> NO text layer."""
    src = fitz.open()
    p = src.new_page(width=595, height=842)
    for i in range(12):
        p.insert_text((60, 80 + 40 * i), f"{text} {i + 1}", fontsize=12)
    pix = p.get_pixmap(dpi=100)
    src.close()
    out = fitz.open()
    q = out.new_page(width=595, height=842)
    q.insert_image(q.rect, pixmap=pix)
    out.save(str(path))
    out.close()
    return path


def _quiet():
    return contextlib.redirect_stdout(io.StringIO())


def test_a_scanned_rubric_keeps_citations():
    rubric = _scanned_pdf(TMP / "rubric_scan.pdf")
    events = []
    with net_guard.block_external() as att, _quiet():
        res = run_unified(PDF, rubric, online_lookup=False, progress=events.append)
    validate(res)
    assert att == [], att
    assert res["overview"]["n_refs"] == 9 and res["overview"]["citation_score"] is not None, res["overview"]
    assert len(res["citations"]) == 9
    c = res["content"]
    assert c["rubric_used"] is True and c["status"] == "error" and c["rows"] == [], c
    assert "bản scan" in c["message"] and "không có lớp chữ" in c["message"], c["message"]
    assert [e["step"] for e in res["errors"]] == ["content"], res["errors"]
    assert any(e["step"] == "content" and e["phase"] == "error" for e in events)
    assert any(e["step"] == "ai_comment" and e["phase"] == "end" for e in events)        # later steps still run
    print(f"a. a scanned rubric -> citations complete ({res['overview']['n_refs']} entries, S̄ {res['overview']['citation_score']}), "
          f"Content reports: «{c['message'][:70]}…», errors = [content] -- pass")


def test_b_verify_error_mid_run():
    calls = []
    orig = verifier.verify_citation

    def flaky(c, checker, use_crossref=True):
        calls.append(c.get("raw"))
        if len(calls) >= 3:
            raise ConnectionError("connection lost partway through (simulated)")
        r = dict(c)
        r.update(status="VERIFIED", best_match=None, similarity=1.0, semantic_score=None, link_ok=None,
                 checked_url=None, explanation="giả lập: đã xác minh",
                 author_year_match={"author": None, "year": None, "candidate_author": None, "candidate_year": None})
        return r
    verifier.verify_citation = flaky
    try:
        with net_guard.block_external() as att, _quiet():
            res = run_unified(PDF, online_lookup=True)
    finally:
        verifier.verify_citation = orig
    validate(res)
    assert att == [], att
    st = [c["status"] for c in res["citations"]]
    assert st[:2] == ["VERIFIED", "VERIFIED"] and all(s == "UNVERIFIABLE" for s in st[2:]), st
    assert "Không tra cứu được mục này do lỗi giữa chừng" in res["citations"][2]["reason"]
    assert [e["step"] for e in res["errors"]] == ["verify"] and "7/9 mục không tra cứu được" in res["errors"][0]["message"]
    assert res["overview"]["citation_score"] is not None
    # A SOURCE-LEVEL network error: the lookup raises LookupUnavailable -> UNVERIFIABLE (not NOT_FOUND), naming the source
    raw = "Nguyen, A. (2020). Example study of reference checking in student essays. Example Journal, 4(2), 10-20."

    def down(q, *a, **k):
        raise verifier.LookupUnavailable("CrossRef", "ConnectionError")
    with _lookup():
        verifier.search_crossref = down
        r = verifier.verify_citation(_cit(raw), _checker(), use_crossref=True)
    assert r["status"] == "UNVERIFIABLE" and "CrossRef" in r["explanation"] and r["lookup_failed"], r
    with _lookup(scholar=[_cand(source="Google Scholar")]):                 # another source still finds it -> a normal verdict
        verifier.search_crossref = down
        r2 = verifier.verify_citation(_cit(raw), _checker(), use_crossref=True)
    assert r2["status"] == "VERIFIED" and "CrossRef không trả lời" in r2["explanation"], (r2["status"], r2["explanation"])
    print("b. failure from entry 3 -> entries 1–2 stay VERIFIED, the next 7 entries UNVERIFIABLE with a reason, the job still "
          "finishes; a CrossRef network error -> UNVERIFIABLE (not NOT_FOUND); another source finds it -> a verdict with a note -- pass")


def test_c_unreadable_submission_stops():
    scan = _scanned_pdf(TMP / "bai_scan.pdf", text="BAI NOP BAN SCAN")
    bad = TMP / "khong_phai_pdf.pdf"
    bad.write_bytes(b"day khong phai tep PDF")
    with net_guard.block_external() as att, _quiet():
        r1 = run_unified(scan, online_lookup=False)
        r2 = run_unified(bad, online_lookup=False)
    assert att == [], att
    for r in (r1, r2):
        validate(r)
        assert r["citations"] == [] and len(r["errors"]) == 1 and r["errors"][0]["step"] == "text_layer", r["errors"]
        assert r["errors"][0]["message"] and r["errors"][0]["message"] != "Lỗi khi kiểm tra."
    assert "Không mở được tệp bài nộp" in r2["errors"][0]["message"], r2["errors"]
    print(f"c. a submission with no text layer -> stops: «{r1['errors'][0]['message'][:70]}…»; not a PDF -> stops: "
          f"«{r2['errors'][0]['message'][:60]}…» -- pass")


LOWER_ORG_MD = """# REFERENCES

- Artifex Software. (n.d.). Example documentation one. Retrieved October 20, 2026, from https://example.org/docs/one

- arXiv. (n.d.). Example API user manual. Retrieved October 20, 2026, from https://example.org/api-manual

- Tran, B. (2019). Example study two about adaptive pruning for verifiable scholarly

- retrieval systems in practice, 88-97.

- Nguyen, A. (2020). Example study three. Example Journal, 1(2), 3-4.
"""


def test_lowercase_org_entry():
    from citation_extractor import parse_references
    refs = parse_references(LOWER_ORG_MD, repair=True)
    starts = [r["raw"].lstrip("- ")[:12] for r in refs]
    assert starts == ["Artifex Soft", "arXiv. (n.d.", "Tran, B. (20", "Nguyen, A. ("], starts
    assert refs[1]["year"] == "n.d." and refs[1]["title"] == "Example API user manual", refs[1]
    assert "retrieval systems in practice" in refs[2]["raw"], refs[2]["raw"]          # the counter-case: the continuation is still joined
    print("Task 2. «arXiv. (n.d.).» after an entry ending in a URL -> a separate entry; a lowercase continuation without "
          "«(year)» -> still joined -- pass")


if __name__ == "__main__":
    try:
        test_a_scanned_rubric_keeps_citations()
        test_b_verify_error_mid_run()
        test_c_unreadable_submission_stops()
        test_lowercase_org_entry()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("test_step_isolation: all pass")
