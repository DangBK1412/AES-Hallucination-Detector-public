# -*- coding: utf-8 -*-
"""2026-11-06 bug fix: Google Scholar puts the JOURNAL NAME where the author goes (e.g. «N Computation - Neural Comput,
2016 - …»), and the publication_info.summary parser read it as the author «Computation», year 2016. A self-authored FAKE
SerpApi response, under eval/net_guard (0 outbound connections), the Mongo cache off.
    python eval/test_scholar_venue_author.py
  a. _scholar_authors_year: author = an abbreviated / full journal name -> ([], None); a real author is kept; mixed ->
     drops the journal name, keeps the person's name and the year
  b. search_google_scholar with a fake SerpApi response: the misread candidate has authors [] and year None; an ordinary
     candidate is unchanged
  c. verify_citation with only the misread Scholar record: never compares author / year against «Computation» / 2016
  d. demo replay: the 10 statuses and S̄ 65 are unchanged; entry 9 is still HALLUCINATED, its reason no longer mentions
     «Computation» / 2016
"""
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import verifier  # noqa: E402
from checker import lookup_replay  # noqa: E402
from tests import net_guard  # noqa: E402
from tests.test_verify_3b7b import DEMO_EXPECTED, PDF, REPLAY  # noqa: E402
from tests.test_verify_author_year import _checker, _cit  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402

TITLE = "Gated recurrent memory cells for sequence learning"
RAW = "Moreau, P., & Lindqvist, A. (2011). Gated recurrent memory cells for sequence learning. Neural Computation, 5(2), 10-20."
VENUE_ITEM = {"title": TITLE, "link": "https://example.org/gated.pdf", "snippet": "Gated recurrent memory cells …",
              "publication_info": {"summary": "N Computation - Neural Comput, 2016 - example.org",
                                   "authors": [{"name": "N Computation"}]}}
NORMAL_ITEM = {"title": "Recurrent cells revisited", "link": "https://example.org/rc", "snippet": "",
               "publication_info": {"summary": "K Duval, M Prasetyo - Journal of Sequence Studies, 2019 - Example Press"}}


def _ay(summary, authors=None):
    info = {"summary": summary}
    if authors:
        info["authors"] = [{"name": a} for a in authors]
    return verifier._scholar_authors_year({"publication_info": info})


def test_a_parse():
    assert _ay("N Computation - Neural Comput, 2016 - example.org", ["N Computation"]) == ([], None)
    assert _ay("Neural Computation - Neural Computation, 2016 - example.org") == ([], None)
    assert _ay("K Duval, M Prasetyo - Journal of Sequence Studies, 2019 - Example Press") == (["Duval", "Prasetyo"], 2019)
    assert _ay("T Quellmore, D Varnish - Neural computation, 1997 - example.org") == (["Quellmore", "Varnish"], 1997)
    assert _ay("N Computation, T Quellmore - Neural Computation, 2016 - example.org") == (["Quellmore"], 2016)
    # a real person's name isn't wrongly matched: a different word count, or a short word
    assert _ay("B Nature - Nature, 2020 - example.org") == (["Nature"], 2020)
    assert _ay("J Ma - J Mach, 2018 - example.org") == (["Ma"], 2018)
    print("a. author = journal name -> dropped (the year too if no name remains); a person's name is kept -- pass")


@contextlib.contextmanager
def _fake_serpapi(items):
    """A fake requests.get returning a self-authored SerpApi response; a fake key; the Mongo cache and rate-limit waits off."""
    class R:
        status_code = 200
        text = json.dumps({"search_metadata": {"status": "Success"}, "organic_results": items})

        def raise_for_status(self):
            pass

        def json(self):
            return json.loads(self.text)
    saved = verifier.SERPAPI_KEY, verifier.requests.get, verifier._get_cache_collection, verifier._serpapi_limiter.wait
    verifier.SERPAPI_KEY = "khoa-gia"
    verifier.requests.get = lambda url, **kw: R()
    verifier._get_cache_collection = lambda: None
    verifier._serpapi_limiter.wait = lambda: None
    try:
        yield
    finally:
        (verifier.SERPAPI_KEY, verifier.requests.get, verifier._get_cache_collection,
         verifier._serpapi_limiter.wait) = saved


def test_b_search_google_scholar():
    with net_guard.block_external(), _fake_serpapi([VENUE_ITEM, NORMAL_ITEM]):
        cands = verifier.search_google_scholar(TITLE)
    assert [(c["title"], c["authors"], c["year"]) for c in cands] == [
        (TITLE, [], None), ("Recurrent cells revisited", ["Duval", "Prasetyo"], 2019)], cands
    print("b. search_google_scholar: a misread record -> authors [], year None; an ordinary record is unchanged -- pass")


def test_c_verify_citation():
    saved = {n: getattr(verifier, n) for n in ("search_crossref", "search_arxiv", "lookup_crossref_doi",
                                               "lookup_arxiv_id", "check_link_alive", "lookup_doi_csl",
                                               "fetch_page_title")}
    for n in saved:
        setattr(verifier, n, (lambda *a, **k: []) if n.startswith(("search", "lookup")) else (lambda *a, **k: None))
    try:
        with net_guard.block_external(), _fake_serpapi([VENUE_ITEM]), contextlib.redirect_stdout(io.StringIO()):
            r = verifier.verify_citation(_cit(RAW), _checker(), use_crossref=True)
    finally:
        for n, f in saved.items():
            setattr(verifier, n, f)
    text = json.dumps(r, ensure_ascii=False, default=str)
    assert "Computation\"" not in text and "2016" not in text, text[:600]
    aym = r.get("author_year_match") or {}
    assert aym.get("candidate_author") in (None, "") and aym.get("candidate_year") is None, aym
    print(f"c. verify_citation with only a misread record: never compared against «Computation» / 2016 (status {r.get('status')}) -- pass")


def test_d_demo_replay():
    verifier._get_cache_collection = lambda: None
    with net_guard.block_external(), lookup_replay.replay(str(REPLAY)), contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(PDF, online_lookup=True)
    assert [c["status"] for c in res["citations"]] == DEMO_EXPECTED and res["overview"]["citation_score"] == 65
    c9 = res["citations"][8]
    assert c9["status"] == "HALLUCINATED" and "Computation" not in c9["reason"] and "2016" not in c9["reason"], c9["reason"]
    assert c9["author_year_match"]["candidate_author"] != "Computation" and c9["author_year_match"]["candidate_year"] != 2016
    print(f"d. demo: the 10 statuses + S̄ 65 unchanged; entry 9 HALLUCINATED, record compared: "
          f"{c9['best_match']['source']} {c9['author_year_match']['candidate_author']}, "
          f"{c9['author_year_match']['candidate_year']} -- pass")


if __name__ == "__main__":
    test_a_parse()
    test_b_search_google_scholar()
    test_c_verify_citation()
    test_d_demo_replay()
    print("ALL PASS")
