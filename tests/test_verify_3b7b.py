# -*- coding: utf-8 -*-
"""3B-7b: (1) never concludes «Hallucinated» when a same-titled record is a DIFFERENT document type; (2) may conclude
«Not found» when arXiv fails but CrossRef + Google Scholar have answered. The demo essay's recorded lookup responses
(eval/fixtures/demo_essay_responses.json) + simulated failing sources, under net_guard (0 outbound connections).
    python eval/test_verify_3b7b.py
  a. EXACTLY the user's case: Russell & Norvig (2010) «(3rd ed.)»; CrossRef returns the recorded records (including the
     Nilsson 1996 book review, journal-article), Scholar empty, arXiv unavailable -> NEEDS_VERIFICATION (not
     HALLUCINATED), reason «khác loại tài liệu (sách ↔ bài báo tạp chí)» (different document type: book ↔ journal article)
  b. demo entry 9 (Martinez, «Long short-term memory», wrong author + year, article ↔ journal-article) -> still HALLUCINATED
  c. 3 fabricated documents, arXiv unavailable, CrossRef + Scholar answer empty -> NOT_FOUND, the reason notes which
     sources were searched; with the recorded responses (arXiv failing) -> the same status as with every source
  d. like c but Scholar is also unavailable -> UNVERIFIABLE
  e. an entry with an arXiv id, arXiv unavailable -> UNVERIFIABLE
  f. no SERPAPI_KEY: arXiv fails -> UNVERIFIABLE; arXiv + CrossRef answer empty -> NOT_FOUND
  g. document-type inference + the compatibility table (book chapter, proceedings, Vietnamese book, unknown)
  h. a full demo replay: S̄ 65 (3B-8 batch 1; previously 58), the 10 entries' statuses identical to 3B-7
"""
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import verifier  # noqa: E402
from checker import lookup_replay  # noqa: E402
from tests import net_guard  # noqa: E402
from tests.test_verify_author_year import _cand, _checker, _cit, _lookup  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402

REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_responses.json"
PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
RUSSELL = "Russell, S., & Norvig, P. (2010). Artificial intelligence: A modern approach (3rd ed.). Prentice Hall."
MARTINEZ = "Martinez, P., & Okafor, L. (2008). Long short-term memory. Neural Computation, 9(8), 1735-1780."
FAKES = [
    "Quellmore, T., & Varnish, D. (2021). Recursive lattice embeddings for multilingual citation graphs. Journal of "
    "Computational Bibliometrics, 14(2), 233-251.",
    "Halvorsen-Pike, R. (2019). Adaptive tensor pruning for verifiable scholarly retrieval. Proceedings of the "
    "International Workshop on Synthetic Knowledge Systems, 88-97.",
    "Okonkwo-Lindqvist, M., Prasetyo, B., & Duval, C. (2023). A unified theory of reference hallucination in "
    "low-resource academic writing. Annals of Applied Epistemic Computing, 7(1), 1-29.",
]
VASWANI = ("Vaswani, A., Shazeer, N., Parmar, N., Uszkoreit, J., Jones, L., Gomez, A. N., Kaiser, L., & Polosukhin, I. "
           "(2017). Attention is all you need. arXiv:1706.03762")
DEMO_EXPECTED = ["VERIFIED", "VERIFIED", "NEEDS_VERIFICATION", "VERIFIED", "VERIFIED", "NEEDS_VERIFICATION", "NOT_FOUND",
                 "NEEDS_VERIFICATION", "HALLUCINATED", "HALLUCINATED"]


def _down(name):
    def f(*a, **k):
        raise verifier.LookupUnavailable(name, "ConnectionError")
    return f


@contextlib.contextmanager
def _serpapi(key):
    old = verifier.SERPAPI_KEY
    verifier.SERPAPI_KEY = key
    try:
        yield
    finally:
        verifier.SERPAPI_KEY = old


def _verify(raw, **down):
    """_lookup replaces the lookup functions with fakes; down: function name -> failing source."""
    for fn, src in down.items():
        setattr(verifier, fn, _down(src))
    with contextlib.redirect_stdout(io.StringIO()):
        return verifier.verify_citation(_cit(raw), _checker(), use_crossref=True)


def _recorded_crossref():
    verifier._get_cache_collection = lambda: None
    with net_guard.block_external(), lookup_replay.replay(str(REPLAY)):
        return verifier.search_crossref("Artificial intelligence: A modern approach")


def test_a_user_case_book_vs_review():
    cr = _recorded_crossref()
    assert any(c["title"] == "Artificial intelligence: A modern approach" and c["authors"] == ["Nilsson"]
               and c["type"] == "journal-article" for c in cr)
    with net_guard.block_external() as att, _serpapi("khoa-gia"), _lookup(crossref=cr, scholar=[]):
        r = _verify(RUSSELL, search_arxiv="arXiv")
    assert att == [], att
    assert r["status"] == "NEEDS_VERIFICATION", (r["status"], r["explanation"])
    assert "khác loại tài liệu (sách ↔ bài báo tạp chí)" in r["explanation"], r["explanation"]
    assert "bài điểm sách" in r["explanation"] and r["doc_types"] == {"cited": "book", "candidate": "article"}
    print(f"a. Russell & Norvig + the Nilsson 1996 record (journal-article), Scholar empty, arXiv failing -> {r['status']}: "
          f"«{r['explanation'][:90]}…» -- pass")


def test_b_martinez_still_hallucinated():
    rec = _cand(title="Long short-term memory", authors=("Hochreiter", "Schmidhuber"), year=1997, source="CrossRef")
    rec["type"] = "journal-article"
    with net_guard.block_external(), _serpapi("khoa-gia"), _lookup(crossref=[rec], scholar=[]):
        r = _verify(MARTINEZ, search_arxiv="arXiv")
    assert r["status"] == "HALLUCINATED" and r["doc_types"] == {"cited": "article", "candidate": "article"}, r
    # same entry, a Scholar candidate with no type (unknown) -> still HALLUCINATED
    sch = _cand(title="Long short-term memory", authors=("Hochreiter", "Schmidhuber"), year=1997, source="Google Scholar")
    with net_guard.block_external(), _serpapi("khoa-gia"), _lookup(scholar=[sch]):
        r2 = _verify(MARTINEZ)
    assert r2["status"] == "HALLUCINATED", r2["status"]
    print("b. Martinez (article ↔ journal-article; and ↔ Scholar of unknown type) -> HALLUCINATED -- pass")


def test_c_fakes_not_found_when_arxiv_down():
    with net_guard.block_external() as att, _serpapi("khoa-gia"):
        out = []
        for raw in FAKES:
            with _lookup(crossref=[], scholar=[]):
                out.append(_verify(raw, search_arxiv="arXiv"))
    assert att == []
    for r in out:
        assert r["status"] == "NOT_FOUND", (r["status"], r["explanation"])
        assert "(Đã tra: CrossRef, Google Scholar; arXiv không trả lời — không bắt buộc với mục này.)" in r["explanation"]
    # REAL recorded responses, the whole demo essay through run_unified (exactly the recorded query strings), arXiv failing ->
    # entries 6–8 get the same status as with every source (before 3B-7b: UNVERIFIABLE because arXiv failed)
    saved = (verifier.search_arxiv, verifier.lookup_arxiv_id)
    verifier.search_arxiv, verifier.lookup_arxiv_id = _down("arXiv"), _down("arXiv (mã)")
    try:
        with net_guard.block_external() as att2, lookup_replay.replay(str(REPLAY)), contextlib.redirect_stdout(io.StringIO()):
            res = run_unified(PDF, online_lookup=True)
    finally:
        verifier.search_arxiv, verifier.lookup_arxiv_id = saved
    assert att2 == [], att2
    half = [c["status"] for c in res["citations"]][5:8]
    assert half == DEMO_EXPECTED[5:8], half
    assert any(e["message"].startswith("Một số nguồn tra cứu không trả lời: arXiv") for e in res["errors"]), res["errors"]
    print(f"c. 3 fabricated documents, arXiv failing: CrossRef + Scholar empty -> 3× NOT_FOUND (noting which sources were "
          f"searched); recorded responses -> {half} = same as with every source (demo, run_unified) -- pass")


def test_d_scholar_also_down():
    with net_guard.block_external(), _serpapi("khoa-gia"), _lookup(crossref=[]):
        r = _verify(FAKES[0], search_arxiv="arXiv", search_google_scholar="Google Scholar")
    assert r["status"] == "UNVERIFIABLE", r["status"]
    print("d. arXiv + Scholar failing, CrossRef empty -> UNVERIFIABLE -- pass")


def test_e_arxiv_item_arxiv_down():
    with net_guard.block_external(), _serpapi("khoa-gia"), _lookup(crossref=[], scholar=[]):
        r = _verify(VASWANI, search_arxiv="arXiv", lookup_arxiv_id="arXiv (mã)")
    assert r["status"] == "UNVERIFIABLE", r["status"]
    print("e. an entry with an arXiv id, arXiv failing, CrossRef + Scholar empty -> UNVERIFIABLE -- pass")


def test_f_no_serpapi_key():
    with net_guard.block_external(), _serpapi(None), _lookup(crossref=[]):
        r = _verify(FAKES[0], search_arxiv="arXiv")
    assert r["status"] == "UNVERIFIABLE", r["status"]                     # no Scholar -> arXiv is required
    with net_guard.block_external(), _serpapi(None), _lookup(crossref=[], arxiv=[]):
        r2 = _verify(FAKES[0])
    assert r2["status"] == "NOT_FOUND" and "Đã tra" not in r2["explanation"], r2
    print("f. no SERPAPI_KEY: arXiv failing -> UNVERIFIABLE; CrossRef + arXiv answer empty -> NOT_FOUND -- pass")


def test_g_type_rules():
    t = verifier.cited_doc_type
    assert t(RUSSELL) == "book" and t(MARTINEZ) == "article" and t(FAKES[1]) == "proceedings"
    assert t("Smith, J. (2018). Grading rubrics. In A. Lee (Ed.), Handbook of assessment (pp. 10-25). Routledge.") == "chapter"
    assert t("Nguyễn Văn A (2019). Kiểm thử phần mềm. Hà Nội: Nxb Khoa học.") == "book"
    assert t(VASWANI) == "unknown" and t("Page, L. (1999). The PageRank citation ranking. Stanford InfoLab.") == "unknown"
    c = verifier.candidate_doc_type
    assert c({"type": "journal-article"}) == "article" and c({"type": "Book"}) == "book" and c({"type": "monograph"}) == "book"
    assert c({"type": "book-chapter"}) == "chapter" and c({"source": "arXiv"}) == "preprint" and c({}) == "unknown"
    ok = verifier.doc_types_compatible
    assert not ok("book", "article") and ok("book", "book") and ok("article", "proceedings") and ok("proceedings", "chapter")
    assert ok("unknown", "article") and ok("book", "unknown") and not ok("article", "book")
    print("g. type inference + the compatibility table -- pass")


def test_h_demo_replay_unchanged():
    with net_guard.block_external() as att, lookup_replay.replay(str(REPLAY)), contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(PDF, online_lookup=True)
    assert att == [], att
    # 3B-8 batch 1: dropping the leading «- » from raw -> the «starts with the author» format check no longer wrongly fails
    # on 6 entries (2, 3, 4, 5, 6, 8): S̄ 58 -> 65. The 10 entries' statuses do NOT change.
    assert res["overview"]["citation_score"] == 65 and [c["status"] for c in res["citations"]] == DEMO_EXPECTED
    print("h. full demo replay: S̄ 65, 10 statuses as in 3B-7 -- pass")


if __name__ == "__main__":
    test_a_user_case_book_vs_review()
    test_b_martinez_still_hallucinated()
    test_c_fakes_not_found_when_arxiv_down()
    test_d_scholar_also_down()
    test_e_arxiv_item_arxiv_down()
    test_f_no_serpapi_key()
    test_g_type_rules()
    test_h_demo_replay_unchanged()
    print("ALL PASS")
