# -*- coding: utf-8 -*-
"""3B-4 task 0b: RECORDS and REPLAYS lookup responses (Crossref, arXiv, SerpApi Google Scholar, DOI/URL link checks)
so demos and tests can run with NO network, using the exact real responses recorded once.

    with record(path, serpapi_limit=15):   # makes REAL network calls, records every response into path (JSON)
        run_unified(pdf, online_lookup=True)
    with replay(path) as misses:            # makes NO network calls: returns recorded responses; an unrecorded
        run_unified(pdf, online_lookup=True)   # request -> connection error

Intercepts at the `requests` layer (requests.request / get / head) that verifier.py calls, so it goes through the
exact same real response-parsing code. Key = method + URL + params (api_key, mailto EXCLUDED). The SerpApi key is
stripped from all content before recording. During replay: the Mongo cache is disabled (no real cache reads/writes),
throttle waits are skipped (arXiv's 3 seconds) -- no network call means no need to wait.
"""
import contextlib
import json
import os
import re
import threading
from pathlib import Path

import requests

_SECRET_PARAMS = {"api_key", "mailto"}
_LOCK = threading.Lock()


def _key(method, url, params):
    p = {k: str(v) for k, v in (params or {}).items() if k not in _SECRET_PARAMS}
    return f"{method.upper()} {url} {json.dumps(p, sort_keys=True, ensure_ascii=False)}"


class _Resp:
    """Enough for what verifier.py uses: status_code, text, json(), raise_for_status(), headers."""

    def __init__(self, status, text, url=""):
        self.status_code, self.text, self.url, self.headers = status, text, url, {}

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} (phản hồi đã ghi)")

    def close(self):
        pass


@contextlib.contextmanager
def _patched_requests(fn):
    saved = requests.request, requests.get, requests.head
    requests.request = lambda method, url, **kw: fn(method, url, **kw)
    requests.get = lambda url, **kw: fn("GET", url, **kw)
    requests.head = lambda url, **kw: fn("HEAD", url, **kw)
    try:
        yield
    finally:
        requests.request, requests.get, requests.head = saved


@contextlib.contextmanager
def record(path, serpapi_limit=15):
    """Makes REAL network calls via the original requests, records responses. Beyond `serpapi_limit` SerpApi calls ->
    raises before making further calls."""
    orig_request = requests.request
    from checker import config as _cfg
    secret = _cfg.secret("SERPAPI_KEY")
    store = {"_note": "REAL lookup responses recorded by checker/lookup_replay.record (3B-4 task 0b). API keys have been removed.",
             "responses": {}}
    counts = {"serpapi": 0, "total": 0}

    def fn(method, url, **kw):
        if "serpapi.com" in url:
            if counts["serpapi"] >= serpapi_limit:
                raise RuntimeError(f"vượt giới hạn {serpapi_limit} lượt SerpApi")
            counts["serpapi"] += 1
        counts["total"] += 1
        kw.pop("stream", None)
        try:
            r = orig_request(method, url, **kw)
            status, text = r.status_code, (r.text if method.upper() != "HEAD" else "")
        except requests.RequestException as e:
            status, text = -1, f"{type(e).__name__}"
        if secret:
            text = text.replace(secret, "<SERPAPI_KEY>")
        with _LOCK:
            store["responses"][_key(method, url, kw.get("params"))] = {"status": status, "text": text}
        if status == -1:
            raise requests.ConnectionError("lỗi mạng khi ghi")
        return _Resp(status, text, url)
    with _patched_requests(fn):
        try:
            yield counts
        finally:
            store["counts"] = dict(counts)
            Path(path).write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------------------------------------------------
# 3A-7 (v2) evaluation: SHARED lookup evidence for comparing two versions on the same papers.
#
#   with record_through(path, "record") as st:   # every request goes to the network; every response is stored
#       ...version A...
#   with record_through(path, "replay") as st:   # stored -> served from the file; missing -> network once, stored;
#       ...version B...                          # a stored ERROR (429 / 5xx / timeout) -> network once more, stored
#
# Like record() / replay(), it only replaces the module-level requests.request / get / head (what verifier.py calls), so
# an older release (v1.0.1) runs with its own lookup code UNCHANGED: the measurement script loads this file by path and
# wraps the run. Differences from record() / replay():
#   - one file per measurement (kept between runs, appended to), written every few new responses and at the end;
#   - keys are normalized: api_key / mailto dropped, http://export.arxiv.org == https://export.arxiv.org (v1 uses http,
#     v2 https; a real call is always sent to https, which avoids v1's extra 301 request), the CSL Accept header of
#     doi.org requests is part of the key (a link check of the same DOI is not);
#   - error responses are stored with error = true, so a later run knows that lookup failed;
#   - real calls are paced HERE as well (one real call at a time; arXiv >= 3 s after the end of the previous arXiv call,
#     Crossref >= 1/3 s, doi.org >= 0.5 s), whatever the version's own limiter does — a served response needs no wait;
#   - hosts in SKIP_HOSTS (model downloads) pass straight through, unrecorded.
# st (yielded) counts served / real calls per host and real statuses: {"served": {...}, "real": {...}, "real_status": {...}}.
# ---------------------------------------------------------------------------------------------------------------------
SKIP_HOSTS = ("huggingface.co", "cdn-lfs.huggingface.co", "hf.co")
PACE_S = {"export.arxiv.org": 3.0, "api.crossref.org": 1.0 / 3, "doi.org": 0.5}
ERROR_STATUS = (429, 500, 502, 503, 504)
_KEEP_HEADERS = ("Content-Type", "Retry-After")


# 3A-7 (2026-11-24, bug fix): a page may echo the request back (one cited page printed the User-Agent, which carries
# «mailto:<CONTACT_EMAIL>»), so the contact email could end up in a stored body. Before storing, the contact email the
# REQUEST carried (the User-Agent's mailto, a «mailto» param; also URL-encoded) and EVERY «mailto:<address>» are replaced
# by <CONTACT_EMAIL> — in the body, the kept headers and the final URL after a redirect.
_MAILTO = re.compile(r"mailto:[^\s\"'<>()\\,;]+@[^\s\"'<>()\\,;]+", re.IGNORECASE)
_UA_MAILTO = re.compile(r"mailto:([^\s\"'<>()\\,;]+@[^\s\"'<>()\\,;]+)", re.IGNORECASE)
EMAIL_PLACEHOLDER = "<CONTACT_EMAIL>"


def _request_emails(kw) -> list:
    out = []
    for v in (kw.get("headers") or {}).values():
        out += _UA_MAILTO.findall(str(v))
    p = (kw.get("params") or {}).get("mailto")
    if p:
        out.append(str(p))
    return sorted({e for e in out if "@" in e}, key=len, reverse=True)


def scrub_emails(text: str, secrets=()) -> str:
    """Replaces the given addresses (plain and URL-encoded) and every «mailto:<address>» by <CONTACT_EMAIL>."""
    from urllib.parse import quote, quote_plus
    s = text or ""
    for sec in secrets:
        for form in {sec, quote(sec, safe=""), quote_plus(sec), sec.replace("@", "%40")}:
            s = s.replace(form, EMAIL_PLACEHOLDER)
    return _MAILTO.sub("mailto:" + EMAIL_PLACEHOLDER, s)


def _host(url):
    return url.split("/")[2].lower() if "://" in url else ""


def norm_key(method, url, params=None, headers=None):
    """The shared key: method + URL (arXiv http -> https) + params without api_key / mailto + a CSL Accept header."""
    if url.startswith("http://export.arxiv.org/"):
        url = "https://" + url[len("http://"):]
    k = _key(method, url, params)
    acc = {str(a).lower(): str(b) for a, b in (headers or {}).items()}.get("accept", "")
    return k + (f" accept={acc}" if "csl" in acc else "")


class _Raw:
    def __init__(self, data):
        self._data = data

    def read(self, n=-1, decode_content=False):
        out, self._data = (self._data, b"") if n is None or n < 0 else (self._data[:n], self._data[n:])
        return out


class _StoredResp(_Resp):
    """_Resp plus what fetch_page_title() reads (raw.read, encoding, the Content-Type / Retry-After headers)."""

    def __init__(self, status, text, url="", headers=None):
        super().__init__(status, text, url)
        self.headers = requests.structures.CaseInsensitiveDict(headers or {})
        self.encoding = "utf-8"
        self.raw = _Raw((text or "").encode("utf-8"))
        self.content = (text or "").encode("utf-8")


def _exc(name):
    cls = getattr(requests.exceptions, name, None)
    return (cls if isinstance(cls, type) and issubclass(cls, requests.RequestException) else requests.ConnectionError)(
        f"{name} (phản hồi lỗi đã ghi)")


@contextlib.contextmanager
def record_through(path, mode, send=None, pace=None, flush_every=20):
    """mode "record" | "replay" (see above). `send` = the real network call (default: the original requests.request);
    `pace` = per-host minimum gaps in seconds (default PACE_S)."""
    import collections
    import time
    assert mode in ("record", "replay"), mode
    p = Path(path)
    store = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {
        "_note": "Shared lookup responses for an evaluation run (checker/lookup_replay.record_through). No API key, no "
                 "contact email.", "responses": {}}
    resp_store = store["responses"]
    orig = requests.request
    real_send = send or orig
    pace = PACE_S if pace is None else pace
    st = {"served": collections.Counter(), "real": collections.Counter(), "real_status": collections.Counter(),
          "error_retried": collections.Counter()}
    last_end, retried, dirty = {}, set(), [0]
    net_lock = threading.Lock()

    def save():
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        dirty[0] = 0

    def real(method, url, host, k, kw):
        with net_lock:                                    # one real call at a time, paced per host
            while True:                                   # a loop: time.sleep may return a little early (Windows)
                gap = pace.get(host, 0.0) - (time.monotonic() - last_end.get(host, -1e9))
                if gap <= 0:
                    break
                time.sleep(gap)
            kw = {a: b for a, b in kw.items() if a != "stream"}
            if url.startswith("http://export.arxiv.org/"):
                url = "https://" + url[len("http://"):]   # http only answers 301 -> one request instead of two
            try:
                r = real_send(method, url, **kw)
                secrets = _request_emails(kw)
                entry = {"status": r.status_code,
                         "text": scrub_emails(r.text if method.upper() != "HEAD" else "", secrets),
                         "headers": {h: scrub_emails(str(r.headers[h]), secrets) for h in _KEEP_HEADERS if h in r.headers},
                         "error": r.status_code in ERROR_STATUS}
                final_url = getattr(r, "url", None)
                if final_url and final_url != url:            # after a redirect; never contains the contact email
                    entry["final_url"] = scrub_emails(str(final_url), secrets)
                st["real_status"][f"{host} {r.status_code}"] += 1
            except requests.RequestException as e:
                entry = {"status": -1, "exc": type(e).__name__, "text": "", "error": True}
                st["real_status"][f"{host} {type(e).__name__}"] += 1
            finally:
                last_end[host] = time.monotonic()
        st["real"][host] += 1
        with _LOCK:
            resp_store[k] = entry
            dirty[0] += 1
            if dirty[0] >= flush_every:
                save()
        return entry

    def fn(method, url, **kw):
        host = _host(url)
        if any(host == h or host.endswith("." + h) for h in SKIP_HOSTS):
            return orig(method, url, **kw)
        k = norm_key(method, url, kw.get("params"), kw.get("headers"))
        hit = resp_store.get(k) if mode == "replay" else None
        if hit is not None and hit.get("error") and k not in retried:
            retried.add(k)                                # a stored failure: call the network ONCE more
            st["error_retried"][host] += 1
            hit = None
        if hit is None:
            hit = real(method, url, host, k, kw)
            retried.add(k)
        else:
            st["served"][host] += 1
        if hit["status"] == -1:
            raise _exc(hit.get("exc", "ConnectionError"))
        return _StoredResp(hit["status"], hit["text"], url, hit.get("headers"))
    with _patched_requests(fn):
        try:
            yield st
        finally:
            save()


@contextlib.contextmanager
def replay(path):
    """Replays recorded responses. An unrecorded request -> requests.ConnectionError (like a network outage) and is
    recorded into `misses`."""
    import verifier
    store = json.loads(Path(path).read_text(encoding="utf-8"))["responses"]
    misses = []

    def fn(method, url, **kw):
        k = _key(method, url, kw.get("params"))
        if k not in store and method.upper() == "GET":          # check_link_alive: HEAD fails -> GET; the recording may be either one
            k = _key("HEAD", url, kw.get("params"))
        if k not in store and url.startswith("https://export.arxiv.org/"):
            # 1.1 (3A-7): the arXiv endpoint moved from http:// to https:// (http only answers 301); older recordings keep http
            k = _key(method, "http://" + url[len("https://"):], kw.get("params"))
        hit = store.get(k)
        if hit is None or hit["status"] == -1:
            misses.append(k)
            raise requests.ConnectionError(f"chưa có phản hồi đã ghi: {k}")
        return _Resp(hit["status"], hit["text"], url)
    saved_cache = verifier._get_cache_collection
    saved_intervals = [(lim, lim.min_interval) for lim in
                       (verifier._crossref_limiter, verifier._arxiv_limiter, verifier._serpapi_limiter)]
    verifier._get_cache_collection = lambda: None
    for lim, _ in saved_intervals:
        lim.min_interval = 0.0
    # release/1.0 (2026-11-11): a recording that has SerpApi responses but the current machine has no SERPAPI_KEY set
    # -> verifier skips Google Scholar and the replay result DIFFERS from when it was recorded (e.g. a demo on a
    # clean machine with no .env). During replay, temporarily set a PLACEHOLDER key (never actually sent: every
    # request is answered from the recording, and the lookup key excludes api_key), then restore the old value.
    saved_key = verifier.SERPAPI_KEY
    if not saved_key and any(" https://serpapi.com/" in k for k in store):
        verifier.SERPAPI_KEY = "phat-lai-khong-phai-khoa-that"
    try:
        with _patched_requests(fn):
            yield misses
    finally:
        verifier._get_cache_collection = saved_cache
        verifier.SERPAPI_KEY = saved_key
        for lim, iv in saved_intervals:
            lim.min_interval = iv
