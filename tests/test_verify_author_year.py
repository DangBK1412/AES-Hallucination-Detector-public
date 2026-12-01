# -*- coding: utf-8 -*-
"""3A-2: NOT_FOUND separated from HALLUCINATED, first-author / year comparison, lookup by identifier (DOI, arXiv). Every
lookup response is SIMULATED (fake functions / fake HTTP responses), self-authored documents ("Example study …"), the
Mongo cache off, under eval/net_guard.
    python eval/test_verify_author_year.py
  a. no candidate -> NOT_FOUND                       h. an organization author -> author = null
  b. best candidate partial < 60 -> NOT_FOUND        i. a DOI pointing at another paper -> HALLUCINATED
  c. title + author + year match -> VERIFIED         j. a correct DOI -> looked up by DOI, NOT searched by title
  d. both author and year wrong -> HALLUCINATED      k. an arXiv id -> looks up id_list
  e. only the author wrong -> SUSPICIOUS             l. an accented vs unaccented Vietnamese surname -> matches
  f. the year off by 1 -> not a mismatch             m. score: NOT_FOUND existence 0.3, no cap; HALLUCINATED capped at 10
  g. an n.d. entry + the right author -> no year mismatch
"""
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import citation_extractor as ce  # noqa: E402
import quality_score as qs  # noqa: E402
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


def _cit(raw):
    """An entry split by the repair-mode splitter (like the citation branch), with no in-body citing sentence."""
    with ce._repair_mode(True):
        c = ce._extract_common_fields(raw)
    c["context_sentence"] = None
    return c


def _cand(title=TITLE, authors=("Nguyen",), year=2020, source="CrossRef", doi=None):
    return {"title": title, "abstract": "", "doi": doi, "url": None, "source": source,
            "authors": list(authors), "year": year}


@contextlib.contextmanager
def _lookup(crossref=(), arxiv=(), scholar=(), doi_rec=(), arxiv_rec=()):
    """Replaces the 5 lookup functions + the link check with call-recording fakes; turns off the Mongo cache (no real cache read/write)."""
    CALLS.clear()

    def rec(name, value):
        def f(q, *a, **k):
            CALLS.append((name, q))
            return [dict(x) for x in value]
        return f
    saved = {n: getattr(verifier, n) for n in ("search_crossref", "search_arxiv", "search_google_scholar",
                                               "lookup_crossref_doi", "lookup_arxiv_id", "check_link_alive",
                                               "_get_cache_collection", "lookup_doi_csl", "fetch_page_title")}
    verifier.search_crossref = rec("search_crossref", crossref)
    verifier.search_arxiv = rec("search_arxiv", arxiv)
    verifier.search_google_scholar = rec("search_google_scholar", scholar)
    verifier.lookup_crossref_doi = rec("lookup_crossref_doi", doi_rec)
    verifier.lookup_arxiv_id = rec("lookup_arxiv_id", arxiv_rec)
    verifier.check_link_alive = lambda url: True
    verifier._get_cache_collection = lambda: None
    verifier.lookup_doi_csl = rec("lookup_doi_csl", [])          # 3B-8 batch 2: a DOI outside Crossref -> doi.org (fake)
    verifier.fetch_page_title = lambda url: None                 # 3B-8 batch 2: a web source -> the page title (fake)
    try:
        with net_guard.block_external() as att:
            yield att
        assert att == [], att
    finally:
        for n, f in saved.items():
            setattr(verifier, n, f)


def _verify(raw, **lookup):
    with _lookup(**lookup):
        return verifier.verify_citation(_cit(raw), _checker(), use_crossref=True)


RAW = f"Nguyen, A. (2020). {TITLE}. Example Journal, 4(2), 10-20."


def test_a_no_candidate():
    r = _verify(RAW)
    assert r["status"] == "NOT_FOUND" and r["best_match"] is None, r["status"]
    print("a. no candidate -> NOT_FOUND -- pass")


def test_b_low_partial():
    r = _verify(RAW, crossref=[_cand(title="Completely unrelated chemistry of rare metals")])
    assert r["status"] == "NOT_FOUND", r["status"]
    assert r["best_match"]["title"].startswith("Completely")              # the card still shows the closest candidate
    print(f"b. the best candidate matches {r['similarity']:.0%} (< 60) -> NOT_FOUND, with the closest candidate -- pass")


def test_c_all_match():
    r = _verify(RAW, crossref=[_cand()])
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    assert r["author_year_match"] == {"author": True, "year": True, "candidate_author": "Nguyen", "candidate_year": 2020}
    print("c. title + author + year match -> VERIFIED -- pass")


def test_d_author_and_year_wrong():
    r = _verify(RAW, crossref=[_cand(authors=("Smithson", "Okafor"), year=2011)])
    assert r["status"] == "HALLUCINATED", r["status"]
    assert "sai cả tác giả và năm" in r["explanation"] and "Smithson" in r["explanation"], r["explanation"]
    print("d. title matches, both author and year wrong -> HALLUCINATED -- pass")


def test_e_only_author_wrong():
    r = _verify(RAW, crossref=[_cand(authors=("Smithson",), year=2020)])
    assert r["status"] == "SUSPICIOUS", r["status"]
    assert r["author_year_match"]["author"] is False and r["author_year_match"]["year"] is True
    assert "tác giả thứ nhất" in r["explanation"] and "Smithson" in r["explanation"], r["explanation"]
    r2 = _verify(RAW, crossref=[_cand(year=2015)])
    assert r2["status"] == "SUSPICIOUS" and "năm: trích 2020, bản ghi 2015" in r2["explanation"], r2["explanation"]
    print("e. only the author off (or only the year) -> SUSPICIOUS, the reason names the mismatched field + the record's value -- pass")


def test_f_year_off_by_one():
    for y in (2019, 2021):
        r = _verify(RAW, crossref=[_cand(year=y)])
        assert r["status"] == "VERIFIED" and r["author_year_match"]["year"] is True, (y, r["status"])
    print("f. the year off by 1 (2019 / 2021 vs 2020) -> not a mismatch, VERIFIED -- pass")


def test_g_nd_year():
    # 3B-8 batch 2: an entry with a URL + «Retrieved» is now a WEB SOURCE (only the link is checked, see eval/test_3b8_dot2.py) —
    # this case checks the «n.d.» year, so it uses an entry without a URL to still go down the Crossref path
    raw = f"Nguyen, A. (n.d.). {TITLE}. Example Publisher."
    r = _verify(raw, crossref=[_cand(year=2012)])
    assert r["year"] == "n.d." and r["author_year_match"]["year"] is None, r["author_year_match"]
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    print("g. an n.d. entry + the right author -> year = null (not checked), VERIFIED -- pass")


def test_h_org_author():
    raw = f"Example Organization. (2020). {TITLE}. Example City: Example Press."
    c = _cit(raw)
    assert c["first_author"] is None
    r = _verify(raw, crossref=[_cand(authors=("Smithson",), year=2011)])
    assert r["author_year_match"]["author"] is None and r["author_year_match"]["year"] is False
    assert r["status"] == "SUSPICIOUS", r["status"]                         # only the year is off (author = null)
    for org in ("American Psychological Association. (2020). Publication manual (7th ed.).",
                "Crossref. (n.d.). REST API. Retrieved October 20, 2026, from https://example.org/",
                "Ollama. (n.d.). Example tool documentation.", "IEEE DataPort. (n.d.). How to cite references."):
        assert ce.first_author_surname(org) is None, org
    assert ce.first_author_surname("- Nguyen, A. (2020). X.") == "Nguyen"
    assert ce.first_author_surname("[3] A. Nguyen, \"X,\" 2020.") == "Nguyen"
    print("h. an organization author -> first_author = null, author = null (not compared) -- pass")


def test_i_doi_points_elsewhere():
    raw = RAW + " https://doi.org/10.5555/example.wrong"
    r = _verify(raw, doi_rec=[_cand(title="Thermal behaviour of example alloys under pressure", doi="10.5555/example.wrong")])
    assert r["status"] == "HALLUCINATED", r["status"]
    assert r["explanation"] == "DOI thuộc về công trình khác: Thermal behaviour of example alloys under pressure"
    assert [c[0] for c in CALLS] == ["lookup_crossref_doi"], CALLS
    print("i. a DOI pointing at another paper -> HALLUCINATED «DOI thuộc về công trình khác: …» -- pass")


def test_j_doi_direct():
    raw = RAW + " https://doi.org/10.5555/example.right"
    r = _verify(raw, doi_rec=[_cand(doi="10.5555/example.right")])
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    assert CALLS == [("lookup_crossref_doi", "10.5555/example.right")], CALLS    # NOT searched by title
    # A simulated Crossref /works/{doi} response at the HTTP layer: the right address, reads the right surname + year
    msg = {"message": {"title": [TITLE], "DOI": "10.5555/example.right", "URL": "https://doi.org/10.5555/example.right",
                       "author": [{"family": "Nguyễn", "given": "An"}, {"name": "Example Consortium"}],
                       "issued": {"date-parts": [[2020, 5]]}}}
    with _http({"crossref": (200, json.dumps(msg))}) as seen:
        recs = verifier.lookup_crossref_doi("10.5555/example.right")
    assert seen[0][0].endswith("/works/10.5555/example.right"), seen
    assert recs[0]["authors"] == ["Nguyễn"] and recs[0]["year"] == 2020, recs
    with _http({"crossref": (404, "Resource not found.")}):
        assert verifier.lookup_crossref_doi("10.5555/none") == []
    print("j. a correct DOI -> only looks up /works/{doi}, no title search; reads surname + year from the record -- pass")


ATOM = """<feed><entry><id>http://arxiv.org/abs/2401.01234v2</id><published>2024-01-03T00:00:00Z</published>
<title>Example study of reference
  checking in student essays</title><summary>An example abstract.</summary>
<author><name>An Nguyen</name></author><author><name>Binh Tran</name></author></entry></feed>"""


def test_k_arxiv_id():
    raw = f"Nguyen, A. (2024). {TITLE}. arXiv:2401.01234v2"
    assert ce.extract_arxiv_id(raw) == "2401.01234v2"
    assert ce.extract_arxiv_id("X. https://arxiv.org/abs/2402.03216") == "2402.03216"
    assert ce.extract_arxiv_id("Example Journal, 2021.12345 pages") is None             # the bare form needs the word "arXiv"
    r = _verify(raw, arxiv_rec=[_cand(year=2024, source="arXiv")])
    assert r["status"] == "VERIFIED" and CALLS == [("lookup_arxiv_id", "2401.01234v2")], (r["status"], CALLS)
    with _http({"arxiv": (200, ATOM)}) as seen:
        recs = verifier.lookup_arxiv_id("2401.01234v2")
    assert seen[0][1].get("id_list") == "2401.01234v2", seen
    assert recs[0]["title"] == TITLE and recs[0]["authors"] == ["Nguyen", "Tran"] and recs[0]["year"] == 2024, recs
    print("k. an arXiv id -> looks up id_list (no title search); reads surname + year from Atom -- pass")


def test_l_vietnamese_diacritics():
    r = _verify("Trần, V. (2020). " + TITLE + ".", crossref=[_cand(authors=("Tran",))])
    assert r["author_year_match"]["author"] is True and r["status"] == "VERIFIED", r["author_year_match"]
    r = _verify("Tran, V. (2020). " + TITLE + ".", crossref=[_cand(authors=("Trần",))])
    assert r["author_year_match"]["author"] is True, r["author_year_match"]
    r = _verify("Đặng, V. (2020). " + TITLE + ".", crossref=[_cand(authors=("Dang",))])
    assert r["author_year_match"]["author"] is True, r["author_year_match"]
    print("l. accented Vietnamese surnames (Trần, Đặng) vs unaccented -> match (both ways) -- pass")


def test_m_scores():
    cit = _cit(RAW)
    nf = qs.compute_quality_score(cit, {"status": "NOT_FOUND", "semantic_score": None})
    assert nf["breakdown"]["existence"]["value"] == 0.3 and nf["score"] > 10, nf
    ha = qs.compute_quality_score(cit, {"status": "HALLUCINATED", "semantic_score": None})
    assert ha["breakdown"]["existence"]["value"] == 0.0 and ha["score"] <= 10, ha
    cfg = qs.load_config()
    assert cfg.get("existence_scores", {}).get("NOT_FOUND") == 0.3
    cfg["existence_scores"]["NOT_FOUND"] = 0.5                               # adjustable in the config
    assert qs.compute_quality_score(cit, {"status": "NOT_FOUND"}, config=cfg)["breakdown"]["existence"]["value"] == 0.5
    w = {k: v["weight"] for k, v in cfg["criteria"].items()}
    assert w == {"existence": 0.35, "completeness": 0.2, "format": 0.15, "semantic": 0.3}, w
    print(f"m. NOT_FOUND existence 0.3, score {nf['score']} (no cap); HALLUCINATED existence 0, score {ha['score']} "
          "(capped at 10); weights unchanged -- pass")


def test_scholar_authors_format():
    item = {"title": TITLE, "publication_info": {
        "summary": "A Nguyen, B Tran, C Le… - Example Journal of Studies, 2020 - example.org",
        "authors": [{"name": "A Nguyen", "link": "x"}]}}
    assert verifier._scholar_authors_year(item) == (["Nguyen", "Tran", "Le"], 2020)
    assert verifier._scholar_authors_year({"publication_info": {"summary": "example.org"}}) == ([], None)
    print("Scholar: surname = the last word of each name before \" - \" in publication_info.summary (+ authors[].name); "
          "year = the last year number in the second part -- pass")


def test_scholar_recorded_real_responses():
    """3B-4 task 0b: Scholar author/year parsing on a REAL recorded RESPONSE (eval/fixtures/demo_essay_responses.json)."""
    rec = json.loads((ROOT / "tests" / "fixtures" / "demo_essay_responses.json").read_text(encoding="utf-8"))["responses"]
    by_title = {}
    for k, v in rec.items():
        if "serpapi.com" in k and v["status"] == 200:
            for it in json.loads(v["text"]).get("organic_results", []):
                by_title.setdefault(it.get("title"), it)
    assert verifier._scholar_authors_year(by_title["Artificial intelligence: a modern approach"]) == (["Norvig", "Russell"], 1995)
    assert verifier._scholar_authors_year(by_title["Artificial intelligence a modern approach"]) == (["Canny"], 2003)
    assert verifier._scholar_authors_year(by_title["Bringing PageRank to the citation analysis"]) == (["Ma", "Guan", "Zhao"], 2008)
    n = sum(1 for it in by_title.values() if verifier._scholar_authors_year(it)[1])
    print(f"Scholar (real recorded response, {len(by_title)} results): surname + year parsed correctly; {n} results have a year -- pass")


class _Resp:
    def __init__(self, status, text):
        self.status_code, self.text = status, text

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise verifier.requests.HTTPError(str(self.status_code))


@contextlib.contextmanager
def _http(responses):
    """A fake HTTP response for _request_with_backoff (no network call, no throttle wait); records (url, params)."""
    seen = []
    saved = verifier._request_with_backoff, verifier._get_cache_collection

    def fake(limiter, method, url, **kw):
        seen.append((url, kw.get("params") or {}))
        key = "arxiv" if "arxiv" in url else "crossref"
        return _Resp(*responses[key])
    verifier._request_with_backoff, verifier._get_cache_collection = fake, (lambda: None)
    try:
        with net_guard.block_external() as att:
            yield seen
        assert att == [], att
    finally:
        verifier._request_with_backoff, verifier._get_cache_collection = saved


if __name__ == "__main__":
    for t in (test_a_no_candidate, test_b_low_partial, test_c_all_match, test_d_author_and_year_wrong,
              test_e_only_author_wrong, test_f_year_off_by_one, test_g_nd_year, test_h_org_author,
              test_i_doi_points_elsewhere, test_j_doi_direct, test_k_arxiv_id, test_l_vietnamese_diacritics,
              test_m_scores, test_scholar_authors_format, test_scholar_recorded_real_responses):
        t()
    print("test_verify_author_year: all pass")
