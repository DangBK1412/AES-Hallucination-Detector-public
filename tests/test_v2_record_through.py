# -*- coding: utf-8 -*-
"""3A-7 (v2) evaluation harness checker/lookup_replay.record_through — shared lookup evidence for two versions.
Offline: the «network» is a fake `send`, under tests/net_guard.
    python tests/run_all.py tests/test_v2_record_through.py
  a. keys: api_key / mailto dropped; http:// and https://export.arxiv.org share one key; the doi.org CSL Accept header is
     part of the key, a plain link check of the same URL is not
  b. "record": every request goes to the (fake) network, responses AND errors (429, timeout) are stored, error = true
  c. "replay": stored -> served, no network; missing -> network once, stored; a stored error -> network once more, then
     served from the file for the rest of the run; a stored timeout that fails again raises the same exception type
  d. the demo essay: recorded through the fake network once, then replayed twice -> identical citations (status, reason,
     best match, score) in both runs and the same S̄ as the normal demo replay; no network call during the replays
  e. real calls are paced per host (arXiv gap measured after the previous call ENDED), one at a time
  f. the contact email is never stored: an echoed User-Agent, URL-encoded copies, headers, the final URL, any mailto:
"""
import contextlib
import io
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402

from checker import lookup_replay as lr  # noqa: E402
from tests import net_guard  # noqa: E402


class _R:
    def __init__(self, status, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}


class _FakeNet:
    def __init__(self, script=None, default=(200, "ok")):
        self.calls, self.script, self.default = [], dict(script or {}), default

    def __call__(self, method, url, **kw):
        self.calls.append((method, url))
        out = self.script.get(url, self.default)
        if isinstance(out, list):
            out = out.pop(0) if len(out) > 1 else out[0]
        if isinstance(out, Exception):
            raise out
        return _R(*out)


def test_a_keys():
    k1 = lr.norm_key("GET", "http://export.arxiv.org/api/query", {"search_query": "ti:x", "max_results": 8})
    k2 = lr.norm_key("GET", "https://export.arxiv.org/api/query", {"max_results": "8", "search_query": "ti:x"})
    assert k1 == k2, (k1, k2)
    assert lr.norm_key("GET", "https://api.crossref.org/works", {"query.bibliographic": "x", "mailto": "a@b.c"}) == \
        lr.norm_key("GET", "https://api.crossref.org/works", {"query.bibliographic": "x"})
    csl = lr.norm_key("GET", "https://doi.org/10.9999/x", None, {"Accept": "application/vnd.citationstyles.csl+json"})
    link = lr.norm_key("GET", "https://doi.org/10.9999/x", None, {"User-Agent": "x"})
    assert csl != link and "csl" in csl and "accept" not in link
    print("a. keys: secrets dropped, arXiv http == https, the CSL Accept header kept -- pass")


def test_b_record_stores_errors():
    answers = [(429, "slow down", {"Retry-After": "7"}), (200, "<feed/>")]       # one queue for http:// and https://
    net = _FakeNet({"http://export.arxiv.org/api/query": answers, "https://export.arxiv.org/api/query": answers,
                    "https://api.crossref.org/works": requests.exceptions.ReadTimeout("t")})
    with tempfile.TemporaryDirectory() as d, net_guard.block_external() as att:
        p = Path(d) / "rec.json"
        with lr.record_through(p, "record", send=net, pace={}) as st:
            r1 = requests.request("GET", "http://export.arxiv.org/api/query", params={"id_list": "1"})
            r2 = requests.request("GET", "https://export.arxiv.org/api/query", params={"id_list": "1"})
            try:
                requests.request("GET", "https://api.crossref.org/works", params={"q": "x", "mailto": "a@b.c"})
                raise AssertionError("must raise")
            except requests.exceptions.ReadTimeout:
                pass
        store = json.loads(p.read_text(encoding="utf-8"))["responses"]
    assert att == [] and len(net.calls) == 3 and (r1.status_code, r2.status_code) == (429, 200), (net.calls, r1, r2)
    assert r1.headers.get("Retry-After") == "7"
    ax = [v for k, v in store.items() if "arxiv" in k]
    cr = [v for k, v in store.items() if "crossref" in k]
    assert len(ax) == 1 and ax[0]["status"] == 200 and not ax[0]["error"], ax          # the last answer for that key
    assert cr == [{"status": -1, "exc": "ReadTimeout", "text": "", "error": True}], cr
    assert "a@b.c" not in json.dumps(store)
    assert dict(st["real"]) == {"export.arxiv.org": 2, "api.crossref.org": 1}
    print("b. record: every call real, the last answer per key stored, errors stored with error = true -- pass")


def test_c_replay_and_fetch_missing():
    with tempfile.TemporaryDirectory() as d, net_guard.block_external():
        p = Path(d) / "rec.json"
        with lr.record_through(p, "record", send=_FakeNet({"https://a.org/1": (200, "one"),
                                                          "https://a.org/err": (503, "busy"),
                                                          "https://a.org/to": requests.exceptions.ReadTimeout("t")}),
                               pace={}):
            for u in ("https://a.org/1", "https://a.org/err", "https://a.org/to"):
                try:
                    requests.get(u)
                except requests.RequestException:
                    pass
        net = _FakeNet({"https://a.org/2": (200, "two"), "https://a.org/err": (503, "still busy"),
                        "https://a.org/to": requests.exceptions.ReadTimeout("t")})
        with lr.record_through(p, "replay", send=net, pace={}) as st:
            assert requests.get("https://a.org/1").text == "one"                 # served
            assert requests.get("https://a.org/2").text == "two"                 # missing -> network, stored
            assert requests.get("https://a.org/err").text == "still busy"       # stored error -> network once more
            assert requests.get("https://a.org/err").text == "still busy"       # ... then served for the rest of the run
            for _ in range(2):
                try:
                    requests.get("https://a.org/to")
                    raise AssertionError("must raise")
                except requests.exceptions.ReadTimeout:
                    pass
        assert net.calls == [("GET", "https://a.org/2"), ("GET", "https://a.org/err"), ("GET", "https://a.org/to")], \
            net.calls
        assert st["served"]["a.org"] == 3 and st["real"]["a.org"] == 3 and st["error_retried"]["a.org"] == 2, st
        store = json.loads(p.read_text(encoding="utf-8"))["responses"]
        assert any("a.org/2" in k for k in store)
    print("c. replay: stored -> served; missing -> network once and stored; a stored error -> network once more -- pass")


def _demo_citations(res):
    return [(c["status"], c["reason"], json.dumps(c["best_match"], sort_keys=True), c["score"]) for c in res["citations"]]


def test_d_demo_twice_identical():
    import verifier
    from checker.unified_run import run_unified
    demo = json.loads((ROOT / "tests" / "fixtures" / "demo_essay_responses.json").read_text(encoding="utf-8"))["responses"]

    def from_demo(method, url, **kw):                     # the fake «network» answers from the demo's recording
        k = lr._key(method, url, kw.get("params"))
        if k not in demo and method.upper() == "GET":
            k = lr._key("HEAD", url, kw.get("params"))
        if k not in demo and url.startswith("https://export.arxiv.org/"):
            k = lr._key(method, "http://" + url[len("https://"):], kw.get("params"))
        hit = demo.get(k)
        if hit is None or hit["status"] == -1:
            raise requests.ConnectionError("not in the demo recording")
        return _R(hit["status"], hit["text"])
    pdf = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
    saved = (verifier._get_cache_collection, verifier.SERPAPI_KEY,
             [(lim, lim.min_interval) for lim in (verifier._crossref_limiter, verifier._arxiv_limiter)])
    verifier._get_cache_collection = lambda: None
    verifier.SERPAPI_KEY = "phat-lai-khong-phai-khoa-that"     # the demo recording has Scholar answers (see replay())
    for lim, _ in saved[2]:
        lim.min_interval = 0.0
    runs = []
    try:
        with tempfile.TemporaryDirectory() as d, net_guard.block_external() as att, \
                contextlib.redirect_stdout(io.StringIO()):
            p = Path(d) / "demo_rec.json"
            with lr.record_through(p, "record", send=from_demo, pace={}):
                runs.append(run_unified(pdf, online_lookup=True))
            for _ in range(2):
                net = _FakeNet(default=requests.ConnectionError("no network during replay"))
                with lr.record_through(p, "replay", send=net, pace={}) as st:
                    runs.append(run_unified(pdf, online_lookup=True))
                assert net.calls == [], net.calls[:3]
                assert sum(st["served"].values()) > 0
            with lr.replay(ROOT / "tests" / "fixtures" / "demo_essay_responses.json"):
                normal = run_unified(pdf, online_lookup=True)
    finally:
        verifier._get_cache_collection, verifier.SERPAPI_KEY = saved[0], saved[1]
        for lim, iv in saved[2]:
            lim.min_interval = iv
    assert att == [], att
    a, b, c = (_demo_citations(r) for r in runs)
    assert b == c == a, "replays differ"
    assert runs[1]["overview"]["citation_score"] == normal["overview"]["citation_score"] == 65, \
        (runs[1]["overview"]["citation_score"], normal["overview"]["citation_score"])
    print(f"d. demo essay: recorded once, replayed twice -> identical {len(a)} citations, S̄ 65 as the normal demo -- pass")


def test_e_pacing():
    ends, starts = [], []

    def slow(method, url, **kw):
        starts.append(time.monotonic())
        time.sleep(0.05)
        ends.append(time.monotonic())
        return _R(200, "<feed/>")
    with tempfile.TemporaryDirectory() as d, net_guard.block_external():
        with lr.record_through(Path(d) / "r.json", "record", send=slow, pace={"export.arxiv.org": 0.2}):
            for i in range(3):
                requests.get("https://export.arxiv.org/api/query", params={"id_list": str(i)})
    gaps = [s - e for e, s in zip(ends, starts[1:])]
    assert all(g >= 0.19 for g in gaps), gaps
    print(f"e. real arXiv calls paced after the previous call ended: gaps {[round(g, 2) for g in gaps]} s -- pass")


def test_f_contact_email_never_stored():
    """2026-11-24 bug fix: a page echoing the request (User-Agent with «mailto:<contact>») must not leave the address in the
    recording — body, kept headers, the final URL after a redirect; also URL-encoded, and any «mailto:<address>»."""
    contact = "owner.contact@example.org"
    ua = f"CitationHallucinationChecker/1.0 (mailto:{contact})"

    class _Echo(_R):
        pass

    def echo(method, url, **kw):
        r = _Echo(200, f'<html>{{"userAgent":"{kw["headers"]["User-Agent"]}"}} also {contact.replace("@", "%40")} '
                       f'<a href="mailto:help@example.net?subject=x">help</a></html>',
                  {"Content-Type": f"text/html; owner={contact}", "Retry-After": "1"})
        r.url = f"https://example.com/landing?from={contact}"
        return r
    with tempfile.TemporaryDirectory() as d, net_guard.block_external():
        p = Path(d) / "rec.json"
        with lr.record_through(p, "record", send=echo, pace={}):
            body = requests.get("https://example.com/page", headers={"User-Agent": ua},
                                params={"mailto": contact}).text
        raw = p.read_text(encoding="utf-8")
    assert contact not in raw and contact.replace("@", "%40") not in raw and "help@example.net" not in raw, raw[:400]
    assert raw.count("<CONTACT_EMAIL>") >= 4 and '"final_url"' in raw, raw[:400]
    assert contact not in body, "the response handed back to the caller is the stored (scrubbed) one"
    print("f. contact email removed before storing: echoed User-Agent, URL-encoded copy, header, final URL, any mailto -- pass")


if __name__ == "__main__":
    test_a_keys()
    test_b_record_stores_errors()
    test_c_replay_and_fetch_missing()
    test_d_demo_twice_identical()
    test_e_pacing()
    test_f_contact_email_never_stored()
    print("ALL PASS")
