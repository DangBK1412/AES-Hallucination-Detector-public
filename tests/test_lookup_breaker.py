# -*- coding: utf-8 -*-
"""3B-5 task 0a: STOP EARLY when a lookup source doesn't respond. Self-authored fake entries, a simulated network outage,
under net_guard.
    python eval/test_lookup_breaker.py
  a. a total network outage, 20 entries (every HTTP request raises ConnectionError, real waits) -> the job finishes within
     the time limit, 20/20 "Unverifiable", each source called at most 3 times (× the internal retry count), reason "could
     not connect to the lookup source"; run_unified records the warning "Some lookup sources did not respond: …"
  b. one source dead (CrossRef), another alive (Scholar) -> still reaches a verdict thanks to the live source; CrossRef is
     only called 3 times
  c. the CONSECUTIVE counter: fail, fail, success, fail -> not yet "unavailable"; doi.org connection error 3 times ->
     stops checking links, link_ok None (not treated as a dead link)
"""
import collections
import contextlib
import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402

import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from tests.test_verify_author_year import _cand, _checker, _cit, _lookup  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
OUTAGE_LIMIT_S = 120         # the limit for 20 entries during a total outage, with real waits (before 3B-5: several minutes, see the change log)
# 2026-11-15: was 90; the run is mostly fixed waits (arXiv backoff, rate limits) and measured 88.7 s locally and 91.7-95.0 s
# in the Docker test stage (main/1.0.0 too: 91.8 s), so 90 failed on machine speed alone


def _refs(n=20):
    return [{"raw": f"Nguyen, A. ({2000 + i}). Synthetic outage study number {i} on citation lookup. Journal of Tests, "
                    "1(1).",
             "title": f"Synthetic outage study number {i} on citation lookup", "authors": ["Nguyen, A."],
             "year": str(2000 + i), "doi": (f"10.9999/outage.{i}" if i % 2 else None), "url": None} for i in range(n)]


class _Ctx:
    md_text = "Bài giả tự soạn. " + " ".join(f"(Nguyen, {2000 + i})" for i in range(20))

    def memo(self, key, fn):
        return fn()


@contextlib.contextmanager
def _total_outage():
    """Every HTTP request via requests raises ConnectionError IMMEDIATELY (no socket opened); the Mongo cache off; Scholar treated as configured."""
    calls = collections.Counter()

    def dead(self, method, url, *a, **k):
        calls[url.split("/")[2]] += 1
        raise requests.exceptions.ConnectionError("simulated network outage")
    saved = (requests.sessions.Session.request, verifier._get_cache_collection, verifier.SERPAPI_KEY)
    requests.sessions.Session.request = dead
    verifier._get_cache_collection = lambda: None
    verifier.SERPAPI_KEY = "khoa-gia-test"
    try:
        yield calls
    finally:
        requests.sessions.Session.request, verifier._get_cache_collection, verifier.SERPAPI_KEY = saved


def test_a_total_outage_stops_early():
    with net_guard.block_external() as att, _total_outage() as calls, contextlib.redirect_stdout(io.StringIO()):
        t = time.time()
        _c, results = osc.citation_results(_Ctx(), _refs(20), use_crossref=True)
        sec = time.time() - t
    assert att == [], att
    assert len(results) == 20 and all(r["status"] == "UNVERIFIABLE" for r in results), \
        collections.Counter(r["status"] for r in results)
    assert verifier.LOOKUP_UNREACHABLE_REASON in results[-1]["explanation"], results[-1]["explanation"]
    # per source: 3 lookup-function calls × at most MAX_RETRIES HTTP requests each
    for host in ("api.crossref.org", "export.arxiv.org", "serpapi.com"):
        assert calls[host] <= 3 * verifier.MAX_RETRIES, dict(calls)
    assert calls["doi.org"] <= 3 * 2, dict(calls)
    assert sec < OUTAGE_LIMIT_S, sec
    print(f"a. total network outage, 20 entries -> {sec:.1f} seconds (limit {OUTAGE_LIMIT_S}), 20/20 Unverifiable, "
          f"HTTP calls per host {dict(calls)} -- pass")
    return sec


def test_a2_run_unified_warning():
    saved_sleep = verifier.time.sleep
    verifier.time.sleep = lambda s: None                    # only checks the warning text; the timing was measured in case a
    try:
        with net_guard.block_external() as att, _total_outage(), contextlib.redirect_stdout(io.StringIO()):
            res = run_unified(PDF, online_lookup=True)
    finally:
        verifier.time.sleep = saved_sleep
    validate(res)
    assert att == [], att
    assert all(c["status"] == "UNVERIFIABLE" for c in res["citations"]), [c["status"] for c in res["citations"]]
    msgs = [e["message"] for e in res["errors"] if e["step"] == "verify"]
    warn = [m for m in msgs if m.startswith("Một số nguồn tra cứu không trả lời: ")]
    assert len(warn) == 1 and warn[0].endswith("Các mục liên quan chưa được kiểm chứng."), msgs
    for s in ("CrossRef", "arXiv", "Google Scholar"):
        assert s in warn[0], warn[0]
    print(f"a2. run_unified during an outage -> {len(res['citations'])} entries Unverifiable, warning «{warn[0]}» -- pass")


def test_b_one_dead_one_alive():
    raw = "Nguyen, A. (2020). Example study of reference checking in student essays. Example Journal, 4(2), 10-20."
    n_cr = []

    def down(q, *a, **k):
        n_cr.append(q)
        raise verifier.LookupUnavailable("CrossRef", "ConnectionError")
    with net_guard.block_external() as att, _lookup(scholar=[_cand(source="Google Scholar")]):
        verifier.search_crossref = down
        with verifier.lookup_health_scope() as health:
            rs = [verifier.verify_citation(_cit(raw), _checker(), use_crossref=True) for _ in range(6)]
    assert att == [], att
    assert all(r["status"] == "VERIFIED" for r in rs), [r["status"] for r in rs]
    assert all("CrossRef không trả lời" in r["explanation"] for r in rs)
    assert len(n_cr) == 3, len(n_cr)                        # after 3 consecutive failures CrossRef isn't called anymore
    assert health.down_list() == ["CrossRef"] and not health.all_search_down(), health.down
    print("b. CrossRef dead, Scholar alive -> 6/6 entries VERIFIED with a note, CrossRef only called 3 times, "
          f"unavailable sources = {health.down_list()} -- pass")


def test_c_consecutive_and_doi_org():
    h = verifier.LookupHealth()
    h.failure("CrossRef"); h.failure("CrossRef (DOI)"); h.success("CrossRef"); h.failure("CrossRef")
    assert not h.is_down("CrossRef"), h.consecutive
    h.failure("CrossRef"); h.failure("CrossRef (DOI)")
    assert h.is_down("CrossRef") and h.is_down("CrossRef (DOI)")
    with net_guard.block_external() as att, _total_outage() as calls:
        saved_sleep = verifier.time.sleep
        verifier.time.sleep = lambda s: None
        try:
            with verifier.lookup_health_scope() as health:
                oks = [verifier.check_link_alive(f"https://doi.org/10.9999/x.{i}") for i in range(5)]
        finally:
            verifier.time.sleep = saved_sleep
    assert att == [], att
    assert oks == [False, False, None, None, None], oks
    assert calls["doi.org"] == 3 * 2 and health.down_list() == ["doi.org"], (dict(calls), health.down)
    print(f"c. fail-fail-success-fail -> not stopped yet; doi.org connection error 3 times -> {oks}, only {calls['doi.org']} "
          "requests -- pass")


if __name__ == "__main__":
    test_a_total_outage_stops_early()
    test_a2_run_unified_warning()
    test_b_one_dead_one_alive()
    test_c_consecutive_and_doi_org()
    print("ALL PASS")
