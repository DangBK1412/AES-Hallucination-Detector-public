# -*- coding: utf-8 -*-
"""3A-7 (v2) fix 1 — entries with NO title (physics / chemistry / astrophysics style: authors, then journal, volume, page).
Self-authored strings («Example …», «Doe, J.»), every lookup SIMULATED, the Mongo cache off, under tests/net_guard.
    python tests/run_all.py tests/test_v2_no_title.py
  a. the splitter recognizes forms a–e (journal year, volume page / APS / volume (year) page / astrophysics / a chapter with
     no chapter title): title = None, journal / volume / first page / year / first author kept; an entry WITH a title
     (Nature style «Authors. Title. Journal 7, 7 (2006)», IEEE «Authors, Title, Journal, vol.») is NOT caught
  b. with a DOI: the DOI record is looked up (no title search); author + year match -> VERIFIED; a contradicted field ->
     NEEDS_VERIFICATION; no record / the source fails -> UNVERIFIABLE
  c. no DOI: a structured Crossref lookup (journal, volume, first page, year, first author); a record matching EVERY field ->
     VERIFIED; otherwise, or the source fails -> UNVERIFIABLE — never NOT_FOUND / HALLUCINATED
  d. the abbreviated-journal match («Phys. Rev. B» ↔ «Physical Review B»), the page / article-number match
  e. search_crossref_structured sends the fields as query.bibliographic / query.author / a year filter
  f. lookup off -> UNVERIFIABLE, no call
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

CHECKER = None
CALLS = []
PHYS = "A. B. Doe, C. Roe, E. F. Poe, Phys. Rev. B 2017, 96 214418."


def _checker():
    global CHECKER
    if CHECKER is None:
        with contextlib.redirect_stdout(io.StringIO()):
            CHECKER = TextSimilarityChecker()
    return CHECKER


def _cit(raw):
    with ce._repair_mode(True):
        c = ce._extract_common_fields(raw)
    c["context_sentence"] = None
    return c


def _rec(authors=("Doe", "Roe"), year=2017, volume="96", page=None, article_number="214418",
         container=("Physical Review B", "Phys. Rev. B"), title="Example magnetic order in thin layers"):
    return {"title": title, "abstract": "", "doi": "10.9999/example.96.214418", "url": None, "source": "CrossRef",
            "authors": list(authors), "year": year, "years": [year], "type": "journal-article", "volume": volume,
            "page": page, "article_number": article_number, "container": list(container)}


def _fn(name, value):
    def f(q, *a, **k):
        CALLS.append(name)
        if isinstance(value, Exception):
            raise value
        return [dict(x) for x in value]
    return f


@contextlib.contextmanager
def _lookup(**over):
    CALLS.clear()
    names = ("search_crossref", "search_arxiv", "search_google_scholar", "lookup_crossref_doi", "lookup_arxiv_id",
             "lookup_doi_csl", "search_crossref_structured", "check_link_alive", "fetch_page_title", "_get_cache_collection")
    saved = {n: getattr(verifier, n) for n in names}
    for n in names[:7]:
        setattr(verifier, n, _fn(n, over.get(n, ())))
    verifier.check_link_alive = lambda url: CALLS.append("check_link_alive") or True
    verifier.fetch_page_title = lambda url: None
    verifier._get_cache_collection = lambda: None
    try:
        with net_guard.block_external() as att:
            yield att
        assert att == [], att
    finally:
        for n, f in saved.items():
            setattr(verifier, n, f)


def _verify(raw, use_crossref=True, **over):
    with _lookup(**over):
        return verifier.verify_citation(_cit(raw), _checker(), use_crossref=use_crossref)


def test_a_splitter():
    cases = [
        (PHYS, ("Doe", "Phys. Rev. B", "96", "214418", "2017")),
        ("A. Doe, B. Roe, J. Example Phys. 2017, 24, 1 354.", ("Doe", "J. Example Phys", "24", "354", "2017")),
        ("A. B. Doe and C. Roe, Phys. Rev. Lett. 120, 123456 (2018).", ("Doe", "Phys. Rev. Lett", "120", "123456", "2018")),
        ("A. Doe, Nucl. Phys. B 360 (1991) 145.", ("Doe", "Nucl. Phys. B", "360", "145", "1991")),
        ("Doe, J., Roe, K., & Poe, M. 2004, A&A, 414, 545", ("Doe", "A&A", "414", "545", "2004")),
        ("Krempask´y, J., Smejkal,ˇ L. 2024, Example Letters, 12, L9", ("Krempasky", "Example Letters", "12", "L9", "2024")),
        ("A. Doe, B. Roe, T. Poe, J. Example Rad. 2017, 24, 1 354.", ("Doe", "J. Example Rad", "24", "354", "2017")),
        ("A. Doe, B. Roe, Phys. Rev. B 2015, 91 121417(R).", ("Doe", "Phys. Rev. B", "91", "121417", "2015")),
    ]
    for raw, (fa, journal, vol, page, year) in cases:
        c = _cit(raw)
        nt = c.get("no_title")
        assert c["title"] is None and nt, (raw, c["title"])
        assert (nt["first_author"], nt["journal"], nt["volume"], nt["first_page"], nt["year"]) == (fa, journal, vol, page,
                                                                                                    year), (raw, nt)
        assert c["first_author"] == fa and c["year"] == year
    ch = _cit("A. Doe, B. Roe, In Example Encyclopedia of Things, 1–16. Example Press, 2014, "
              "URL https://example.org/doi/10.9999/0471.w1.pub2.")
    assert ch["title"] is None and ch["no_title"]["kind"] == "chapter" and ch["no_title"]["year"] == "2014", ch
    assert ch["doi"] == "10.9999/0471.w1.pub2", ch["doi"]
    # entries WITH a title are not caught
    for raw in ("Doe, J. A. & Roe, C. Example study of odour coding. Example Neurosci 7, 7 (2006).",
                "Doe, J. Categorical perception. Example Reviews 1, 69–78 (2010).",
                "Doe, J. & Roe, K. The Consolidation and Transformation of Memory. Neuron 88, 20–32 (2015).",
                "A. Doe, Example balancing in kinetic systems, Archive for Example Mechanics, vol.49, no. 3, 1972, pp 187–194.",
                "A. Doe, B. Roe, Example spin texture in thin films, 2025, URL https://arxiv.org/abs/2501.00001.",
                "Doe, J. (2020). Example title. Example Journal, 3, 1-2.",
                "A. Doe, “Example quoted title,” Phys. Rev. B 2017, 96 214418."):
        c = _cit(raw)
        assert not c.get("no_title") and c["title"], (raw, c)
    print("a. no-title forms a–e recognized (title None, fields kept); entries with a title not caught -- pass")


def test_b_doi():
    raw = "A. B. Doe, C. Roe, Phys. Rev. B 2017, 96 214418. doi:10.9999/example.96.214418"
    r = _verify(raw, lookup_crossref_doi=[_rec()])
    assert r["status"] == "VERIFIED" and "không có tiêu đề" in r["explanation"], (r["status"], r["explanation"])
    assert CALLS == ["lookup_crossref_doi"], CALLS
    assert r["author_year_match"]["author"] is True and r["author_year_match"]["year"] is True
    # a contradicted field: another first author / another volume
    for rec in (_rec(authors=("Smith",)), _rec(volume="95")):
        r = _verify(raw, lookup_crossref_doi=[rec])
        assert r["status"] == "NEEDS_VERIFICATION", (r["status"], r["explanation"])
    # not on Crossref -> doi.org; nothing anywhere -> UNVERIFIABLE (not NOT_FOUND)
    r = _verify(raw, lookup_crossref_doi=[], lookup_doi_csl=[])
    assert r["status"] == "UNVERIFIABLE" and CALLS == ["lookup_crossref_doi", "lookup_doi_csl"], (r["status"], CALLS)
    r = _verify(raw, lookup_crossref_doi=verifier.LookupUnavailable("CrossRef (DOI)", "Timeout"))
    assert r["status"] == "UNVERIFIABLE" and r["lookup_failed"] and "lỗi mạng" in r["explanation"], r["explanation"]
    # the untitled chapter with a DOI in its URL
    ch = ("A. Doe, B. Roe, In Example Encyclopedia of Things, 1–16. Example Press, 2014, "
          "URL https://example.org/doi/10.9999/0471.w1.pub2.")
    r = _verify(ch, lookup_crossref_doi=[_rec(year=2014, volume=None, article_number=None, container=())])
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    print("b. no title + DOI: record author/year match -> VERIFIED; contradicted -> NEEDS_VERIFICATION; none / error -> "
          "UNVERIFIABLE -- pass")


def test_c_structured():
    r = _verify(PHYS, search_crossref_structured=[_rec(article_number="214419"), _rec()])
    assert r["status"] == "VERIFIED" and CALLS == ["search_crossref_structured"], (r["status"], CALLS)
    for recs in ([_rec(article_number="214419")], [_rec(year=2012)], [_rec(container=("Physical Review Letters",))],
                 [_rec(authors=("Smith",))], []):
        r = _verify(PHYS, search_crossref_structured=recs)
        assert r["status"] == "UNVERIFIABLE" and "không có tiêu đề" in r["explanation"], (recs, r["status"])
        assert "search_crossref" not in CALLS and "search_arxiv" not in CALLS, CALLS
    r = _verify(PHYS, search_crossref_structured=verifier.LookupUnavailable("CrossRef", "Timeout"))
    assert r["status"] == "UNVERIFIABLE" and "lỗi mạng" in r["explanation"], r["explanation"]
    print("c. no title, no DOI: structured lookup, every field matches -> VERIFIED; otherwise / error -> UNVERIFIABLE -- pass")


def test_d_field_match():
    jm = verifier.journal_matches
    assert jm("Phys. Rev. B", ["Physical Review B"]) and jm("Surf. Interface Anal", ["Surface and Interface Analysis"])
    assert jm("J. Example Rad", ["Journal of Example Radiation"]) and jm("A&A", ["A&A", "Astronomy & Astrophysics"])
    assert jm("The Example Physical Journal B: Condensed Matter", ["The Example Physical Journal B"])
    assert not jm("Phys. Rev. B", ["Physical Review Letters"]) and not jm("Example Letters", ["Other Journal"])
    assert verifier._page_matches("2", {"page": "2-11"}) and verifier._page_matches("036702", {"article_number": "36702"})
    assert not verifier._page_matches("3", {"page": "2-11"})
    print("d. abbreviated journal names and first page / article number compared -- pass")


def test_e_structured_request():
    sent = []

    class _Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"items": [{"title": ["Example magnetic order"], "volume": "96", "article-number": "214418",
                                            "container-title": ["Physical Review B"], "author": [{"family": "Doe"}],
                                            "issued": {"date-parts": [[2017]]}, "DOI": "10.9999/x"}]}}
    saved = (verifier._request_with_backoff, verifier._get_cache_collection)
    verifier._request_with_backoff = lambda lim, m, url, **k: sent.append(k["params"]) or _Resp()
    verifier._get_cache_collection = lambda: None
    try:
        out = verifier.search_crossref_structured(_cit(PHYS)["no_title"])
    finally:
        verifier._request_with_backoff, verifier._get_cache_collection = saved
    p = sent[0]
    assert p["query.bibliographic"] == "Phys. Rev. B 96 214418 2017" and p["query.author"] == "Doe Roe", p
    assert p["filter"] == "from-pub-date:2016,until-pub-date:2018", p
    assert out[0]["volume"] == "96" and out[0]["article_number"] == "214418" and out[0]["container"] == ["Physical Review B"]
    print("e. structured request: query.bibliographic / query.author / year filter; volume, article number, journal kept -- pass")


def test_f_offline():
    r = _verify(PHYS, use_crossref=False, search_crossref_structured=[_rec()])
    assert r["status"] == "UNVERIFIABLE" and CALLS == [], (r["status"], CALLS)
    print("f. lookup off -> UNVERIFIABLE, no call -- pass")


if __name__ == "__main__":
    test_a_splitter()
    test_b_doi()
    test_c_structured()
    test_d_field_match()
    test_e_structured_request()
    test_f_offline()
    print("ALL PASS")
