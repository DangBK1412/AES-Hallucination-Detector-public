# -*- coding: utf-8 -*-
"""3A-7 (v2) fix 4 — the arXiv circuit breaker: a limit on trial requests, recovery from a trial that never reports back,
and ONE final retry pass before «Không kiểm được». Self-authored entries («Example …»), simulated lookups, a fake clock,
under tests/net_guard.
    python tests/run_all.py tests/test_v2_breaker.py
  a. after breaker_max_trials failed trials the source stays tripped (no more trials, however long the wait); the final
     pass gives exactly one more
  b. a trial that never reports back (no success() / failure()) -> after another wait a new trial is allowed
  c. allow_final_trial() only reopens sources that answered earlier in the job; all_search_down() does not start a trial
  d. citation_results: arXiv answers, then fails long enough to trip; the entries left «Không kiểm được» are looked up again
     at the end and verified once arXiv answers; an entry whose missing source never answered is not retried
"""
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import verifier  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from tests import net_guard  # noqa: E402
from tests.test_verify_author_year import _cand, _lookup  # noqa: E402


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _tripped(clk, max_trials=3):
    h = verifier.LookupHealth(reopen_after=90, clock=clk, max_trials=max_trials)
    h.success("arXiv")
    for _ in range(3):
        h.failure("arXiv")
    return h


def test_a_trial_limit():
    clk = _Clock()
    h = _tripped(clk, max_trials=2)
    for _ in range(2):                               # 2 trials, both fail
        clk.t += 91
        assert not h.is_down("arXiv")
        h.failure("arXiv")
    clk.t += 10_000
    assert h.is_down("arXiv") and h.is_down("arXiv"), "trial budget used up -> stays tripped"
    assert h.allow_final_trial() == ["arXiv"]
    assert not h.is_down("arXiv"), "the final pass: one more trial"
    assert h.is_down("arXiv"), "only one"
    h.failure("arXiv")
    clk.t += 10_000
    assert h.is_down("arXiv")
    print("a. trial budget: after 2 failed trials the source stays tripped; the final pass allows exactly one more -- pass")


def test_b_stuck_trial():
    clk = _Clock()
    h = _tripped(clk)
    clk.t += 91
    assert not h.is_down("arXiv")                    # a trial starts ... and never reports back
    clk.t += 30
    assert h.is_down("arXiv"), "trial in flight"
    clk.t += 61
    assert not h.is_down("arXiv"), "no answer after another wait -> a new trial"
    h.success("arXiv")
    assert not h.is_down("arXiv") and h.events() == {"arXiv": (1, 1)}
    print("b. a trial that never reports back no longer blocks the source for good -- pass")


def test_c_final_trial_scope():
    clk = _Clock()
    h = verifier.LookupHealth(reopen_after=90, clock=clk)
    h.success("arXiv")
    for _ in range(3):
        h.failure("arXiv")
        h.failure("CrossRef")                        # CrossRef never answered
    assert h.allow_final_trial() == ["arXiv"]
    assert h.is_down("CrossRef") and not h.is_down("arXiv")
    h2 = _tripped(clk)
    clk.t += 91
    h2.all_search_down()
    assert "arXiv" not in h2.half_open, "all_search_down() must not start a trial"
    print("c. the final trial only for sources that answered earlier; all_search_down() starts no trial -- pass")


class _Ctx:
    md_text = "Bài mẫu tự soạn."

    def memo(self, key, fn):
        return fn()


def _ref(i):
    t = f"Example arXiv study number {i} of reference checking"
    return {"raw": f"Nguyen, A. (2020). {t}. arXiv preprint.", "title": t, "year": "2020", "doi": None, "url": None,
            "first_author": "Nguyen"}


def test_d_final_pass():
    state = {"arxiv_calls": 0}
    titles = {}

    def arxiv(q, *a, **k):
        state["arxiv_calls"] += 1
        n = state["arxiv_calls"]
        if 2 <= n <= 4 or state.get("down"):           # calls 2-4 fail (3 in a row -> tripped)
            raise verifier.LookupUnavailable("arXiv", "ReadTimeout")
        return [_cand(title=titles[q], source="arXiv")]
    refs = [_ref(i) for i in range(6)]
    for r in refs:
        titles[verifier._clean_search_query(r["title"])] = r["title"]
    with net_guard.block_external() as att, _lookup(), contextlib.redirect_stdout(io.StringIO()):
        verifier.search_arxiv = arxiv
        _c, results = osc.citation_results(_Ctx(), refs, use_crossref=True)
    assert att == [], att
    st = [r["status"] for r in results]
    assert st == ["VERIFIED"] * 6, st
    assert [bool(r.get("final_retry")) for r in results] == [False, True, True, True, True, True], results
    # the same, but arXiv never answers again: the final pass makes ONE trial, then the rest stay «Không kiểm được»
    state.update(arxiv_calls=0, down=False)

    def arxiv2(q, *a, **k):
        state["arxiv_calls"] += 1
        if state["arxiv_calls"] >= 2:
            raise verifier.LookupUnavailable("arXiv", "ReadTimeout")
        return [_cand(title=titles[q], source="arXiv")]
    with net_guard.block_external() as att, _lookup(), contextlib.redirect_stdout(io.StringIO()):
        verifier.search_arxiv = arxiv2
        _c, results = osc.citation_results(_Ctx(), refs, use_crossref=True)
    st = [r["status"] for r in results]
    assert st[0] == "VERIFIED" and st[1:] == ["UNVERIFIABLE"] * 5, st
    assert state["arxiv_calls"] == 1 + 3 + 1, state       # 1 ok, 3 failures -> tripped, 1 final trial
    print("d. final pass: entries left «Không kiểm được» by an arXiv outage are verified once arXiv answers; if it still "
          "fails, one trial only -- pass")


if __name__ == "__main__":
    test_a_trial_limit()
    test_b_stuck_trial()
    test_c_final_trial_scope()
    test_d_final_pass()
    print("ALL PASS")
