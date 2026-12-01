# -*- coding: utf-8 -*-
"""3A-7 (v2) — pacing of arXiv calls (arXiv's terms: at most one request every 3 seconds, a single connection at a time).
Offline: requests.request is replaced by a fake, under tests/net_guard.
    python tests/run_all.py tests/test_v2_arxiv_pacing.py
  a. two threads calling arXiv at once: never two requests in flight together, and each starts >= min_interval after the
     previous one ENDED (the shared, process-wide _arxiv_limiter, with a lock held for the whole request)
  b. a call whose last try still gets 429 / 503 -> the NEXT call (another entry) waits: Retry-After if given, else an
     increasing wait (15, 30 s …, capped at 120 s); a successful answer resets the increase
  c. every arXiv lookup goes through _arxiv_limiter; the default endpoint is https (http only answers 301 -> two requests
     per call); a recording made with http:// still replays
"""
import contextlib
import inspect
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402

import verifier  # noqa: E402
from tests import net_guard  # noqa: E402


class _Resp:
    def __init__(self, status, headers=None):
        self.status_code, self.headers, self.text = status, headers or {}, "<feed></feed>"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@contextlib.contextmanager
def _patched(request_fn, min_interval, fake_sleep=None):
    lim = verifier._arxiv_limiter
    saved = (requests.request, lim.min_interval, lim._last_call, lim._not_before, lim.throttled_calls,
             verifier._get_cache_collection, verifier.time.sleep)
    requests.request = request_fn
    lim.min_interval, lim._last_call, lim._not_before, lim.throttled_calls = min_interval, 0.0, 0.0, 0
    verifier._get_cache_collection = lambda: None
    if fake_sleep is not None:
        verifier.time.sleep = fake_sleep
    try:
        with net_guard.block_external() as att:
            yield lim
        assert att == [], att
    finally:
        (requests.request, lim.min_interval, lim._last_call, lim._not_before, lim.throttled_calls,
         verifier._get_cache_collection, verifier.time.sleep) = saved


def test_a_one_connection_and_gap():
    spans, busy, lock = [], [0], threading.Lock()

    def req(method, url, **kw):
        with lock:
            busy[0] += 1
            assert busy[0] == 1, "two arXiv requests in flight at once"
        t0 = time.monotonic()
        time.sleep(0.15)
        spans.append((t0, time.monotonic()))
        with lock:
            busy[0] -= 1
        return _Resp(200)
    with _patched(req, min_interval=0.3):
        ts = [threading.Thread(target=verifier.search_arxiv, args=(f"Example title {i}",)) for i in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    spans.sort()
    assert len(spans) == 4, spans
    gaps = [b[0] - a[1] for a, b in zip(spans, spans[1:])]
    assert all(g >= 0.29 for g in gaps), gaps
    print(f"a. 4 threads: one request at a time, gaps after the previous END {[round(g, 2) for g in gaps]} s >= 0.3 -- pass")


def test_b_cooldown_after_throttled_call():
    sleeps = []
    seq = iter([_Resp(429, {"Retry-After": "7"})] * 3 + [_Resp(200)]
               + [_Resp(503)] * 3 + [_Resp(503)] * 3 + [_Resp(200), _Resp(503), _Resp(503), _Resp(503), _Resp(200)])
    with _patched(lambda m, u, **k: next(seq), min_interval=0.0, fake_sleep=sleeps.append) as lim:
        try:
            verifier.lookup_arxiv_id("2401.00001")
            raise AssertionError("must raise LookupUnavailable")
        except verifier.LookupUnavailable:
            pass
        assert sleeps == [7.0, 7.0], sleeps                       # between tries, as before
        verifier.search_arxiv("Example title after a 429")
        assert len(sleeps) == 3 and 6.5 <= sleeps[2] <= 7.0, sleeps  # the next call waited for Retry-After
        for expect in (15.0, 30.0):                               # no Retry-After: 15, then 30 for the next throttled call
            lim._not_before = 0.0
            del sleeps[:]
            try:
                verifier.search_arxiv("Example title throttled")
            except verifier.LookupUnavailable:
                pass
            assert sleeps == [5.0, 15.0], sleeps
            assert expect - 0.5 <= lim._not_before - time.monotonic() <= expect, (expect, lim._not_before - time.monotonic())
        lim._not_before = 0.0
        verifier.search_arxiv("Example title answered")             # a success resets the increase
        assert lim.throttled_calls == 0
        try:
            verifier.search_arxiv("Example title throttled again")
        except verifier.LookupUnavailable:
            pass
        assert 14.5 <= lim._not_before - time.monotonic() <= 15.0
    print("b. a call ending on 429 / 503 -> the next call waits Retry-After, else 15 / 30 s (reset after a success) -- pass")


def test_c_all_calls_paced_and_https():
    for fn in (verifier.search_arxiv, verifier.lookup_arxiv_id):
        assert "_arxiv_limiter" in inspect.getsource(fn), fn.__name__
    assert verifier._arxiv_limiter.exclusive and verifier.ARXIV_MIN_INTERVAL >= 3.0
    assert verifier.ARXIV_API.startswith("https://export.arxiv.org/"), verifier.ARXIV_API
    from checker import lookup_replay
    import json
    import tempfile
    key = lookup_replay._key("GET", "http://export.arxiv.org/api/query", {"id_list": "2401.00001", "max_results": 1})
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "rec.json"
        p.write_text(json.dumps({"responses": {key: {"status": 200, "text": "<feed></feed>"}}}), encoding="utf-8")
        with lookup_replay.replay(p) as misses:
            assert verifier.lookup_arxiv_id("2401.00001") == []
        assert misses == [], misses
    print("c. every arXiv lookup goes through the shared limiter (>= 3 s, exclusive); https endpoint; http recordings "
          "still replay -- pass")


if __name__ == "__main__":
    test_a_one_connection_and_gap()
    test_b_cooldown_after_throttled_call()
    test_c_all_calls_paced_and_https()
    print("ALL PASS")
