# -*- coding: utf-8 -*-
"""3A-1b: reference-list parsing on a FAKE PDF (eval/reflist_repair_fixture.py — generated at run time, into a temp
folder; every entry is made up). Runs exactly the citation branch (checker/one_step_check.references -> repair mode +
restoring DOI/URL from the fitz text layer), lookup off, under eval/net_guard.
    python eval/test_reflist_repair.py
  a. an APA entry broken across to the next page, the second part has the DOI
  b. a page-broken second part containing a year number (a fake-entry trap)
  c. a DOI broken across lines right after "-"
  d. a URL broken across lines right after "-"
  e. "(n.d.)" + "Retrieved October 20, 2026" -> year "n.d."
  f. "(7th ed.)" kept in the title
  g. "… title? In Proceedings of …" -> the title stops before " In"
  h. an IEEE [n] list, one entry broken across a page
  0b-1. an essay with no reference-list section -> 0 entries, reason "no reference-list section found"
  0b-2. two APA entries glued together in one paragraph -> correctly split into 2 entries
"""
import contextlib
import io
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import net_guard  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from tests import reflist_repair_fixture as fx  # noqa: E402
from checker.run_context import RunContext  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="test_reflist_repair_"))


def _refs(pdf):
    with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
        ctx = RunContext(pdf)
        refs = osc.references(ctx, fallback=False)
    assert att == [], att
    return refs, ctx


def _check(refs, expected):
    assert len(refs) == len(expected), (len(refs), [r["raw"][:40] for r in refs])
    for r, e in zip(refs, expected):
        raw = r["raw"].lstrip("-* ").lstrip()
        if raw.startswith("["):
            raw = raw.split("]", 1)[1].lstrip()
        assert raw.startswith(e["start"]), (raw[:40], e["start"])          # each entry starts with the right author: no fake entries
        assert "Example Midterm Report" not in r["raw"], r["raw"]           # the repeated header doesn't leak into an entry
        assert r["year"] == e["year"], (e["start"], r["year"])
        assert r["title"] == e["title"], (e["start"], r["title"])
        if "doi" in e:
            assert r["doi"] == e["doi"], (e["start"], r["doi"])
        if "url" in e:
            assert r["url"] == e["url"], (e["start"], r["url"])
        if "contains" in e:
            assert e["contains"] in r["raw"], (e["start"], r["raw"])


def test_apa_cases_a_to_g():
    pdf = fx.build_apa(TMP / "apa.pdf")
    refs, ctx = _refs(pdf)
    _check(refs, fx.APA_EXPECTED)
    by = {r["raw"].lstrip("- ")[:8]: r for r in refs}
    a, b, c, d, e, f, g = (by[k] for k in ("Tran, B.", "Pham, D.", "Hoang, E", "Vo, F. (", "Example ", "Bui, G. ", "Dang, H."))
    print("a. a page-broken entry, the second part has the DOI -> joined into exactly 1 entry, DOI", a["doi"], "-- pass")
    print("b. a page-broken second part with the year 'Workshop 2019' -> joined to the previous entry, not a fake entry -- pass")
    assert c.get("doi_repaired") and c.get("url_repaired") and c["url"] == "https://doi.org/10.1007/s12345-023-00001-x"
    print("c. a DOI broken across lines after '-' ->", c["doi"], "(doi_repaired) -- pass")
    assert d.get("url_repaired") and not d.get("doi_repaired")
    print("d. a URL broken across lines after '-' ->", d["url"], "(url_repaired) -- pass")
    print("e. (n.d.) + Retrieved 2026 -> year", e["year"], "-- pass")
    print("f. title", repr(f["title"]), "-- pass")
    print("g. title", repr(g["title"]), "-- pass")
    assert sum(1 for r in refs if r.get("doi_repaired") or r.get("url_repaired")) == 2
    with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(pdf, online_lookup=False, ctx=ctx)
    validate(res)
    assert att == [] and res["overview"]["n_refs"] == len(fx.APA_EXPECTED)
    assert [c["doi"] for c in res["citations"]] == [r["doi"] for r in refs]


def test_ieee_case_h():
    refs, _ = _refs(fx.build_ieee(TMP / "ieee.pdf"))
    _check(refs, fx.IEEE_EXPECTED)
    assert [r["id"] for r in refs] == ["[1]", "[2]", "[3]", "[4]"]
    print("h. IEEE [n], entry [3] broken across a page -> 4 entries, DOI [3] =", refs[2]["doi"], "-- pass")


def test_no_reference_list_0b():
    pdf = fx.build_no_refs(TMP / "no_refs.pdf")
    refs, ctx = _refs(pdf)
    assert refs == [], [r["raw"][:60] for r in refs]
    with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(pdf, online_lookup=False, ctx=ctx)
        cn = osc.citation_numbers(pdf, use_crossref=False, ctx=ctx)
    validate(res)
    assert att == [] and res["overview"]["n_refs"] == 0 and res["citations"] == []
    assert res["errors"] == [{"step": "references", "message": osc.NO_REFERENCE_SECTION}], res["errors"]
    assert cn["n"] == 0 and cn["error"] == osc.NO_REFERENCE_SECTION, cn
    print("0b-1. no reference-list section -> 0 entries, reason:", repr(osc.NO_REFERENCE_SECTION), "-- pass")


def test_glued_entries_0b():
    from citation_extractor import parse_references
    refs = parse_references(fx.GLUED_MD, repair=True)
    starts = [r["raw"][:9] for r in refs]
    assert starts == ["Pham, D.,", "Bui, G. (", "Dang, H. ", "Hoang, I.", "Example O", "Jyoti Exa"], starts
    assert refs[2]["raw"].endswith("10-20.") and refs[3]["year"] == "2018"
    assert refs[0]["raw"].endswith("glued-one.html") and refs[0]["year"] == "2009"
    assert "knowledge age" in refs[1]["raw"] and refs[1]["year"] == "2010"
    assert refs[1]["title"] == "Example study glued two: Teacher examples in the knowledge age", refs[1]["title"]
    old = parse_references(fx.GLUED_MD)                                   # the old mode (/compliance): still glued together as before
    assert len(old) == 4 and "Bui, G." in old[0]["raw"], [r["raw"][:30] for r in old]
    print("0b-2. entries glued in one paragraph (1 author / several authors) -> correctly split into 6 entries (old mode 4), "
          "'&' co-authors not split apart -- pass")


def test_hanging_indent_bullets_3b4():
    """3B-4: a bullet on its own is no longer an entry-start marker — a continuation line that pymupdf4llm prefixed with
    "- " is joined to the previous entry (dropping the fake bullet); a real entry with a bullet + an author is still a new entry."""
    from citation_extractor import parse_references
    refs = parse_references(fx.HANGING_INDENT_MD, repair=True)
    assert [r["raw"].lstrip("- ")[:9] for r in refs] == ["Nguyen, A", "Tran, B. ", "Le, C. (2", "Pham, D. "], refs
    assert refs[1]["title"] == "Example study two about adaptive pruning for verifiable scholarly retrieval", refs[1]["title"]
    assert "- retrieval" not in refs[1]["raw"] and refs[2]["doi"] == "10.5555/example.three", refs[2]
    print("3B-4. a continuation line given a bullet (hanging indent) -> joined to the previous entry; 4 entries correct, DOI kept -- pass")


def test_scan_route_same_as_check_branch():
    """/scan (app.py) uses the same repair mode + DOI/URL restoration -> the same reference list as the /check branch."""
    from tests import test_unified_run as tu
    pdf = fx.build_apa(TMP / "apa_scan.pdf")
    refs, _ = _refs(pdf)
    old = tu.PDF
    tu.PDF = Path(pdf)
    try:
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            scan = tu._scan_route(disable_lookup=True)
    finally:
        tu.PDF = old
    assert att == [], att
    assert [x["raw"] for x in scan["results"]] == [r["raw"] for r in refs]
    assert [(x["doi"], x["url"], x["year"], x["title"]) for x in scan["results"]] == \
        [(r["doi"], r["url"], r["year"], r["title"]) for r in refs]
    print("/scan gives the same reference list (raw, DOI, URL, year, title) as the /check branch -- pass")


if __name__ == "__main__":
    try:
        test_apa_cases_a_to_g()
        test_ieee_case_h()
        test_no_reference_list_0b()
        test_glued_entries_0b()
        test_hanging_indent_bullets_3b4()
        test_scan_route_same_as_check_branch()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("test_reflist_repair: all pass")
