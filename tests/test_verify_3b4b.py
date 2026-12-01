# -*- coding: utf-8 -*-
"""3B-4b: 4 weaknesses exposed by running against the real API — picking a candidate by both author/year, a bot-blocking
HTTP code isn't a dead link, narrowing the relaxed match, an "et al." citing sentence. SIMULATED lookup responses,
self-authored documents, the Mongo cache off, under net_guard.
    python eval/test_verify_3b4b.py
  a. the first Crossref candidate is a book review with the wrong author, Scholar has the right one -> VERIFIED
  b. doi.org returns 418 + Crossref has a record -> VERIFIED (and a URL returning 418/403 -> not lowered, "link can't be
     checked")
  c. a fabricated title containing a whole shorter real title -> NOT_FOUND
  d. a cited title with its subtitle cut off -> still matches thanks to partial (NEEDS_VERIFICATION), the reason notes
     how it was computed
  e. a candidate with no author -> never used to conclude an author/year mismatch
  f. 404 -> a dead link (lowers VERIFIED to SUSPICIOUS)
  g. "Smith et al. (2020)" in the body -> has a context_sentence
"""
import contextlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402

import citation_extractor as ce  # noqa: E402
import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from tests.test_verify_author_year import CALLS, _cand, _checker, _cit, _lookup, _verify  # noqa: E402

AIMA = "Artificial intelligence: A modern approach"


def test_a_book_review_first_scholar_right():
    raw = f"Russell, S., & Norvig, P. (2010). {AIMA} (3rd ed.). Prentice Hall."
    r = _verify(raw, crossref=[_cand(title=AIMA, authors=("Nilsson",), year=1996)],
                scholar=[_cand(title=AIMA, authors=("Russell", "Norvig"), year=2010, source="Google Scholar")])
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    assert r["best_match"]["source"] == "Google Scholar" and r["author_year_match"]["author"] is True
    print("a. the first Crossref candidate is a book review (Nilsson 1996), Scholar has the right one -> picks the Scholar one, VERIFIED -- pass")


class _FakeResp:
    def __init__(self, code):
        self.status_code = code


@contextlib.contextmanager
def _http(code_or_exc):
    """A fake requests.head/get: returns an HTTP code, or raises an exception; records the call count."""
    calls = []
    saved = requests.head, requests.get

    def fake(url, **kw):
        calls.append(url)
        if isinstance(code_or_exc, type) and issubclass(code_or_exc, Exception):
            raise code_or_exc("simulated")
        return _FakeResp(code_or_exc)
    requests.head = requests.get = fake
    saved_sleep = verifier.time.sleep
    verifier.time.sleep = lambda s: None
    try:
        yield calls
    finally:
        requests.head, requests.get = saved
        verifier.time.sleep = saved_sleep


def test_b_418_with_crossref_record():
    for code, want in ((200, True), (418, None), (403, None), (429, None), (503, None), (405, None), (401, None),
                       (404, False), (410, False)):
        with _http(code):
            assert verifier.check_link_alive("https://example.org/x") is want, (code, want)
    with _http(requests.exceptions.Timeout):
        assert verifier.check_link_alive("https://example.org/x") is None
    with _http(requests.exceptions.ConnectionError) as calls:
        assert verifier.check_link_alive("https://example.org/x") is False and len(calls) == 2   # retried once
    raw = f"Nguyen, A. (2020). {_TITLE}. Example Journal. https://doi.org/10.5555/example.ok"
    with _lookup(doi_rec=[_cand(doi="10.5555/example.ok")]):
        verifier.check_link_alive = lambda url: (_ for _ in ()).throw(AssertionError("không được gọi doi.org"))
        r = verifier.verify_citation(_cit(raw), _checker(), use_crossref=True)
    assert r["status"] == "VERIFIED" and r["link_ok"] is True, (r["status"], r["link_ok"])
    raw2 = f"Nguyen, A. (2020). {_TITLE}. Example Journal. https://example.org/blocked"
    with _lookup(crossref=[_cand()]):
        verifier.check_link_alive = lambda url: None                       # a URL returning 418/403 -> can't be checked
        r2 = verifier.verify_citation(_cit(raw2), _checker(), use_crossref=True)
    assert r2["status"] == "VERIFIED" and r2["link_ok"] is None and r2["link_note"] == verifier.LINK_BLOCKED_NOTE, r2
    assert "trang web chặn kiểm tra tự động" in r2["explanation"]
    print("b. 401/403/405/418/429/5xx/timeout -> can't be checked (None); a DOI with a Crossref record -> the link exists, "
          "doi.org isn't called, VERIFIED; a blocked URL -> still VERIFIED with a note -- pass")


_TITLE = "Example study of reference checking in student essays"


def test_c_fabricated_title_containing_real_short_title():
    raw = "Quellmore, T. (2021). Recursive lattice embeddings for multilingual citation graphs. Example Journal, 2, 1-9."
    r = _verify(raw, crossref=[_cand(title="Lattice Embeddings", authors=("Ovchinnikov",), year=2011)])
    assert r["status"] == "NOT_FOUND", (r["status"], r["explanation"])
    assert "không nới bằng partial_ratio" in r["explanation"], r["explanation"]
    print(f"c. a fabricated title containing the whole «Lattice Embeddings» -> NOT_FOUND (token_sort {r['similarity']:.0%}, not relaxed) -- pass")


def test_d_truncated_subtitle_still_partial():
    raw = "Vaswani, A. (2017). Attention is all you need. Example Proceedings, 1-11."
    full = "Attention is all you need: transformer architectures for sequence transduction in practice"
    r = _verify(raw, crossref=[_cand(title=full, authors=("Vaswani",), year=2017)])
    assert r["status"] == "NEEDS_VERIFICATION", (r["status"], r["explanation"])
    assert "nới bằng partial_ratio" in r["explanation"], r["explanation"]
    ck = _checker()
    m = ck.fuzzy_match_title("_Statistical rethinking: A Bayesian course with examples in R and Stan_", ["Statistical Rethinking"])
    assert m.score >= 0.60 and not m.is_match, m                              # the exception: only the subtitle differs
    m2 = ck.fuzzy_match_title("Recursive lattice embeddings for multilingual citation graphs", ["Lattice Embeddings"])
    assert m2.score == m2.strict_score < 0.60, m2                             # the citation is longer because of EXTRA words -> not relaxed
    print("d. a cited title with its subtitle cut off -> relaxed via partial, NEEDS_VERIFICATION, the reason notes how it "
          "was computed; a book with a subtitle the record omits is still relaxed -- pass")


def test_e_authorless_candidate_not_used():
    raw = f"Martinez, P. (2008). {_TITLE}. Example Computation, 9(8), 1-9."
    r = _verify(raw, crossref=[_cand(title=_TITLE + ".", authors=(), year=2019)])
    assert r["author_year_match"] == {"author": None, "year": None, "candidate_author": None, "candidate_year": None}
    # 3A-7 (v2) fix 5: the only title match is a record with no author (and its year is left out of the comparison) ->
    # nothing to compare the entry's author against -> «Needs verification», no longer «Verified» on the title alone
    assert r["status"] == "NEEDS_VERIFICATION" and "không có tác giả và năm" in r["explanation"], (r["status"],
                                                                                                r["explanation"])
    r2 = _verify(raw, crossref=[_cand(title="Figure 4: " + _TITLE, authors=(), year=2019),
                               _cand(authors=("Hochreiter", "Schmidhuber"), year=1997)])
    assert r2["status"] == "HALLUCINATED" and r2["best_match"]["title"] == _TITLE, (r2["status"], r2["best_match"])
    print("e. a record with no author (an illustration) -> not used to compare author/year; with a real record where "
          "both are wrong -> HALLUCINATED per the real record -- pass")


def test_f_404_dead_link():
    raw = f"Nguyen, A. (2020). {_TITLE}. Example Journal. https://example.org/gone"
    with _lookup(crossref=[_cand()]):
        verifier.check_link_alive = lambda url: False
        r = verifier.verify_citation(_cit(raw), _checker(), use_crossref=True)
    assert r["status"] == "SUSPICIOUS" and r["link_ok"] is False and r["link_note"] is None, (r["status"], r["link_ok"])
    print("f. 404 -> a dead link, lowers VERIFIED to SUSPICIOUS -- pass")


def test_g_et_al_context_sentence():
    body = ("# Introduction\n\nEarlier work was limited. Smith et al. (2020) proposed an example checker for essays. "
            "Later systems combined rules (Tran & Le, 2021; Nguyen, 2019). Pham và cộng sự (2018) đã mở rộng ví dụ.\n\n"
            "# References\n\n")
    refs = ["- Smith, J., Lee, K., & Park, M. (2020). Example checker. Example Journal.",
            "- Nguyen, A. (2019). Example rules. Example Press.",
            "Tran, B., & Le, C. (2021). Example combination. Example Review.",
            "[4] Pham, D. (2018). Ví dụ mở rộng. Tạp chí Ví dụ."]
    text = body + "\n\n".join(refs)
    want = {0: "Smith et al. (2020) proposed", 1: "(Tran & Le, 2021; Nguyen, 2019)", 2: "(Tran & Le, 2021;",
            3: "Pham và cộng sự (2018)"}
    for i, raw in enumerate(refs):
        with ce._repair_mode(True):
            c = ce._extract_common_fields(raw)
        s = ce.find_context_sentence(text, c)
        assert s and want[i] in s, (i, raw, s)
    print("g. «Smith et al. (2020)», «(Tran & Le, 2021; Nguyen, 2019)», «Pham và cộng sự (2018)», a bulleted entry "
          "-> has a context_sentence -- pass")


if __name__ == "__main__":
    with net_guard.block_external() as att:
        for t in (test_a_book_review_first_scholar_right, test_b_418_with_crossref_record,
                  test_c_fabricated_title_containing_real_short_title, test_d_truncated_subtitle_still_partial,
                  test_e_authorless_candidate_not_used, test_f_404_dead_link, test_g_et_al_context_sentence):
            t()
    assert att == [], att
    print("test_verify_3b4b: all pass")
