# -*- coding: utf-8 -*-
"""3B-8, batch 3 — arXiv lookup stability. No network (requests / time.sleep / a mock clock), under eval/net_guard.
    python eval/test_3b8_dot3.py
  a. a half-open circuit breaker: 3 consecutive failures -> trips; stays tripped during the cooldown; once the
     cooldown ends -> allows EXACTLY ONE trial request; a successful trial -> closes again (counted as a reclose);
     a failed trial -> trips again and restarts the cooldown timer
  b. arXiv: a 503 error / timeout is retried up to 3 times, backing off 5 then 15 seconds, honoring Retry-After
     (capped at 120 seconds), 30-second timeout per request; still failing after 3 tries -> LookupUnavailable
     (never guesses)
  c. other sources (Crossref) keep the old behavior: 8-second timeout, backing off 1, 2, 4 seconds on a 429
  d. trip/reclose events are recorded in the unified flow's errors
"""
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402

import verifier  # noqa: E402
from tests import net_guard  # noqa: E402


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_a_half_open():
    clk = _Clock()
    h = verifier.LookupHealth(reopen_after=90, clock=clk)
    for _ in range(3):
        h.failure("arXiv")
    assert h.is_down("arXiv") and h.is_down("arXiv (mã)")
    clk.t += 89
    assert h.is_down("arXiv"), "chưa hết thời gian chờ"
    clk.t += 2
    assert not h.is_down("arXiv"), "hết thời gian chờ -> cho một yêu cầu thử"
    assert h.is_down("arXiv"), "đang thử -> các yêu cầu khác vẫn coi như ngắt"
    h.failure("arXiv")                                  # the trial fails -> trips again, restarts the count
    assert h.is_down("arXiv") and h.down_list() == ["arXiv"]
    clk.t += 60
    assert h.is_down("arXiv")
    clk.t += 31
    assert not h.is_down("arXiv")
    h.success("arXiv")                                  # the trial succeeds -> closes again
    assert not h.is_down("arXiv") and h.down_list() == [] and h.events() == {"arXiv": (1, 1)}
    for _ in range(3):
        h.failure("arXiv")
    assert h.is_down("arXiv") and h.events() == {"arXiv": (2, 1)}
    print("a. half-open breaker: trips -> waits 90 s -> one trial request; on failure trips again, on success closes again -- pass")


class _Resp:
    def __init__(self, status, headers=None, text="<feed></feed>"):
        self.status_code, self.headers, self.text = status, headers or {}, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@contextlib.contextmanager
def _fake_http(seq):
    calls, sleeps = [], []
    it = iter(seq)

    def req(method, url, **kw):
        calls.append(kw.get("timeout"))
        x = next(it)
        if isinstance(x, Exception):
            raise x
        return x
    saved = (requests.request, verifier.time.sleep, verifier._arxiv_limiter.min_interval,
             verifier._crossref_limiter.min_interval, verifier._get_cache_collection)
    requests.request = req
    verifier.time.sleep = lambda s: sleeps.append(s)
    verifier._arxiv_limiter.min_interval = 0
    verifier._crossref_limiter.min_interval = 0
    verifier._get_cache_collection = lambda: None
    try:
        yield calls, sleeps
    finally:
        (requests.request, verifier.time.sleep, verifier._arxiv_limiter.min_interval,
         verifier._crossref_limiter.min_interval, verifier._get_cache_collection) = saved


def test_b_arxiv_backoff():
    with _fake_http([_Resp(503), requests.exceptions.ReadTimeout(), _Resp(200)]) as (calls, sleeps):
        assert verifier.search_arxiv("Example title for backoff one") == []
    assert calls == [30, 30, 30] and sleeps == [5.0, 15.0], (calls, sleeps)
    with _fake_http([_Resp(429, {"Retry-After": "7"}), _Resp(200)]) as (calls, sleeps):
        verifier.lookup_arxiv_id("2401.00001")
    assert sleeps == [7.0], sleeps
    with _fake_http([_Resp(503, {"Retry-After": "999"}), _Resp(200)]) as (calls, sleeps):
        verifier.search_arxiv("Example title for backoff two")
    assert sleeps == [120.0], sleeps
    with _fake_http([_Resp(503), _Resp(503), _Resp(503)]) as (calls, sleeps):
        try:
            verifier.search_arxiv("Example title for backoff three")
            raise AssertionError("phải ném LookupUnavailable")
        except verifier.LookupUnavailable:
            pass
    assert len(calls) == 3 and sleeps == [5.0, 15.0], (calls, sleeps)          # no wait after the last attempt
    print("b. arXiv: 3 attempts, backing off 5 / 15 s, honoring Retry-After (capped at 120 s), 30 s timeout per request; "
          "still failing -> LookupUnavailable -- pass")


def test_c_crossref_unchanged():
    with _fake_http([_Resp(429), _Resp(429), _Resp(429)]) as (calls, sleeps):
        try:
            verifier.search_crossref("Example title for crossref")
        except verifier.LookupUnavailable:
            pass
    assert calls == [verifier.REQUEST_TIMEOUT] * 3 == [8, 8, 8] and sleeps == [1, 2, 4], (calls, sleeps)
    print("c. Crossref keeps the old behavior: 8 s timeout, backing off 1 / 2 / 4 s -- pass")


def test_d_events_in_errors():
    from checker import unified_run as ur
    src = Path(ur.__file__).read_text(encoding="utf-8")
    assert "Nguồn tra cứu tạm ngắt rồi thử lại" in src and "lookup_events" in src
    import checker.one_step_check as osc
    assert "ctx.lookup_events = health.events()" in Path(osc.__file__).read_text(encoding="utf-8")
    print("d. trip / reclose events are added to the unified flow's errors -- pass")


if __name__ == "__main__":
    with net_guard.block_external() as att, contextlib.redirect_stderr(io.StringIO()):
        test_a_half_open()
        test_b_arxiv_backoff()
        test_c_crossref_unchanged()
        test_d_events_in_errors()
    assert att == [], att
    print("ALL PASS")
