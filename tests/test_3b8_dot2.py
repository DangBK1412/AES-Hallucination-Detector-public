# -*- coding: utf-8 -*-
"""3B-8, batch 2 — a regression test for source verification (verifier.py). Every lookup response is SIMULATED,
self-authored strings ("Example …"), the Mongo cache off, under eval/net_guard.
    python eval/test_3b8_dot2.py
  l. a DOI record's title appears VERBATIM inside the raw citation string (the title was split wrong) -> NOT
     "Hallucinated"; a DOI that's genuinely for a different paper -> still "Hallucinated"; a short record title
     (< 20 characters) is never used to rescue a match
  k. DOI 10.48550/arXiv.<id> -> looks up arXiv by id, never calls the Crossref DOI endpoint; a DataCite DOI (Zenodo
     10.5281) -> doi.org; a DOI not on Crossref -> tries doi.org
  e. a web/product source -> doesn't search Crossref/arXiv; a live link + a matching page title -> VERIFIED; title
     doesn't match -> NEEDS_VERIFICATION; the link can't be checked -> UNVERIFIABLE; a dead link -> SUSPICIOUS;
     doc_types.cited = "web"
  d. the year matches ±1 against ANY of the record's date fields (print 2021, online 2019 — cited as 2019 -> matches)
  f. low semantic score -> never lowers to SUSPICIOUS; keeps semantic_score; a note is added
  j. an entry with no title («Author, X. 2004, A&A, 414, 545») -> UNVERIFIABLE, no lookup performed
"""
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import citation_extractor as ce  # noqa: E402
import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from text_similarity import TextSimilarityChecker  # noqa: E402

TITLE = "Example study of reference checking in student essays"
CHECKER = None
CALLS = []


def _checker():
    global CHECKER
    if CHECKER is None:
        with contextlib.redirect_stdout(io.StringIO()):
            CHECKER = TextSimilarityChecker()
    return CHECKER


def _cit(raw, context=None):
    with ce._repair_mode(True):
        c = ce._extract_common_fields(raw)
    c["context_sentence"] = context
    return c


def _cand(title=TITLE, authors=("Nguyen",), year=2020, source="CrossRef", doi=None, years=None, abstract=""):
    d = {"title": title, "abstract": abstract, "doi": doi, "url": None, "source": source, "authors": list(authors),
         "year": year}
    if years is not None:
        d["years"] = list(years)
    return d


@contextlib.contextmanager
def _lookup(crossref=(), arxiv=(), doi_rec=(), arxiv_rec=(), doi_csl=(), link=True, page_title=None):
    CALLS.clear()

    def rec(name, value):
        def f(q, *a, **k):
            CALLS.append((name, q))
            return [dict(x) for x in value]
        return f
    names = ("search_crossref", "search_arxiv", "search_google_scholar", "lookup_crossref_doi", "lookup_arxiv_id",
             "lookup_doi_csl", "check_link_alive", "fetch_page_title", "_get_cache_collection")
    saved = {n: getattr(verifier, n) for n in names}
    verifier.search_crossref = rec("search_crossref", crossref)
    verifier.search_arxiv = rec("search_arxiv", arxiv)
    verifier.search_google_scholar = rec("search_google_scholar", ())
    verifier.lookup_crossref_doi = rec("lookup_crossref_doi", doi_rec)
    verifier.lookup_arxiv_id = rec("lookup_arxiv_id", arxiv_rec)
    verifier.lookup_doi_csl = rec("lookup_doi_csl", doi_csl)

    def _link(url):
        CALLS.append(("check_link_alive", url))
        return link
    verifier.check_link_alive = _link

    def _page(url):
        CALLS.append(("fetch_page_title", url))
        return page_title
    verifier.fetch_page_title = _page
    verifier._get_cache_collection = lambda: None
    try:
        with net_guard.block_external() as att:
            yield att
        assert att == [], att
    finally:
        for n, f in saved.items():
            setattr(verifier, n, f)


def _verify(raw, context=None, **lookup):
    with _lookup(**lookup):
        return verifier.verify_citation(_cit(raw, context), _checker(), use_crossref=True)


def test_l_doi_title_in_raw():
    # the title was split wrong (stuck to a formula/appendix fragment), but the DOI record's title appears verbatim in the entry -> not "Hallucinated"
    raw = ("38. Doe J, Roe K. Win odds: an example adaptation of the win ratio to include ties. Example Statistics. "
           "2021;40:3367. doi:10.9999/example.8967 V(Y) = (1 - p) {s2 + m2} + p {0 + k2} - E(Y)")
    rec = _cand(title="Win odds: An example adaptation of the win ratio to include ties", authors=("Doe",), year=2021,
                doi="10.9999/example.8967")
    c = _cit(raw)
    c["title"] = "V(Y) = (1 - p) {s2 + m2} + p {0 + k2} - E(Y)"          # simulates a wrongly-split title
    with _lookup(doi_rec=[rec]):
        r = verifier.verify_citation(c, _checker(), use_crossref=True)
    assert r["status"] != "HALLUCINATED" and r["status"] == "VERIFIED", (r["status"], r["explanation"])
    assert "title_note" in r and r["title"] == rec["title"], r.get("title_note")
    # a DOI that's genuinely for a different paper (its record's title is NOT in the entry) -> still "Hallucinated"
    r = _verify(f"Nguyen, A. (2020). {TITLE}. Example Journal, 4(2), 10-20. https://doi.org/10.9999/other.1",
                doi_rec=[_cand(title="A completely different example paper about soil chemistry", doi="10.9999/other.1")])
    assert r["status"] == "HALLUCINATED" and "DOI thuộc về công trình khác" in r["explanation"], r["status"]
    # a short record title found in the entry (easy to match by coincidence) -> never used to rescue a match
    assert verifier.record_title_in_raw("Deep learning", "Doe, J. (2001). Forests. Machine learning, deep learning.") \
        is False
    print("l. the DOI record's title is in the entry -> not «Hallucinated» (uses the record's title); a DOI for another paper "
          "-> still «Hallucinated»; a short title doesn't rescue -- pass")


def test_k_datacite_and_arxiv_doi():
    raw = f"Nguyen A. {TITLE}. arXiv. June 2025. doi:10.48550/arxiv.2506.22610"
    r = _verify(raw, arxiv_rec=[_cand(source="arXiv", year=2025)])
    assert ("lookup_arxiv_id", "2506.22610") in CALLS and not any(n == "lookup_crossref_doi" for n, _ in CALLS), CALLS
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    raw = f"Nguyen, A. (2024). {TITLE}. In Proceedings of the Example Conference (pp. 1-9). https://doi.org/10.5281/zenodo.1234"
    r = _verify(raw, doi_csl=[_cand(source="doi.org", year=2024, doi="10.5281/zenodo.1234")])
    assert ("lookup_doi_csl", "10.5281/zenodo.1234") in CALLS and not any(n == "lookup_crossref_doi" for n, _ in CALLS)
    assert r["status"] == "VERIFIED" and r["best_match"]["source"] == "doi.org", (r["status"], r["best_match"])
    raw = f"Nguyen, A. (2020). {TITLE}. Example Journal, 4(2), 10-20. https://doi.org/10.9999/notcrossref.5"
    r = _verify(raw, doi_rec=[], doi_csl=[_cand(source="doi.org", doi="10.9999/notcrossref.5")])
    assert [n for n, _ in CALLS][:2] == ["lookup_crossref_doi", "lookup_doi_csl"], CALLS
    assert r["status"] == "VERIFIED", r["status"]
    print("k. an arXiv DOI -> looks up arXiv by id; a Zenodo DOI -> doi.org; a DOI not on Crossref -> doi.org -- pass")


def test_e_web_source():
    raw = ("Example Corp. (n.d.). Widget studio documentation. Retrieved October 20, 2026, from "
           "https://example.org/widget-studio")
    r = _verify(raw, page_title="Widget studio documentation — Example Corp")
    assert r["status"] == "VERIFIED" and r["doc_types"]["cited"] == "web", (r["status"], r["explanation"])
    assert not any(n in ("search_crossref", "search_arxiv") for n, _ in CALLS), CALLS
    r = _verify(raw, page_title="Pricing plans for teams")
    assert r["status"] == "NEEDS_VERIFICATION", r["status"]
    r = _verify(raw, link=None)
    assert r["status"] == "UNVERIFIABLE", r["status"]
    r = _verify(raw, link=False)
    assert r["status"] == "SUSPICIOUS" and "không mở được" in r["explanation"], r["status"]
    r = _verify("Anysphere. Cursor: The AI code editor. https://cursor.example , 2025. Accessed: 2026-07-20.",
                page_title="Cursor - The AI code editor")
    assert r["status"] == "VERIFIED" and r["doc_types"]["cited"] == "web", (r["status"], r["explanation"])
    # a normal journal-article entry with a URL but no web-source signal -> still searches Crossref
    r = _verify(f"Nguyen, A. (2020). {TITLE}. Example Journal, 4(2), 10-20. https://example.org/paper",
                crossref=[_cand()])
    assert any(n == "search_crossref" for n, _ in CALLS) and r["status"] == "VERIFIED", (CALLS, r["status"])
    print("e. web source: no Crossref lookup; live link + matching title -> V; not matching -> NV; can't check -> UNV; "
          "dead link -> S; doc_types web -- pass")


def test_d_any_date_field():
    raw = f"Nguyen, A. (2019). {TITLE}. Example Journal, 4(2), 10-20."
    r = _verify(raw, crossref=[_cand(year=2021, years=[2019, 2021])])
    assert r["author_year_match"]["year"] is True and r["status"] == "VERIFIED", (r["author_year_match"], r["status"])
    r = _verify(raw, crossref=[_cand(year=2023, years=[2023])])
    assert r["author_year_match"]["year"] is False and r["status"] == "SUSPICIOUS", (r["author_year_match"], r["status"])
    it = {"title": [TITLE], "author": [{"family": "Nguyen"}], "issued": {"date-parts": [[2021]]},
          "published-print": {"date-parts": [[2021, 3]]}, "published-online": {"date-parts": [[2019, 6]]}}
    assert verifier._crossref_item_to_candidate(it)["years"] == [2019, 2021]
    print("d. the year matches ±1 against any of the record's date fields -- pass")


def test_f_semantic_note_only():
    cand = _cand(abstract="Rice yields in the delta doubled after drought resistant seed varieties were adopted.")
    r = _verify(f"Nguyen, A. (2020). {TITLE}. Example Journal, 4(2), 10-20.",
                context="Nguyen (2020) studied how lecturers verify references in student essays.", crossref=[cand])
    assert r["status"] == "VERIFIED" and r["semantic_score"] is not None and r["semantic_score"] < 0.55, \
        (r["status"], r["semantic_score"])
    assert r.get("semantic_low") is True and "chưa sát nội dung" in r["explanation"]
    print("f. low semantic score -> VERIFIED + a note, semantic_score kept for scoring -- pass")


def test_j_no_title():
    # 3A-7 fix 1: with a first page these now get a STRUCTURED Crossref lookup (tests/test_v2_no_title.py); with no record
    # matching every field they stay UNVERIFIABLE, never NOT_FOUND. Without a page (the third) -> no lookup at all, as before.
    saved = verifier.search_crossref_structured
    try:
        verifier.search_crossref_structured = lambda f: CALLS.append(("search_crossref_structured", f["journal"])) or []
        for raw in ("Doe, J., Roe, K., Poe, M., et al. 2020, A&A, 638, A101", "Doe, J. & Roe, K. 2020, ApJ, 893, 90"):
            r = _verify(raw, crossref=[_cand()])
            assert r["status"] == "UNVERIFIABLE" and "không có tiêu đề" in r["explanation"], (raw, r["status"])
            assert [n for n, _q in CALLS] == ["search_crossref_structured"], CALLS
    finally:
        verifier.search_crossref_structured = saved
    for raw in ("Doe, J., Roe, K., & Poe, M. 2017, Advances in example systems, 30",):
        r = _verify(raw, crossref=[_cand()])
        assert r["status"] == "UNVERIFIABLE" and "không có tiêu đề" in r["explanation"], (raw, r["status"])
        assert CALLS == [], CALLS
    r = _verify("Doe, J. R. 1973, Example Analysis for Applications (New York: Example Press)", crossref=[])
    assert r["status"] != "UNVERIFIABLE" or "không có tiêu đề" not in r["explanation"]
    print("j. an entry with no title -> UNVERIFIABLE (structured lookup only with a first page); a book with a title is still looked up -- pass")


def test_m_c01_findings():
    """3 bugs in the new code found while measuring C01 (not in dev — see the change log): a link broken in several
    places; a DataCite author's full name inside «family»; a newer edition (a DOI record with no human author) losing
    to the older edition."""
    c = [{"raw": "Example Org. (n.d.). How to cite. Retrieved October 20, 2026, from "
                 "https://example-docs.org/files/Citation%20Guide. pdf",
          "url": "https://example-docs.org/files/Citation%20Guide"}]
    ce.repair_link_hyphens(c, "from https://example-\ndocs.org/files/Citation%20Guide.\npdf\nNext. (2020).")
    assert c[0]["url"] == "https://example-docs.org/files/Citation%20Guide.pdf", c
    assert verifier._csl_surnames([{"family": "Ann Doe"}, {"literal": "Bo Roe"}, {"family": "Poe", "given": "Mai Thi"}]) \
        == ["Doe", "Roe", "Poe"]
    raw = ("Example Association. (2020). Example manual of the Example Association (7th ed.). "
           "https://doi.org/10.9999/manual.7")
    new = _cand(title="Example manual of the Example Association (7th ed.)", authors=(), year=2020, doi="10.9999/manual.7")
    old = _cand(title="Example manual of the Example Association", authors=("Smith",), year=1996)
    r = _verify(raw, doi_rec=[new], crossref=[old])
    assert r["status"] == "VERIFIED" and r["best_match"]["title"] == new["title"], (r["status"], r["explanation"])
    # a regression seen in dev (batch 2): a record with NO author, same title, a DIFFERENT year (a 2007 book chapter) must not produce a "year mismatch"
    raw = "Doe J. and Roe K. (2000) Example economics of identity, _Example Journal of Economics_ , 115, 3, 715–753."
    chap = _cand(title="Example economics of identity", authors=(), year=2007)
    chap["years"] = [2007, 2021]
    r = _verify(raw, crossref=[chap])
    assert r["status"] == "VERIFIED" and r["author_year_match"]["year"] is None, (r["status"], r["explanation"])
    # DataCite merges the name: family «Ann Doe» + given «B. Roe» -> still recognizes surname «Doe»
    assert "Doe" in verifier._csl_surnames([{"family": "Ann Doe", "given": "B. Roe"}])
    print("m. a link broken in several places can be rejoined; DataCite surname taken from the last word; the edition matching the year (no author) wins over the older edition -- pass")


if __name__ == "__main__":
    test_m_c01_findings()
    test_l_doi_title_in_raw()
    test_k_datacite_and_arxiv_doi()
    test_e_web_source()
    test_d_any_date_field()
    test_f_semantic_note_only()
    test_j_no_title()
    print("ALL PASS")
