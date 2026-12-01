# -*- coding: utf-8 -*-
"""
verifier.py
-----------
The unified "Neuro-Symbolic" part of the Logic Checker system.

Infrastructure:
  - Calls the CrossRef API + arXiv API + Google Scholar (via SerpApi) to find real
    candidate papers by title.
  - Link validation: checks whether a DOI/URL is actually reachable.

NLP part (TextSimilarityChecker from text_similarity.py):
  - fuzzy_match_title(): matches the cited title against the candidate titles
    returned by the APIs (rapidfuzz, fast, no model needed).
  - semantic_match(): semantically compares the essay's citing sentence with the
    real abstract fetched from CrossRef/arXiv/Google Scholar (SBERT
    embeddings) -- catches the "right source but misrepresented meaning" error.

Result classification:
    - VERIFIED    : the title matches + (no abstract OR the content matches)
    - SUSPICIOUS  : the title matches but the content doesn't, or the link is dead
    - HALLUCINATED: no matching title found in any source
"""

import contextlib
import contextvars
import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from pymongo.errors import PyMongoError

from citation_extractor import _UP, _extract_first_author_surname, extract_arxiv_id, first_author_surname, no_title_fields
from knowledge_base import DB_NAME, get_mongo_client
from text_similarity import TextSimilarityChecker
from checker import config as _config   # 1.0.0: every setting is read from the 3-layer config (config/default.json < local < environment)

# Loads environment variables from .env (SERPAPI_KEY, MONGODB_URI...) -- previously
# there was NO such step, so .env existed but os.environ.get() always returned None
# unless the variable had been exported manually in the shell. load_dotenv() doesn't overwrite
# variables already in the real environment (system variables win on a name clash).
load_dotenv()

CROSSREF_API = _config.get("lookup.crossref_api")
ARXIV_API = _config.get("lookup.arxiv_api")
SERPAPI_ENDPOINT = _config.get("lookup.serpapi_endpoint")
REQUEST_TIMEOUT = _config.get("lookup.request_timeout_s")
SERPAPI_TIMEOUT = _config.get("lookup.serpapi_timeout_s")

# --- MongoDB cache: avoids calling the APIs again for a title already looked up ---
# Most important for SerpApi (quota counted per MONTH, easily exhausted when rerunning
# the pipeline many times while debugging/testing), but also applied to
# CrossRef/arXiv to speed up reruns (they're free and unlimited
# but still rate-limited per second; the cache avoids pointless throttle waits).
#
# PREVIOUSLY: the cache was 1 local JSON file (citation_search_cache.json), now
# SWITCHED to MongoDB to reuse the Mongo infrastructure already in place for knowledge_base.py
# (the same "citation_checker" database, its own collection) instead of 1 JSON file
# that keeps growing and is easily committed to Git by mistake (it happened in commit
# 1d26319 -- see migrate_citation_cache_to_mongo.py for the one-off old-data
# migration script). REUSES get_mongo_client()/DB_NAME from knowledge_base.py,
# NOT rewriting separate Mongo connection logic here.
#
# BEST-EFFORT: unlike KnowledgeBase.__init__() (which raises ConnectionError when
# Mongo is down, letting the caller decide whether the KB is optional), the cache here MUST
# never crash the main /scan flow -- if Mongo can't be reached,
# _get_cache_collection() returns None and every lookup counts as a cache MISS
# (the APIs are still called normally, only the speed-up/quota saving is lost).
CITATION_CACHE_COLLECTION = _config.get("lookup.cache_collection")

_mongo_client = None
_cache_collection = None
_mongo_unavailable = False  # remembered within this process so the ping isn't retried on every cache lookup (Mongo being down rarely fixes itself mid-run)


def _get_cache_collection():
    """Returns the Mongo collection for the citation cache, or None if Mongo
    can't be reached (best-effort -- see the explanation above). Connects
    ONCE, reused for the whole process (like the get_shared_knowledge_base() pattern)."""
    global _mongo_client, _cache_collection, _mongo_unavailable
    if _cache_collection is not None:
        return _cache_collection
    if _mongo_unavailable:
        return None
    try:
        _mongo_client = get_mongo_client()
        collection = _mongo_client[DB_NAME][CITATION_CACHE_COLLECTION]
        collection.create_index("cached_at")  # not unique -- real lookups use _id (= cache_key); this index only serves later time-based queries/cleanup
        _cache_collection = collection
        return _cache_collection
    except (ConnectionError, PyMongoError):
        _mongo_unavailable = True
        return None


def _cache_key(source: str, title: str) -> str:
    # Light normalization (lowercase, collapse whitespace) so "Attention Is All You Need"
    # and "attention is all you need " point to the same cache entry. Also used
    # AS the Mongo document's _id -- both naturally unique and looked up in
    # O(1) with find_one({"_id": key}), with no extra unique index needed.
    normalized = re.sub(r"\s+", " ", title.strip().lower())
    return f"{source}::{normalized}"


# 3B-4 task 0a: the cache-key VERSION. Since 3A-2, Crossref/arXiv candidates also carry "authors"/"year"; old cache
# records (keys "crossref::…" / "arxiv::…") lack these two fields -> the keys change to "crossref@v2::…" / "arxiv@v2::…"
# so old records are skipped and looked up again when met (these 2 sources are free). Google Scholar/SerpApi KEEPS the
# old key "google_scholar::…" (billed per call): old Scholar candidates missing author/year get author/year = null as
# before, with NO mass re-lookup.
CACHE_SOURCE_CROSSREF = "crossref@v2"
CACHE_SOURCE_ARXIV = "arxiv@v2"


class LookupUnavailable(Exception):
    """3B-4d: a lookup source couldn't answer (network error, timeout, the service reported an error / quota exhausted).
    DIFFERENT from "answered but with no results". Raised from fetch_fn so _cached_search does NOT cache a fake empty result."""

    def __init__(self, source, detail=""):
        super().__init__(f"{source}: {detail}" if detail else source)
        self.source = source


# 3B-5 task 0a: STOP EARLY when a source doesn't answer. Within ONE job (one verification of the whole list), a source
# reporting LookupUnavailable (or a doi.org connection error) LOOKUP_MAX_CONSECUTIVE_FAILURES times IN A ROW -> "unavailable"
# for the rest of the job, not called again. One successful answer resets the counter. Outside lookup_health_scope (a
# lone verify_citation call, the old /scan) nothing changes.
LOOKUP_MAX_CONSECUTIVE_FAILURES = _config.get("lookup.max_consecutive_failures")
LOOKUP_UNREACHABLE_REASON = "không kết nối được tới nguồn tra cứu"
SEARCH_SOURCES = tuple(_config.get("lookup.sources"))
LINK_SOURCE = "doi.org"


def _health_key(source: str) -> str:
    """"CrossRef (DOI)" -> "CrossRef", "arXiv (mã)" -> "arXiv": lookup by id and lookup by title share one server."""
    return (source or "?").split(" (")[0]


# 3B-8 batch 3 (a): a HALF-OPEN circuit breaker. Previously a tripped source was «unavailable» for the ENTIRE rest of the
# job (the whole essay), so one short arXiv overload turned a dozen entries into «Không kiểm được». Now: after
# LOOKUP_REOPEN_AFTER_S seconds EXACTLY ONE trial request is allowed; success -> the source reopens for the rest of the
# essay; failure -> tripped again, the wait restarts.
# 3A-7 (v2) fix 4: (1) at most LOOKUP_BREAKER_MAX_TRIALS failed trials per source per job — then it stays tripped until the
# final pass (no more 30-second arXiv timeouts entry after entry); (2) a trial that never reports back (an unexpected error
# between is_down() and success()/failure()) no longer blocks the source for good: after another wait a new trial is
# allowed; (3) allow_final_trial(): one more trial for every tripped source that ANSWERED at least once in this job (an
# intermittent failure, e.g. arXiv overloaded), used by the FINAL retry pass over the entries left «Không kiểm được»
# because a source failed (checker/one_step_check.citation_results). A source that never answered (a total outage) gets no
# final trial: the job does not wait another round of timeouts for nothing.
LOOKUP_REOPEN_AFTER_S = float(_config.get("lookup.breaker_reopen_after_s"))
LOOKUP_BREAKER_MAX_TRIALS = _config.get("lookup.breaker_max_trials")
LOOKUP_FINAL_RETRY = _config.get("lookup.final_retry")


class LookupHealth:
    def __init__(self, max_consecutive: int = LOOKUP_MAX_CONSECUTIVE_FAILURES, reopen_after: float = None,
                 clock=None, max_trials: int = None):
        self.max_consecutive = max_consecutive
        self.reopen_after = LOOKUP_REOPEN_AFTER_S if reopen_after is None else reopen_after
        self.max_trials = LOOKUP_BREAKER_MAX_TRIALS if max_trials is None else max_trials
        self.clock = clock or time.monotonic
        self.consecutive = {}
        self.down = set()
        self.down_since = {}
        self.half_open = set()
        self.trial_since = {}       # when the current trial request was allowed, per source
        self.failed_trials = {}     # failed trial requests in this job, per source
        self.trips = {}             # trip count, per source
        self.reopened = {}          # reopen count after a successful trial, per source
        self.answered = set()       # sources that answered at least once in this job

    def is_down(self, source: str) -> bool:
        k = _health_key(source)
        if k not in self.down:
            return False
        if k in self.half_open:
            if self.clock() - self.trial_since.get(k, 0) < self.reopen_after:
                return True         # a trial request is in flight, result not known yet
            self.half_open.discard(k)   # the trial never reported back -> treated as not made
        if self.failed_trials.get(k, 0) >= self.max_trials:
            return True             # trial budget used up: tripped until the final pass
        if self.clock() - self.down_since.get(k, 0) >= self.reopen_after:
            self.half_open.add(k)   # allow exactly ONE trial request
            self.trial_since[k] = self.clock()
            return False
        return True

    def failure(self, source: str):
        k = _health_key(source)
        if k in self.half_open:     # the trial still failed -> trip again
            self.half_open.discard(k)
            self.down_since[k] = self.clock()
            self.failed_trials[k] = self.failed_trials.get(k, 0) + 1
            return
        self.consecutive[k] = self.consecutive.get(k, 0) + 1
        if self.consecutive[k] >= self.max_consecutive and k not in self.down:
            self.down.add(k)
            self.down_since[k] = self.clock()
            self.trips[k] = self.trips.get(k, 0) + 1

    def success(self, source: str):
        k = _health_key(source)
        self.consecutive[k] = 0
        self.answered.add(k)
        if k in self.half_open:     # the trial succeeded -> reopen
            self.half_open.discard(k)
            self.down.discard(k)
            self.reopened[k] = self.reopened.get(k, 0) + 1

    def allow_final_trial(self) -> list:
        """The final pass: every tripped source that answered earlier in the job gets ONE more trial now (the wait and the
        trial budget are waived once). -> those sources (empty: nothing to retry)."""
        out = sorted(k for k in self.down if k in self.answered)
        for k in out:
            self.half_open.discard(k)
            self.down_since[k] = self.clock() - self.reopen_after
            self.failed_trials[k] = max(0, self.max_trials - 1)
        return out

    def events(self):
        """{source: (trip count, reopen count)} for sources that were ever tripped."""
        return {k: (n, self.reopened.get(k, 0)) for k, n in self.trips.items()}

    def active_search_sources(self):
        return [s for s in SEARCH_SOURCES if s != "Google Scholar" or SERPAPI_KEY]

    def _blocked(self, k) -> bool:
        """Like is_down() but without starting a trial (3A-7 fix 4): a tripped source whose trial is due counts as available."""
        if k not in self.down:
            return False
        if k in self.half_open and self.clock() - self.trial_since.get(k, 0) < self.reopen_after:
            return True
        return (self.failed_trials.get(k, 0) >= self.max_trials
                or self.clock() - self.down_since.get(k, 0) < self.reopen_after)

    def all_search_down(self) -> bool:
        return all(self._blocked(s) for s in self.active_search_sources())

    def down_list(self):
        order = list(SEARCH_SOURCES) + [LINK_SOURCE]
        return sorted(self.down, key=lambda s: order.index(s) if s in order else len(order))


_LOOKUP_HEALTH = contextvars.ContextVar("lookup_health", default=None)


class lookup_health_scope:
    """with lookup_health_scope() as health: ... — every verify_citation in the block shares one LookupHealth."""

    def __init__(self, health: "LookupHealth" = None):
        self.health = health or LookupHealth()

    def __enter__(self):
        self._token = _LOOKUP_HEALTH.set(self.health)
        return self.health

    def __exit__(self, *exc):
        _LOOKUP_HEALTH.reset(self._token)
        return False


def current_lookup_health():
    return _LOOKUP_HEALTH.get()


# 3B-5 task 0b: EMPTY results ("the source answered: no results") are still cached but only used for EMPTY_RESULT_TTL_DAYS
# days, then looked up again (the source may have indexed the work by then). Records with needs_recheck = True (marked
# by eval/cache_audit.py --mark-empty: empty possibly due to a network error before 3B-4d) aren't used; the next lookup
# overwrites them. Empty results caused by a NETWORK ERROR are never cached (LookupUnavailable is raised before writing, 3B-4d).
EMPTY_RESULT_TTL_DAYS = 30


def _cache_doc_usable(doc: dict, now: datetime = None) -> bool:
    if doc.get("needs_recheck"):
        return False
    if doc.get("results"):
        return True
    ts = doc.get("cached_at")
    if not isinstance(ts, datetime):
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - ts <= timedelta(days=EMPTY_RESULT_TTL_DAYS)


def _cached_search(source: str, title: str, fetch_fn):
    """A shared wrapper: checks the cache first, only calling fetch_fn() (the real API
    call) on a cache MISS. Automatically saves to the cache after every new call.

    Best-effort: if Mongo can't be reached at ANY step (read or
    write), it counts as a cache miss/skipped save -- NEVER raising outward, always
    returning the real result from fetch_fn()."""
    key = _cache_key(source, title)
    collection = _get_cache_collection()

    if collection is not None:
        try:
            doc = collection.find_one({"_id": key})
            if doc is not None and _cache_doc_usable(doc):
                return doc["results"]
        except PyMongoError:
            pass  # read failed (connection lost midway...) -- treated as a cache miss, the real lookup runs normally below

    result = fetch_fn()

    if collection is not None:
        try:
            collection.replace_one(
                {"_id": key},
                {
                    "_id": key,
                    "source": source,
                    "title_normalized": key.split("::", 1)[1],
                    "results": result,
                    "cached_at": datetime.now(timezone.utc),
                },
                upsert=True,
            )
        except PyMongoError:
            pass  # write failed -- fine, only next time's speed-up is lost, this request's result is unaffected

    return result

# Your real email so CrossRef puts you in the "polite pool" (3 req/second instead of
# 1 req/second in the public pool). Not required but recommended. Read from the
# CONTACT_EMAIL environment variable (.env) -- THE SAME PATTERN as SERPAPI_KEY/MONGODB_URI
# above, instead of hard-coding it as before (which forced everyone to edit the
# .py file, and made it easy to commit the user's real email to git).
CONTACT_EMAIL = _config.get("lookup.contact_email")

_PLACEHOLDER_EMAILS = {"your_email@example.com", "email@example.com", "test@test.com"}


def _is_valid_contact_email(email: str) -> bool:
    """FIX Bug D: previously only checked for an '@' -> the sample placeholder
    'your_email@example.com' was treated as a valid email, making CrossRef receive
    fake contact info (against the spirit of the 'polite pool', which needs a real
    contact in case CrossRef has to report errors/spam)."""
    if not email or "@" not in email:
        return False
    if email.strip().lower() in _PLACEHOLDER_EMAILS:
        import warnings
        warnings.warn(
            "CONTACT_EMAIL is still the sample placeholder, not a real email -- "
            "CrossRef won't put requests in the polite pool. Add a line "
            "CONTACT_EMAIL=your_real_email@... to the .env file."
        )
        return False
    return True


_HAS_VALID_EMAIL = _is_valid_contact_email(CONTACT_EMAIL)

# SerpApi key -- register at https://serpapi.com, read from an environment variable,
# NEVER hard-code the key. If it isn't set, search_google_scholar() automatically
# skips this source (no error raised, the pipeline doesn't crash).
SERPAPI_KEY = _config.secret("SERPAPI_KEY") or None

# Rate limits as of 07/2026 (they may change over time; recheck
# https://www.crossref.org/documentation/retrieve-metadata/rest-api/ if in doubt):
#   - CrossRef polite pool, title search (list of records): 3 req/second
#   - CrossRef public pool (no mailto): only 1 req/second
#   - arXiv: at most 1 request / 3 seconds (a hard limit per the Terms of Use)
#   - SerpApi: no published hard per-second limit for paid plans, quota
#     counted in CALLS/MONTH -- still lightly throttled to 1 req/second to be safe
CROSSREF_MIN_INTERVAL = 1.0 / 3 if _HAS_VALID_EMAIL else 1.0
ARXIV_MIN_INTERVAL = _config.get("lookup.arxiv_min_interval_s")
SERPAPI_MIN_INTERVAL = _config.get("lookup.serpapi_min_interval_s")

MAX_RETRIES = 3


class _RateLimiter:
    """Enforces a minimum gap between 2 consecutive calls to the same API.
    3A-7 (v2): exclusive=True (arXiv: «no more than one request every three seconds, a single connection at a time»):
    slot() holds a process-wide lock for the WHOLE request, so no two threads talk to the source at once, and the gap is
    counted from the END of the previous response; cooldown(s) makes every later call in the process wait s seconds
    (Retry-After after a 429 / 503 that ended a call)."""

    def __init__(self, min_interval: float, exclusive: bool = False):
        self.min_interval = min_interval
        self.exclusive = exclusive
        self._last_call = 0.0
        self._not_before = 0.0
        self._gate = threading.Lock()
        self.throttled_calls = 0        # calls in a row that ended on 429 / 503 (exclusive limiters)

    def wait(self):
        elapsed = time.monotonic() - self._last_call
        remaining = max(self.min_interval - elapsed, self._not_before - time.monotonic())
        if remaining > 0:
            time.sleep(remaining)
        self._last_call = time.monotonic()

    @contextlib.contextmanager
    def slot(self):
        if not self.exclusive:
            self.wait()
            yield
            return
        with self._gate:
            self.wait()
            try:
                yield
            finally:
                self._last_call = time.monotonic()

    def cooldown(self, seconds: float):
        self._not_before = max(self._not_before, time.monotonic() + seconds)


_crossref_limiter = _RateLimiter(CROSSREF_MIN_INTERVAL)
_arxiv_limiter = _RateLimiter(ARXIV_MIN_INTERVAL, exclusive=True)
_serpapi_limiter = _RateLimiter(SERPAPI_MIN_INTERVAL)


# 3B-8 batch 3 (a): arXiv is often slow / overloaded -> a longer timeout per request and a longer back-off between tries
# (still at most MAX_RETRIES tries, still through the 3-second _arxiv_limiter); honors Retry-After (capped at
# RETRY_AFTER_MAX_S). Other sources stay as before.
ARXIV_REQUEST_TIMEOUT = _config.get("lookup.arxiv_request_timeout_s")
ARXIV_BACKOFF_S = tuple(_config.get("lookup.arxiv_backoff_s"))
RETRY_AFTER_MAX_S = 120.0


def _retry_after(resp, default):
    try:
        return min(float(resp.headers.get("Retry-After")), RETRY_AFTER_MAX_S)
    except (TypeError, ValueError):
        return default


def _request_with_backoff(limiter: _RateLimiter, method: str, url: str, timeout=None, backoff=None,
                          retry_status=(429, 503), **kwargs):
    """Makes a throttled request + retries automatically on 429/503 (or `retry_status`) / a network error. Default: backs off
    2**attempt seconds (as before). `backoff` = the waits between tries (3B-8 batch 3: arXiv); no wait after the last try."""
    last_exc = None
    resp = None
    for attempt in range(MAX_RETRIES):
        last = attempt == MAX_RETRIES - 1
        pause = (backoff[min(attempt, len(backoff) - 1)] if backoff else 2 ** attempt)
        try:
            with limiter.slot():
                resp = requests.request(method, url, timeout=timeout or REQUEST_TIMEOUT, **kwargs)
            if resp.status_code in retry_status:
                if not (last and backoff):
                    time.sleep(_retry_after(resp, pause))
                elif getattr(limiter, "exclusive", False):
                    # 3A-7 (v2): the LAST try still got 429 / 503 -> the whole process waits before the next call to this
                    # source: Retry-After if given, else an increasing wait (15, 30, 60, 120 s for calls ending this way in
                    # a row)
                    limiter.throttled_calls += 1
                    grow = backoff[-1] * 2 ** (limiter.throttled_calls - 1)
                    limiter.cooldown(_retry_after(resp, min(grow, RETRY_AFTER_MAX_S)))
                continue
            if getattr(limiter, "exclusive", False):
                limiter.throttled_calls = 0
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            resp = None
            if not (last and backoff):
                time.sleep(pause)
    if resp is not None:
        return resp
    if last_exc:
        raise last_exc
    return resp


# ---------------------------------------------------------------------------
# 1. Link validation
# ---------------------------------------------------------------------------

LINK_DEAD_CODES = (404, 410)
LINK_BLOCKED_NOTE = "trang web chặn kiểm tra tự động"


def check_link_alive(url: str):
    """Link check (URL/DOI resolver). 3B-4b task 2 — THREE states:
      True  : response < 400;
      False : the link is DEAD — 404, 410, or a connection error (DNS / connection refused) after 1 retry;
      None  : NOT checkable — 401, 403, 405, 418, 429, 5xx (a page blocking automated checks / overloaded), a timeout.
    Only False lowers VERIFIED to SUSPICIOUS; None doesn't.
    3B-5 task 0a: inside lookup_health_scope, a doi.org link connection error counts toward the "doi.org" source's health;
    once the source is "unavailable" -> no more calls, returns None (not checkable), not treated as a dead link."""
    health = current_lookup_health()
    is_doi = "doi.org/" in (url or "")
    if health is not None and is_doi and health.is_down(LINK_SOURCE):
        return None
    ok = _check_link_alive(url)
    if health is not None and is_doi:
        if ok is False and _LINK_CONN_ERROR.get():
            health.failure(LINK_SOURCE)
            if health.is_down(LINK_SOURCE):
                return None
        else:
            health.success(LINK_SOURCE)
    return ok


_LINK_CONN_ERROR = contextvars.ContextVar("link_conn_error", default=False)


def _check_link_alive(url: str):
    _LINK_CONN_ERROR.set(False)
    for attempt in range(2):
        try:
            resp = requests.head(url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
            if resp.status_code >= 400:
                resp = requests.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=True, stream=True)
            if resp.status_code < 400:
                return True
            return False if resp.status_code in LINK_DEAD_CODES else None
        except requests.exceptions.Timeout:
            return None
        except requests.exceptions.ConnectionError:
            if attempt == 0:
                time.sleep(1.0)
                continue
            _LINK_CONN_ERROR.set(True)
            return False
        except requests.RequestException:
            return None
    return False


# ---------------------------------------------------------------------------
# 2. API calls to find candidates -- CrossRef, arXiv, Google Scholar (SerpApi)
#    All 3 functions return THE SAME FORMAT: list[dict{title, abstract, doi, url, source}]
# ---------------------------------------------------------------------------

def _strip_jats_tags(raw_abstract: str) -> str:
    """CrossRef returns the abstract as JATS XML (<jats:p>...</jats:p>) -> strips the tags."""
    if not raw_abstract:
        return ""
    return re.sub(r"<[^>]+>", " ", raw_abstract)


# FIX bug L: the title extracted by citation_extractor.py (_extract_common_
# fields()) often STILL CONTAINS markdown italic/bold/code characters left over
# from the source .md (pymupdf4llm keeps "_..._", "*...*", "`...`" in the
# text) AND an edition suffix glued to the end of the title (e.g. "(3rd ed.)") -- sending
# this string AS IS as CrossRef's query.bibliographic LOWERS the quality of
# CrossRef's own relevance ranking (verified directly: the clean query
# "Bayesian data analysis Gelman" -> CrossRef returns the right book at #1, doi=
# 10.1201/9780429258480; the dirty query "_Bayesian data analysis_ . (3rd ed.)"
# -> CrossRef returns no correct candidate in rows=3 at all) -- causing many
# REAL sources (classic books: Gelman, Krippendorff, McElreath, Pearl...)
# to get a low fuzzy score/not be found, wrongly labelled "Fabricated source".
#
# THE FIX: only cleans the string USED TO SEND THE QUERY, NOT touching the stored
# citation["title"] (citation_extractor.py unchanged) -- separating
# "the title shown to the instructor" from "the title used to search the APIs".
# Safer than fixing it in _extract_common_fields(): if 1 title REALLY
# has "_"/"*"/"`" for another reason (rare, but not impossible), the viewer still
# sees the exact original -- only the query sent to the API is affected.
#
# A further survey of output/*.md (not just the 2 known cases) found: the leftover
# markdown junk in titles is NOT ONLY "_..._" (the style pymupdf4llm usually
# uses) but also "*...*" (some other .md files use this italic style, e.g.
# output.md) and "`...`" (backticks, seen in citations with a URL/code where the title
# was mis-extracted into it, e.g. 2609.12190v1.md) -- all 3 characters are removed, not
# just "_". Edition suffixes in the real data at hand ONLY appear as
# "(Nth ed.)" (e.g. "(3rd ed.)", "(2nd ed.)") -- the pattern below also covers
# variants without a period/with the full word "edition" just in case, but does NOT
# invent Roman-numeral forms since none appear in the real data.
_EDITION_SUFFIX_PATTERN = re.compile(
    r"\s*\.?\s*\(\s*\d+(?:st|nd|rd|th)?\s*ed(?:ition)?\.?\s*\)\s*\.?\s*$",
    re.IGNORECASE,
)


def _clean_search_query(title: str) -> str:
    """Cleans 1 title BEFORE using it as the query sent to CrossRef/arXiv/Google
    Scholar -- see FIX bug L above. ONLY used for the query, NOT changing the
    displayed citation["title"]."""
    q = title
    for ch in "_*`":
        q = q.replace(ch, "")
    q = _EDITION_SUFFIX_PATTERN.sub("", q)
    q = re.sub(r"\s+", " ", q).strip(" ,.")
    return q


# FIX bug M: after fix L (cleaning the query), the Gelman [32] case still didn't find
# the right candidate in rows=3 -- further investigation confirmed: a query with ONLY
# the title ("Bayesian data analysis") isn't enough for CrossRef to rank this book
# at the top; a query WITH the author name added ("Bayesian data analysis Gelman")
# finds the right book at #1 immediately (doi := 10.1201/9780429258480). So
# the FIRST author's surname is added to the query sent to CrossRef, keeping this
# step SEPARATE from _clean_search_query() (not stacked onto that function, since the 2
# purposes differ: one cleans junk characters, the other ADDS new information).
#
# IMPORTANT: ONLY applied to the query sent to CrossRef (query.bibliographic is a
# free-text search, and adding the author name helps it rank better -- verified
# directly). NOT applied to the query sent to arXiv: search_arxiv()
# uses "ti:\"...\"" -- a search on arXiv's SEPARATE title FIELD, so adding
# the author name to that string would be read as PART OF THE TITLE (not
# the author), skewing results instead of improving them -- a real regression
# risk ("au:" is the right field for authors on arXiv, but
# changing how the arXiv API is called is outside this fix's scope). Google Scholar
# (search_google_scholar()) is also NOT touched in this fix, kept
# as with bug L before -- out of scope as requested.
#
# FIX bug P: _extract_first_author_surname() (and the 3 recognition patterns) have
# MOVED TO citation_extractor.py -- the context_sentence fix needs to REUSE
# this very function to recognize author+year in the ESSAY BODY (APA-style citations)
# -- kept in 1 place to avoid duplicated code, imported back here.
def _first_year(*vals):
    for v in vals:
        m = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", str(v or ""))
        if m:
            return int(m.group(1))
    return None


def _crossref_item_to_candidate(it: dict):
    """1 Crossref record (/works or /works/{doi}) -> a candidate {title, abstract, doi, url, source, authors, year}.
    3A-2: authors = the surnames ("family") of person authors; organization authors (only "name") are skipped. year = the
    "issued" year (or published-print / published-online / created)."""
    cand_title = " ".join(it.get("title", []) or [])
    if not cand_title:
        return None
    authors = [a["family"] for a in (it.get("author") or []) if isinstance(a, dict) and a.get("family")]
    dates = [((it.get(k) or {}).get("date-parts") or [[None]])[0][0]
             for k in ("issued", "published-print", "published-online", "created")]
    years = sorted({y for y in (_first_year(d) for d in dates) if y})       # 3B-8 batch 2 (d): EVERY date field
    return {
        "title": cand_title,
        "abstract": _strip_jats_tags(it.get("abstract", "")).strip(),
        "doi": it.get("DOI"),
        "url": it.get("URL"),
        "source": "CrossRef",
        "authors": authors,
        "year": _first_year(*dates),
        "years": years,
        "type": it.get("type"),                       # 3B-4c: book / monograph / journal-article / book-chapter …
        # 3A-7 fix 1: for no-title entries (matched on journal / volume / first page instead of a title)
        "volume": it.get("volume"), "page": it.get("page"), "article_number": it.get("article-number"),
        "container": (it.get("container-title") or []) + (it.get("short-container-title") or []),
    }


def _parse_arxiv_entries(text: str) -> list:
    """An arXiv API Atom response -> candidates. 3A-2: authors = the last word of each <author><name> ("Ashish Vaswani" ->
    "Vaswani"); year = the first 4 digits of <published>."""
    candidates = []
    for entry in re.findall(r"<entry>(.*?)</entry>", text, re.DOTALL):
        t_match = re.search(r"<title>(.*?)</title>", entry, re.DOTALL)
        id_match = re.search(r"<id>(.*?)</id>", entry, re.DOTALL)
        summary_match = re.search(r"<summary>(.*?)</summary>", entry, re.DOTALL)
        pub_match = re.search(r"<published>(\d{4})", entry)
        if not t_match:
            continue
        names = [re.sub(r"\s+", " ", n).strip() for n in re.findall(r"<author>\s*<name>(.*?)</name>", entry, re.DOTALL)]
        candidates.append({
            "title": re.sub(r"\s+", " ", t_match.group(1)).strip(),
            "abstract": re.sub(r"\s+", " ", summary_match.group(1)).strip() if summary_match else "",
            "doi": None,
            "url": id_match.group(1).strip() if id_match else None,
            "source": "arXiv",
            "authors": [n.split()[-1] for n in names if n.split()],
            "year": int(pub_match.group(1)) if pub_match else None,
        })
    return candidates


def _scholar_authors_year(item: dict):
    """3A-2: the authors + year of 1 Google Scholar result (SerpApi, engine=google_scholar). Per SerpApi's published format:
    publication_info.summary = "J Smith, A Lee… - Journal name, 2019 - publisher" (given names ABBREVIATED + SURNAME,
    possibly truncated with "…"); publication_info.authors = [{"name": "J Smith", …}] only exists for authors with a Scholar
    profile. Surname = the LAST WORD of each name; taken from the part before the first " - " of the summary, adding names
    from authors if not already present. Year = the last year number in the summary's second part.

    2026-11-06 bug fix: Scholar sometimes misreads a PDF's page header and puts the JOURNAL NAME where the author goes, e.g.
    «N Computation - Neural Comput, 2016 - interactiveaudiolab.github.io» for «Long short-term memory» (Hochreiter &
    Schmidhuber 1997). Any «author» name matching the journal name in the second part (_scholar_name_is_venue) is dropped.
    If EVERY name is a journal name, the record was misread and its year can't be trusted either -> ([], None)."""
    info = item.get("publication_info") or {}
    summary = str(info.get("summary") or "")
    parts = re.split(r"\s+[-–]\s+", summary)
    venue = re.sub(r",?\s*(1[5-9]\d{2}|20\d{2})\s*$", "", parts[1]).strip(" …….,") if len(parts) > 1 else ""
    names = [n.strip(" …….") for n in parts[0].split(",")] if parts and parts[0] else []
    names += [a.get("name", "") for a in (info.get("authors") or []) if isinstance(a, dict)]
    surnames, venue_names = [], 0
    for n in names:
        toks = [t for t in re.split(r"\s+", n.replace("…", " ").strip()) if t]
        if len(toks) < 2:
            continue
        if _scholar_name_is_venue(toks, venue):
            venue_names += 1
            continue
        if toks[-1] not in surnames:
            surnames.append(toks[-1])
    if venue_names and not surnames:
        return [], None
    years = re.findall(r"\b(1[5-9]\d{2}|20\d{2})\b", parts[1] if len(parts) > 1 else "")
    return surnames, (int(years[-1]) if years else None)


def _scholar_name_is_venue(toks: list, venue: str) -> bool:
    """A Scholar «author» that is an abbreviated journal name: the same word count as the journal name, and in each word pair
    one side is a prefix of the other (case-insensitive; «N» ~ «Neural», «Computation» ~ «Comput»). Words that aren't
    initials must be >= 3 characters long on both sides, so a real person's name like «J Smith» doesn't match by mistake."""
    vt = [t for t in re.split(r"[\s.]+", venue) if t]
    if len(vt) != len(toks):
        return False
    for a, b in zip((t.lower().strip(".") for t in toks), (t.lower() for t in vt)):
        if not a or not (a.startswith(b) or b.startswith(a)):
            return False
        if len(a) > 1 and min(len(a), len(b)) < 3:
            return False
    return True


def lookup_crossref_doi(doi: str):
    """3A-2 task 3: looks up Crossref /works/{doi} DIRECTLY (cached, key "crossref_doi::<doi>"). -> a list of 0 or 1 candidate
    (DOI not on Crossref, 404, or a network error -> [])."""
    def _fetch():
        try:
            params = {"mailto": CONTACT_EMAIL} if _HAS_VALID_EMAIL else {}
            resp = _request_with_backoff(
                _crossref_limiter, "GET", f"{CROSSREF_API}/{quote(doi, safe='/:;()<>-._')}",
                params=params,
                headers={"User-Agent": f"CitationHallucinationChecker/1.0 (mailto:{CONTACT_EMAIL})"},
            )
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            cand = _crossref_item_to_candidate(resp.json().get("message", {}) or {})
            return [cand] if cand else []
        except (requests.RequestException, ValueError) as e:
            raise LookupUnavailable("CrossRef (DOI)", type(e).__name__) from e

    return _cached_search("crossref_doi", doi, _fetch)


# 3B-8 batch 2 (k): DOIs NOT registered by Crossref (DataCite: Zenodo 10.5281, figshare 10.6084, arXiv 10.48550, Dryad
# 10.5061, …) -> Crossref /works/{doi} returns 404. Resolved via doi.org (content negotiation, CSL-JSON) instead of Crossref.
DATACITE_DOI_PREFIXES = ("10.5281/", "10.6084/", "10.5061/", "10.17605/", "10.13140/", "10.34740/", "10.25384/")
ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(\d{4}\.\d{4,5})(v\d+)?$", re.IGNORECASE)
DOI_ORG_MIN_INTERVAL = _config.get("lookup.doi_org_min_interval_s")
_doiorg_limiter = _RateLimiter(DOI_ORG_MIN_INTERVAL)


def _csl_to_candidate(d: dict, doi: str):
    t = d.get("title")
    t = " ".join(t) if isinstance(t, list) else (t or "")
    if not t:
        return None
    years = []
    for k in ("issued", "published-print", "published-online", "created"):
        parts = ((d.get(k) or {}).get("date-parts") or [[None]])
        y = _first_year(parts[0][0] if parts and parts[0] else None)
        if y:
            years.append(y)
    return {"title": t, "abstract": _strip_jats_tags(d.get("abstract") or "").strip(), "doi": doi,
            "url": d.get("URL") or f"https://doi.org/{doi}", "source": "doi.org",
            "authors": _csl_surnames(d.get("author")),
            "year": years[0] if years else None, "years": sorted(set(years)),
            "type": {"dataset": "dataset", "article-journal": "journal-article", "paper-conference": "proceedings-article",
                     "book": "book", "chapter": "book-chapter", "report": "report"}.get(d.get("type"), d.get("type")),
            "volume": d.get("volume"), "page": d.get("page"), "article_number": d.get("number"),     # 3A-7 fix 1
            "container": [x for k in ("container-title", "container-title-short")
                          for x in ([d[k]] if isinstance(d.get(k), str) else (d.get(k) or []))]}


def _csl_surnames(authors) -> list:
    """Surnames from a CSL author list. DataCite (Zenodo…) often puts the FULL NAME in «family» («Qinjin Jia») or «literal»
    with no «given» -> takes the LAST WORD. With «given», «family» is the surname, kept as is."""
    out = []
    for a in authors or []:
        if not isinstance(a, dict):
            continue
        fam = (a.get("family") or "").strip()
        if fam and a.get("given"):
            out.append(fam)
            if " " in fam:                     # metadata with merged names («Terry Sejnowski» + given «R. Gorman»): add the last word
                out.append(fam.split()[-1])
        elif fam or a.get("literal"):
            toks = (fam or a.get("literal")).replace(",", " ").split()
            if toks:
                out.append(toks[-1])
    return out


def lookup_doi_csl(doi: str):
    """3B-8 batch 2 (k): resolves a DOI via https://doi.org/<doi> with Accept: application/vnd.citationstyles.csl+json
    (cached, key "doi_csl::<doi>"). 404 -> []; network error -> LookupUnavailable("doi.org (DOI)")."""
    def _fetch():
        try:
            resp = _request_with_backoff(_doiorg_limiter, "GET", f"https://doi.org/{doi}",
                                         headers={"Accept": "application/vnd.citationstyles.csl+json",
                                                  "User-Agent": f"CitationHallucinationChecker/1.0 (mailto:{CONTACT_EMAIL})"})
            if resp.status_code in (404, 410):
                return []
            resp.raise_for_status()
            cand = _csl_to_candidate(resp.json(), doi)
            return [cand] if cand else []
        except (requests.RequestException, ValueError) as e:
            raise LookupUnavailable("doi.org (DOI)", type(e).__name__) from e

    return _cached_search("doi_csl", doi, _fetch)


def lookup_arxiv_id(arxiv_id: str):
    """3A-2 task 3: looks up arXiv DIRECTLY by id (id_list=…; cached, key "arxiv_id::<id>", still through the 3-second
    _arxiv_limiter). -> a list of 0 or 1 candidate."""
    def _fetch():
        try:
            resp = _request_with_backoff(_arxiv_limiter, "GET", ARXIV_API,
                                         params={"id_list": arxiv_id, "max_results": 1},
                                         timeout=ARXIV_REQUEST_TIMEOUT, backoff=ARXIV_BACKOFF_S,
                                         retry_status=(429, 500, 502, 503, 504))
            resp.raise_for_status()
            return _parse_arxiv_entries(resp.text)[:1]
        except requests.RequestException as e:
            raise LookupUnavailable("arXiv (mã)", type(e).__name__) from e

    return _cached_search("arxiv_id", arxiv_id, _fetch)


def _norm_name(s: str) -> str:
    """Strips diacritics (including đ/Đ), lowercases, keeps only the letters a-z: "Trần" -> "tran", "O'Keefe" -> "okeefe"."""
    s = (s or "").replace("đ", "d").replace("Đ", "D")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return re.sub(r"[^a-z]", "", s.lower())


# 3A-7 (v2) fix 5 (verdict_rules.record_missing_author, a new key — the v1 thresholds are unchanged): a title-matching record
# with NO author is no longer enough for «Đã xác minh» (see the end of _verify_citation).
RECORD_MISSING_AUTHOR_RULE = _config.get("verdict_rules.record_missing_author")
AUTHOR_FUZZY_MIN = _config.get("verdict_rules.author_fuzzy_min")       # minimum rapidfuzz ratio to treat 2 surnames as one (typo / transliteration)
YEAR_TOLERANCE = _config.get("verdict_rules.year_tolerance")          # online version first, print version later


def compare_author_year(citation: dict, candidate: dict) -> dict:
    """3A-2 task 2B: compares the entry's first author and year with a candidate.
      author: True if the entry's first-author surname equals (after _norm_name) the surname of ANY of the candidate's
              authors, or rapidfuzz ratio >= 90; False if both sides have authors but they don't match; None if one side
              is missing / an organization.
      year:   True if |entry year - candidate year| <= 1; False if further apart; None if one side is missing or the entry is "n.d.".
    candidate_author = at most the candidate's first 3 surnames (a string), candidate_year = the candidate's year."""
    from rapidfuzz import fuzz
    cited_author = _cited_author(citation)
    cand_authors = [a for a in ((candidate or {}).get("authors") or []) if _norm_name(a)]
    cand_year = (candidate or {}).get("year")
    author = None
    a = _norm_name(cited_author)
    if a and cand_authors:
        author = any(a == _norm_name(x) or fuzz.ratio(a, _norm_name(x)) >= AUTHOR_FUZZY_MIN for x in cand_authors)
    cy = str(citation.get("year") or "")
    year = None
    # 3B-8 batch 2 (d): compares ±1 against EVERY year in the record (issued / published-print / published-online / created),
    # not just one — the online and print versions often differ in year.
    cand_years = [int(y) for y in ((candidate or {}).get("years") or []) if y] or ([int(cand_year)] if cand_year else [])
    if re.fullmatch(r"\d{4}", cy) and cand_years:
        year = any(abs(int(cy) - y) <= YEAR_TOLERANCE for y in cand_years)
    return {"author": author, "year": year,
            "candidate_author": ", ".join(cand_authors[:3]) or None, "candidate_year": cand_year}


def _cited_author(citation: dict):
    """The entry's first-author surname: the first_author field (from the repair-mode splitter) if present, else computed from raw."""
    return citation.get("first_author") if "first_author" in citation else first_author_surname(citation.get("raw"))


_NO_AUTHOR_YEAR = {"author": None, "year": None, "candidate_author": None, "candidate_year": None}


def _best_candidate(checker, title, candidates):
    return max(candidates, key=lambda c: checker.fuzzy_match_title(title, [c["title"]]).score)


def _pick_by_author_year(checker, title, citation, candidates):
    """3B-4b task 1: among candidates whose title matches (token_sort >= the 85 threshold, from EVERY source looked up), picks a
    candidate by author/year: both match > one matches > the rest (ties: fewer mismatched fields, then a better title match,
    then source order). Records WITHOUT authors (figures, tables, Crossref "components"…) are EXCLUDED from the author/year
    comparison — they still count for the title match; only used when no title-matching candidate has authors (then
    author/year = null). Consequence: rule C.3 (both wrong) only applies when NO candidate matches the author or the year;
    C.4 only when no candidate matches both. -> (candidate, author_year_match)."""
    scored = [(c, checker.fuzzy_match_title(title, [c["title"]]).strict_score) for c in candidates]
    matched = [(i, c, s) for i, (c, s) in enumerate(scored) if s >= checker.fuzzy_threshold / 100]
    comparable = []
    for i, c, s in matched:
        # 3B-8 batch 2 (d): records WITHOUT a person author (an organization author: «Publication manual of the APA») only
        # enter the comparison when the YEAR MATCHES — to prefer the edition matching the year when several records share a
        # name. Author-less records with a mismatched year (e.g. a same-named book chapter from another year) are still
        # excluded as before, so no spurious «year mismatch» arises.
        if c.get("authors") or (c.get("year") and compare_author_year(citation, c)["year"] is True):
            aym, note = _edition_relax(citation, c, compare_author_year(citation, c))
            comparable.append((i, c, s, aym, note))
    if comparable:
        def key(t):
            i, c, s, a, _n = t
            n_true = sum(1 for f in ("author", "year") if a[f] is True)
            n_false = sum(1 for f in ("author", "year") if a[f] is False)
            return (-n_true, n_false, -s, i)
        _i, best, _s, aym, note = min(comparable, key=key)
        return best, aym, note
    best = max((c for _i, c, _s in matched), key=lambda c: checker.fuzzy_match_title(title, [c["title"]]).score) \
        if matched else _best_candidate(checker, title, candidates)
    return best, dict(_NO_AUTHOR_YEAR), None


# 3B-4c task 2: edition signs in the cited entry, and the candidate's "book" types
_EDITION_MARKER = re.compile(r"\(\s*\d+\s*(?:st|nd|rd|th)\s+ed(?:ition)?\.?\s*\)|\bedition\b|\bấn\s+bản\b|\btái\s+bản\b",
                             re.IGNORECASE)
_BOOK_TYPES = {"book", "monograph", "edited-book", "reference-book"}


def _is_book(candidate: dict) -> bool:
    return str(candidate.get("type") or "").lower() in _BOOK_TYPES


# 3B-7b task 1: DOCUMENT TYPE — only used to block rule C.3 (BOTH author and year wrong -> HALLUCINATED) when a record shares
# the name but is a DIFFERENT type (e.g. citing a book, while the record is a same-named book review in a journal). The cited
# entry's type is inferred from the raw string in order: chapter > proceedings > book (edition signs) > article > book
# (a publisher, no journal/volume) > unknown.
_DOC_CHAPTER = (re.compile(r"\bIn\b[^()]{0,250}\((?:Eds?|Hrsg|Chủ biên|chủ biên)\.?\)", re.IGNORECASE),
                re.compile(r"\(\s*pp\.?\s*\d", re.IGNORECASE))
_DOC_PROCEEDINGS = re.compile(r"\bIn\s+Proceedings\b|\bProceedings\b|\bConference\b|\bFindings\s+of\b|\bSymposium\b|"
                              r"\bWorkshop\b|\bHội\s+nghị\b|\bKỷ\s+yếu\b", re.IGNORECASE)
_DOC_ARTICLE = re.compile(r",\s*\d+\s*\(\s*[\w\-–]+\s*\)|,\s*\d+\s*,\s*(?:pp?\.\s*)?\d+\s*[-–]\s*\d+|\bVol\.\s*\d",
                          re.IGNORECASE)
_DOC_PUBLISHER = re.compile(r"\b(?:Press|Publishing|Publishers?|Prentice\s+Hall|Wiley|McGraw[- ]Hill|Pearson|O['’]Reilly|"
                            r"Addison[- ]Wesley|Routledge|Springer|Elsevier|Cengage|Nxb\.?|NXB|Nhà\s+xuất\s+bản)\b")
# record type: Crossref `type`, Scholar `type` ("Book"), arXiv -> preprint
CANDIDATE_TYPE_CLASS = {
    "journal-article": "article", "book": "book", "monograph": "book", "edited-book": "book", "reference-book": "book",
    "book-set": "book", "book-series": "book", "book-chapter": "chapter", "book-section": "chapter",
    "book-part": "chapter", "reference-entry": "chapter", "proceedings-article": "proceedings",
    "proceedings": "proceedings", "posted-content": "preprint", "dissertation": "thesis", "report": "report",
}
# cited-entry type -> compatible record types (an article often also has a conference version / a preprint; Springer LNCS
# proceedings are book-chapters on Crossref). unknown on either side -> treated as compatible (not enough grounds to block C.3).
DOC_TYPE_COMPAT = {
    "book": {"book"},
    "chapter": {"chapter", "book"},
    "article": {"article", "proceedings", "preprint"},
    "proceedings": {"proceedings", "article", "preprint", "chapter"},
}
DOC_TYPE_VI = {"book": "sách", "chapter": "chương sách", "article": "bài báo tạp chí", "proceedings": "bài hội nghị",
               "preprint": "bản thảo (preprint)", "thesis": "luận văn", "report": "báo cáo", "unknown": "không rõ"}


def cited_doc_type(raw: str) -> str:
    raw = raw or ""
    if _DOC_CHAPTER[0].search(raw) and _DOC_CHAPTER[1].search(raw):
        return "chapter"
    if _DOC_PROCEEDINGS.search(raw):
        return "proceedings"
    if _EDITION_MARKER.search(raw):
        return "book"
    if _DOC_ARTICLE.search(raw):
        return "article"
    if _DOC_PUBLISHER.search(raw):
        return "book"
    return "unknown"


def candidate_doc_type(candidate: dict) -> str:
    t = str(candidate.get("type") or "").strip().lower()
    if t in CANDIDATE_TYPE_CLASS:
        return CANDIDATE_TYPE_CLASS[t]
    if (candidate.get("source") or "").startswith("arXiv"):
        return "preprint"
    return "unknown"


def doc_types_compatible(cited: str, candidate: str) -> bool:
    if cited == "unknown" or candidate == "unknown":
        return True
    return candidate in DOC_TYPE_COMPAT.get(cited, {cited})


# 3B-7b task 2: the REQUIRED SOURCES for concluding "not there" (NOT_FOUND / NEEDS_VERIFICATION) when a source failed.
# CrossRef is always required; with SERPAPI_KEY -> CrossRef + Google Scholar (arXiv only required for entries with an arXiv
# id or the word "arXiv"); without SERPAPI_KEY -> CrossRef + arXiv.
def required_lookup_sources(citation: dict) -> set:
    raw = citation.get("raw") or ""
    req = {"CrossRef", "Google Scholar" if SERPAPI_KEY else "arXiv"}
    if extract_arxiv_id(raw) or "arxiv" in raw.lower():
        req.add("arXiv")
    return req


# 3B-8 batch 2 (e): WEB / PRODUCT SOURCES — with a URL, NO DOI or arXiv id, and with «Retrieved / Accessed / (n.d.) /
# [Online] / truy cập», or an organization / product author («Anthropic. Claude code. https://…»). These are NOT compared
# with Crossref; only the link (and the page title) is checked.
_WEB_MARKERS = re.compile(r"\b(?:retrieved|accessed|truy\s+cập)\b|\(\s*n\.\s?d\.\s*\)|\[online\]|\bavailable\s*:", re.IGNORECASE)
_ORG_LEAD = re.compile(r"^\s*(?:\[\d+\]\s*)?([^,.()\[\]]{2,60})\.\s+\S")


def is_web_source(citation: dict) -> bool:
    raw = citation.get("raw") or ""
    if not citation.get("url") or citation.get("doi") or extract_arxiv_id(raw):
        return False
    if _WEB_MARKERS.search(raw):
        return True
    m = _ORG_LEAD.match(raw)
    return bool(m and first_author_surname(raw) is None and len(m.group(1).split()) <= 6)


_HTML_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_OG_TITLE = re.compile(r"<meta[^>]+property=[\"']og:title[\"'][^>]+content=[\"']([^\"']+)", re.IGNORECASE)


def fetch_page_title(url: str):
    """The page title (<title> and og:title) of the cited URL; unreadable -> None. Reads at most the first 300 KB."""
    import html as _html
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=True, stream=True,
                            headers={"User-Agent": f"CitationHallucinationChecker/1.0 (mailto:{CONTACT_EMAIL})"})
        if resp.status_code >= 400 or "html" not in (resp.headers.get("Content-Type") or "html").lower():
            return None
        body = resp.raw.read(300_000, decode_content=True) if hasattr(resp, "raw") and resp.raw is not None else b""
        text = body.decode(resp.encoding or "utf-8", errors="replace") if body else (resp.text or "")[:300_000]
    except Exception:
        return None
    titles = [_html.unescape(re.sub(r"\s+", " ", m).strip()) for m in
              ([x.group(1) for x in _HTML_TITLE.finditer(text)][:1] + [x.group(1) for x in _OG_TITLE.finditer(text)][:1])]
    return " | ".join(t for t in titles if t) or None


# 3B-8 batch 2 (j): entries with NO title (astrophysics style «Author, X. 2004, A&A, 414, 545»): a bare year (no parentheses)
# followed right away by «journal name, volume[, page]» — nothing to compare a name against.
_NO_TITLE_ENTRY = re.compile(
    r"(?:[A-Z]\.|\bal\.)\s*,?\s*(?:19|20)\d{2}[a-z]?,\s+(?P<venue>[A-Z][^,\"“”()]{1,90}?),\s*(?:Vol\.\s*)?[A-Z]?\d+[A-Za-z]?"
    r"(?:\s*,\s*[A-Za-z]?\d+[A-Za-z]?(?:\s*[-–]\s*\d+)?)?\s*(?:[.,;]|$)")


def is_no_title_entry(citation: dict) -> bool:
    if citation.get("no_title"):                 # 3A-7 fix 1: recognized by the splitter (repair mode)
        return True
    raw = (citation.get("raw") or "").strip()
    if YEAR_IN_PARENS.search(raw) or re.search(r"[\"“”]", raw) or citation.get("doi") or extract_arxiv_id(raw):
        return False
    return bool(_NO_TITLE_ENTRY.search(raw))


def _no_title_fields(citation: dict):
    """The splitter's fields for a no-title entry; for an entry not split in repair mode, parsed from raw. None if unknown."""
    nt = citation.get("no_title")
    return nt if isinstance(nt, dict) else no_title_fields(citation.get("raw") or "")


# 3A-7 fix 1: STRUCTURED Crossref lookup for a no-title entry with no DOI — the journal, volume, first page and year go into
# query.bibliographic, the first author(s) into query.author, the year ±1 into a filter. A record only counts when EVERY
# field matches (see _no_title_match); a source failure is LookupUnavailable (-> «Không kiểm được»), never an empty result.
NO_TITLE_STRUCTURED_ROWS = 10


def search_crossref_structured(fields: dict):
    year = int(fields["year"])
    query = " ".join(str(fields[k]) for k in ("journal", "volume", "first_page", "year"))
    author = " ".join((fields.get("authors") or [fields["first_author"]])[:2])

    def _fetch():
        try:
            params = {"query.bibliographic": query, "query.author": author, "rows": NO_TITLE_STRUCTURED_ROWS,
                      "filter": f"from-pub-date:{year - YEAR_TOLERANCE},until-pub-date:{year + YEAR_TOLERANCE}"}
            if _HAS_VALID_EMAIL:
                params["mailto"] = CONTACT_EMAIL
            resp = _request_with_backoff(_crossref_limiter, "GET", CROSSREF_API, params=params,
                                         headers={"User-Agent": f"CitationHallucinationChecker/1.0 (mailto:{CONTACT_EMAIL})"})
            resp.raise_for_status()
            items = resp.json().get("message", {}).get("items", [])
            return [c for c in (_crossref_item_to_candidate(it) for it in items) if c]
        except (requests.RequestException, ValueError) as e:
            raise LookupUnavailable("CrossRef", type(e).__name__) from e

    return _cached_search("crossref_struct@v1", f"{query} | {author}", _fetch)


_JOURNAL_STOP = {"of", "the", "and", "for", "in", "on", "de", "la", "des", "der", "und", "fur"}


def _journal_tokens(s: str) -> list:
    return [t for t in _norm_title(s).split() if t not in _JOURNAL_STOP]


def journal_matches(cited: str, record_names) -> bool:
    """The cited journal (often abbreviated: «Phys. Rev. B», «Surf. Interface Anal.») against the record's full / short names:
    every word of one is a prefix of a word of the other, in order («Surf Interface Anal» ↔ «Surface and Interface Analysis»;
    the cited «The European Physical Journal B: Condensed Matter …» ↔ the record's «The European Physical Journal B»)."""
    def covered(short, long):
        i = 0
        for tok in short:
            while i < len(long) and not long[i].startswith(tok):
                i += 1
            if i == len(long):
                return False
            i += 1
        return True
    c = _journal_tokens(cited)
    if not c:
        return False
    return any(covered(c, r) or covered(r, c) for r in (_journal_tokens(n) for n in record_names or []) if r)


def _page_matches(cited, record) -> bool:
    """The cited first page against the record's «page» («2-11») or article number («214418»); leading zeros ignored."""
    c = (str(cited or "")).strip().lstrip("0").lower()
    if not c:
        return False
    for v in (record.get("page"), record.get("article_number")):
        first = re.split(r"\s*[-–]\s*", str(v or "").strip())[0].lstrip("0").lower()
        if first and first == c:
            return True
    return False


def _no_title_match(citation: dict, fields: dict, cand: dict) -> dict:
    """Field-by-field comparison of a no-title entry with a record: True / False / None (one side missing)."""
    aym = compare_author_year(citation, cand)
    out = {"author": aym["author"], "year": aym["year"], "volume": None, "page": None, "journal": None,
           "candidate_author": aym["candidate_author"], "candidate_year": aym["candidate_year"]}
    if fields.get("volume") and cand.get("volume"):
        out["volume"] = str(fields["volume"]).lstrip("0") == str(cand["volume"]).strip().lstrip("0")
    if fields.get("first_page") and (cand.get("page") or cand.get("article_number")):
        out["page"] = _page_matches(fields["first_page"], cand)
    if fields.get("journal") and cand.get("container"):
        out["journal"] = journal_matches(fields["journal"], cand["container"])
    return out


def _plain(title: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", title or "").split())


_NO_TITLE_FIELD_VI = {"author": "tác giả đầu", "year": "năm", "volume": "tập", "page": "trang đầu", "journal": "tạp chí"}


def _verify_no_title(citation: dict, result: dict, _safe, failed_sources, ev):
    """3A-7 fix 1: an entry with NO title.
      with a DOI: the DOI record (Crossref, else doi.org) — author and year match, volume / page / journal not contradicted
                  -> VERIFIED; a record that contradicts a field -> NEEDS_VERIFICATION (no title to confirm it is another work)
      no DOI    : a structured Crossref lookup (journal, volume, first page, year, first author) — a record matching EVERY
                  field -> VERIFIED
      otherwise : UNVERIFIABLE — never NOT_FOUND / HALLUCINATED (nothing to compare a title against)."""
    fields = _no_title_fields(citation) or {}
    doi = (citation.get("doi") or "").strip()
    result.update(best_match=None, similarity=0.0, semantic_score=None, doc_types={"cited": "no_title", "candidate": None},
                  author_year_match=dict(_NO_AUTHOR_YEAR))
    cands, how = [], None
    if doi:
        how = "doi"
        if doi.lower().startswith(DATACITE_DOI_PREFIXES):
            cands = _safe("doi.org (DOI)", lookup_doi_csl, doi)
        else:
            cands = _safe("CrossRef (DOI)", lookup_crossref_doi, doi)
            if not cands and "CrossRef (DOI)" not in failed_sources:
                cands = _safe("doi.org (DOI)", lookup_doi_csl, doi)
        result["link_ok"] = True if cands else result.get("link_ok")
    elif all(fields.get(k) for k in ("journal", "volume", "first_page", "year", "first_author")):
        how = "structured"
        cands = _safe("CrossRef", search_crossref_structured, fields)
    if ev is not None:
        ev.update(path=f"no_title_{how or 'skip'}", n_candidates=len(cands), failed_sources=list(failed_sources))
    result["lookup_failed"] = bool(failed_sources)
    result["lookup_failed_sources"] = sorted({_health_key(x) for x in failed_sources})
    ok, best, best_m = None, None, None
    for c in cands:
        m = _no_title_match(citation, fields, c)
        good = (m["author"] is True and m["year"] is True and False not in (m["volume"], m["page"], m["journal"])
                and (how == "doi" or (m["volume"] is True and m["page"] is True and m["journal"] is not False)))
        if good:
            ok, best, best_m = True, c, m
            break
        if best is None:
            best, best_m = c, m
    explain_fields = (lambda m: ", ".join(f"{_NO_TITLE_FIELD_VI[k]} {'khớp' if m[k] else 'lệch'}"
                                          for k in ("author", "year", "journal", "volume", "page") if m[k] is not None))
    if ok:
        result.update(status="VERIFIED", best_match=_match_view(best), record_abstract=best.get("abstract") or "",
                      author_year_match={
            k: best_m[k] for k in ("author", "year", "candidate_author", "candidate_year")},
            explanation=f"Nguồn không có tiêu đề; đối chiếu theo {'DOI' if how == 'doi' else 'tạp chí, tập, trang đầu, năm, tác giả đầu'}"
                        f" với bản ghi {best['source']} «{_plain(best['title'])}»: {explain_fields(best_m)}.")
        return result
    if how == "doi" and best is not None:
        result.update(status="NEEDS_VERIFICATION", best_match=_match_view(best), record_abstract=best.get("abstract") or "",
                      author_year_match={
            k: best_m[k] for k in ("author", "year", "candidate_author", "candidate_year")},
            explanation=f"Nguồn không có tiêu đề; bản ghi của DOI ({best['source']} «{_plain(best['title'])}») không khớp đủ: "
                        f"{explain_fields(best_m) or 'không có trường nào để so'} — cần kiểm tay.")
        return result
    if failed_sources:
        why = f"{', '.join(failed_sources)} lỗi mạng hoặc dịch vụ — chưa kết luận; chạy lại khi có mạng"
    elif how == "structured":
        why = "tra Crossref theo tạp chí, tập, trang đầu, năm, tác giả đầu không ra bản ghi khớp đủ các trường"
    elif how == "doi":
        why = "DOI không có bản ghi trên Crossref / doi.org"
    else:
        why = "thiếu tạp chí, tập, trang đầu, năm hoặc tác giả đầu để tra theo cấu trúc"
    result.update(status="UNVERIFIABLE",
                  explanation=f"Nguồn không có tiêu đề để đối chiếu (dạng «tác giả, tạp chí, tập, trang»); {why}. Không kiểm "
                              "được tự động; cần kiểm tay theo tạp chí, tập và trang.")
    return result


YEAR_IN_PARENS = re.compile(r"\((?:19|20)\d{2}[a-z]?\)")


# 3B-8 batch 2 (l): the DOI record's name appears VERBATIM in the source string -> the title was mis-split, not «another work's DOI»
def _norm_title(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = unicodedata.normalize("NFKD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


TITLE_IN_RAW_MIN_LEN = 20


def record_title_in_raw(record_title: str, raw: str) -> bool:
    """The record name (normalized: HTML tags, diacritics, case and non-alphanumeric characters removed) lies ENTIRELY within
    the normalized source string. Names that are too short (< 20 characters) aren't considered — they collide by chance
    («Deep learning»)."""
    t, r = _norm_title(record_title), _norm_title(raw)
    return len(t) >= TITLE_IN_RAW_MIN_LEN and f" {t} " in f" {r} "


def _lookup_note(answered, skipped):
    return (f" (Đã tra: {', '.join(answered)}; {', '.join(skipped)} không trả lời — không bắt buộc với mục này.)"
            if skipped else "")


def _edition_relax(citation: dict, candidate: dict, aym: dict):
    """3B-4c task 2: BOOKS WITH SEVERAL EDITIONS — a year mismatch does NOT count as wrong (year = null, noting "ấn bản khác:
    <candidate year>") when the title already matches (the function is only called for candidates with token_sort >= 85),
    the author MATCHES, and: (a) the cited entry has an edition sign ("(3rd ed.)", "edition", "ấn bản", "tái bản"), OR
    (b) the candidate is a book (Crossref book/monograph…, Scholar "Book"). A wrong author -> no relaxing.
    -> (author_year_match, a note or None)."""
    if aym.get("author") is True and aym.get("year") is False and (
            _EDITION_MARKER.search(citation.get("raw") or "") or _is_book(candidate)):
        return dict(aym, year=None), f"ấn bản khác: {aym.get('candidate_year')}"
    return aym, None


def _calc_note(title_result) -> str:
    """3B-4b task 3: states how the title match was computed in the reason."""
    if title_result.score > title_result.strict_score:
        return (f" (Cách tính: token_sort_ratio {title_result.strict_score:.0%}; nới bằng partial_ratio lên "
                f"{title_result.score:.0%} vì tiêu đề trích ngắn hơn tiêu đề ứng viên, hoặc chỉ khác phần phụ đề.)")
    return (f" (Cách tính: token_sort_ratio {title_result.strict_score:.0%}; không nới bằng partial_ratio — chỉ nới khi "
            "tiêu đề trích ngắn hơn tiêu đề ứng viên.)")


def _match_view(c: dict) -> dict:
    return {"title": c["title"], "source": c["source"], "url": c.get("url")}


def search_crossref(title: str, rows: int = 8):
    """Searches CrossRef for papers by title (cached -- see _cached_search).
    Automatically throttled to the current rate limit + retried on 429/503.

    FIX bug M: rows raised from 3 -> 8 -- confirmed directly in the code right
    below: rows is just 1 value in the `params` of EXACTLY 1 call to
    `_request_with_backoff()` (1 single HTTP request) -- raising rows does NOT
    increase the number of requests/second sent, only the NUMBER of results returned
    in the SAME response, so the rate-limit risk doesn't change (still throttled
    through _crossref_limiter exactly as before). The same logic applies to
    search_arxiv()/search_google_scholar() below."""
    def _fetch():
        try:
            params = {"query.bibliographic": title, "rows": rows}
            if _HAS_VALID_EMAIL:
                params["mailto"] = CONTACT_EMAIL  # joins the "polite pool" -> a higher rate limit
            resp = _request_with_backoff(
                _crossref_limiter, "GET", CROSSREF_API,
                params=params,
                headers={"User-Agent": f"CitationHallucinationChecker/1.0 (mailto:{CONTACT_EMAIL})"},
            )
            resp.raise_for_status()
            items = resp.json().get("message", {}).get("items", [])
            return [c for c in (_crossref_item_to_candidate(it) for it in items) if c]
        except (requests.RequestException, ValueError) as e:
            raise LookupUnavailable("CrossRef", type(e).__name__) from e

    return _cached_search(CACHE_SOURCE_CROSSREF, title, _fetch)


def search_arxiv(title: str, max_results: int = 8):
    """Searches arXiv for papers by title (cached -- see _cached_search).
    Throttled to at least 3 seconds/request, exactly per arXiv's Terms of Use.

    FIX bug M: max_results raised 3 -> 8 -- still EXACTLY 1 request per call (see
    _request_with_backoff() right below), only the response size changes, not the
    call frequency -- no effect on the 3s/request rate limit throttled
    through _arxiv_limiter."""
    def _fetch():
        try:
            resp = _request_with_backoff(
                _arxiv_limiter, "GET", ARXIV_API,
                params={"search_query": f'ti:"{title}"', "max_results": max_results},
                timeout=ARXIV_REQUEST_TIMEOUT, backoff=ARXIV_BACKOFF_S, retry_status=(429, 500, 502, 503, 504),
            )
            resp.raise_for_status()
            return _parse_arxiv_entries(resp.text)
        except requests.RequestException as e:
            raise LookupUnavailable("arXiv", type(e).__name__) from e

    return _cached_search(CACHE_SOURCE_ARXIV, title, _fetch)


def search_google_scholar(title: str, num_results: int = 8):
    """
    Searches Google Scholar via SerpApi by title (CACHED -- see
    _cached_search). This is the most important source to cache because SerpApi counts
    quota in CALLS/MONTH, not per second like CrossRef/arXiv.

    FIX bug M: num_results raised 3 -> 8 -- still EXACTLY 1 request per call (see
    below), and SerpApi counts quota per CALL (noted above), not
    per result count -- raising num_results costs no extra quota.

    Adds coverage for books, theses, technical reports, regional journals --
    source types that CrossRef (DOIs only) and arXiv (only CS/Math/Physics
    preprints) can't catch.

    NOTE: Google Scholar doesn't return a full "abstract", only a "snippet"
    (a short ~2-3 line excerpt) -- assigned to the "abstract" field for format
    compatibility, but much shorter than a real abstract from CrossRef/arXiv,
    so semantic_match() in the next step is less reliable with this source
    (see how verify_citation() handles this case separately below).
    """
    if not SERPAPI_KEY:
        return []  # no key configured -> silently skip this source, no error raised

    def _fetch():
        try:
            _serpapi_limiter.wait()
            resp = requests.get(
                SERPAPI_ENDPOINT,
                params={
                    "engine": "google_scholar",
                    "q": title,
                    "api_key": SERPAPI_KEY,
                    "hl": "en",
                    "num": num_results,
                },
                timeout=SERPAPI_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()

            if data.get("search_metadata", {}).get("status") != "Success":
                raise LookupUnavailable("Google Scholar", str(data.get("error") or "status != Success")[:80])

            candidates = []
            for item in data.get("organic_results", [])[:num_results]:
                cand_title = item.get("title", "")
                if not cand_title:
                    continue
                authors, year = _scholar_authors_year(item)
                candidates.append({
                    "title": cand_title,
                    "abstract": item.get("snippet", ""),
                    "doi": None,
                    "url": item.get("link"),
                    "source": "Google Scholar",
                    "authors": authors,
                    "year": year,
                    "type": item.get("type"),             # 3B-4c: SerpApi writes "Book" for [BOOK] results
                })
            return candidates
        except (requests.RequestException, KeyError, ValueError) as e:
            raise LookupUnavailable("Google Scholar", type(e).__name__) from e

    return _cached_search("google_scholar", title, _fetch)


def search_web(query: str, num_results: int = 5):
    """
    A PLAIN web search (not limited to academia) via SerpApi -- used by
    knowledge_base.py to look up background content about 1 term/technology
    (e.g. "Apache Kafka", "AI agent", "GDPR compliance"), NOT to verify
    citations like search_google_scholar(). Reuses the existing
    cache/rate-limit/key-check infrastructure as is -- only switching the engine from "google_scholar"
    to "google", with the returned fields renamed for the context (no DOI).

    Returns: list[dict] {title, snippet, url, source}.
    """
    if not SERPAPI_KEY:
        return []  # no key configured -> silently skip, no error raised

    def _fetch():
        try:
            _serpapi_limiter.wait()
            resp = requests.get(
                SERPAPI_ENDPOINT,
                params={
                    "engine": "google",
                    "q": query,
                    "api_key": SERPAPI_KEY,
                    "hl": "en",
                    "num": num_results,
                },
                timeout=SERPAPI_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()

            if data.get("search_metadata", {}).get("status") != "Success":
                return []

            results = []
            for item in data.get("organic_results", [])[:num_results]:
                title = item.get("title", "")
                if not title:
                    continue
                results.append({
                    "title": title,
                    "snippet": item.get("snippet", ""),
                    "url": item.get("link"),
                    "source": "Google Web Search",
                })
            return results
        except requests.RequestException:
            return []
        except (KeyError, ValueError):
            return []

    return _cached_search("web", query, _fetch)


# ---------------------------------------------------------------------------
# 3. Verifying 1 citation
# ---------------------------------------------------------------------------

def _verify_web_source(checker, citation, result, title, link_ok):
    """3B-8 batch 2 (e): web / product sources — NOT compared with Crossref; only the link and the page title are checked.
      live link + matching page title (loose match >= the 85 confirmation threshold)  -> VERIFIED
      live link, page title doesn't match / unreadable                                 -> NEEDS_VERIFICATION
      link not checkable (automated checks blocked, timeout, error)                    -> UNVERIFIABLE
      dead link (404 / 410 / no connection)                                            -> SUSPICIOUS"""
    url = citation.get("url")
    result.update(best_match=None, similarity=0.0, semantic_score=None, doc_types={"cited": "web", "candidate": None},
                  author_year_match=dict(_NO_AUTHOR_YEAR))
    if link_ok is False:
        result.update(status="SUSPICIOUS", explanation=f"Nguồn web: liên kết được trích không mở được (trang không tồn tại "
                                                       f"hoặc không kết nối được): {url}. Cần kiểm tay.")
        return result
    if link_ok is None:
        result.update(status="UNVERIFIABLE", explanation=f"Nguồn web: không kiểm được liên kết {url} ("
                                                         f"{LINK_BLOCKED_NOTE} hoặc quá thời gian) — chưa kết luận.")
        return result
    page_title = fetch_page_title(url)
    result["page_title"] = page_title
    if page_title:
        tr = checker.fuzzy_match_title(title, [page_title])
        result["similarity"] = tr.strict_score
        if tr.score >= checker.fuzzy_threshold / 100:
            result.update(status="VERIFIED", best_match={"title": page_title, "source": "web", "url": url},
                          explanation=f"Nguồn web: liên kết mở được và tiêu đề trang khớp ({tr.score:.0%}): «{page_title}».")
            return result
        result.update(status="NEEDS_VERIFICATION", best_match={"title": page_title, "source": "web", "url": url},
                      explanation=f"Nguồn web: liên kết mở được nhưng tiêu đề trang chỉ khớp {tr.score:.0%} («{page_title}»)"
                                  " — cần kiểm tay.")
        return result
    result.update(status="NEEDS_VERIFICATION",
                  explanation=f"Nguồn web: liên kết mở được nhưng không đọc được tiêu đề trang ({url}) — cần kiểm tay.")
    return result


# 3A-6: EVIDENCE LOGGING ONLY FOR EVALUATION (ablation). OFF by default (None) -> verify_citation runs exactly as before,
# logging nothing. Enabled with `with eval_evidence_log() as log:`; each verify_citation call writes one dict to
# log.records (the branch taken, t, p, a, y, d, l, the best candidate, failed / tripped sources, document type, status).
# skip_doi_rule=True (only for computing the variant without the DOI rule, run separately) -> a DOI belonging to another
# work does NOT conclude «Bịa» but carries on like an entry with no matching DOI record.
EVAL_EVIDENCE_LOG = contextvars.ContextVar("eval_evidence_log", default=None)


class eval_evidence_log:
    def __init__(self, skip_doi_rule: bool = False):
        self.records = []
        self.skip_doi_rule = skip_doi_rule

    def __enter__(self):
        self._token = EVAL_EVIDENCE_LOG.set(self)
        return self

    def __exit__(self, *exc):
        EVAL_EVIDENCE_LOG.reset(self._token)
        return False


def _ev_candidate(c):
    if not c:
        return None
    return {"title": c.get("title"), "source": c.get("source"), "year": c.get("year"),
            "first_author": (c.get("authors") or [None])[0], "doc_type": candidate_doc_type(c)}


def verify_citation(citation: dict, checker: TextSimilarityChecker, use_crossref: bool = True) -> dict:
    log = EVAL_EVIDENCE_LOG.get()
    if log is None:
        return _verify_citation(citation, checker, use_crossref)
    health = current_lookup_health()
    ev = {"raw": citation.get("raw"), "title": citation.get("title"), "down_at_start": health.down_list() if health else [],
          "web": bool(use_crossref and is_web_source(citation)), "cited_doc_type": cited_doc_type(citation.get("raw"))}
    try:
        result = _verify_citation(citation, checker, use_crossref, ev, log.skip_doi_rule)
    except Exception as e:
        ev.update(status="ERROR", error=type(e).__name__)
        log.records.append(ev)
        raise
    ev.update(status=result.get("status"), similarity=result.get("similarity"),
              down_at_end=health.down_list() if health else [])
    log.records.append(ev)
    return result


def _verify_citation(citation: dict, checker: TextSimilarityChecker, use_crossref: bool = True, ev: dict = None,
                     skip_doi_rule: bool = False) -> dict:
    """
    Input:
        citation: a dict from citation_extractor.py (raw, title, year, doi, url, id)
        checker : a TextSimilarityChecker instance (model loaded once, reused
                  for the whole citation list so it isn't reloaded)
    Output: the citation dict, extended with:
        - best_match: {title, source, url} or None
        - similarity: the title-match score (0-1, from fuzzy_match_title)
        - semantic_score: the content semantic-match score (0-1) or None if
          there's no abstract to compare
        - status: VERIFIED / SUSPICIOUS / HALLUCINATED
        - link_ok: True/False/None (None if there's no link to check)
        - explanation: a short explanation (in Vietnamese) for the instructor
    """
    result = dict(citation)
    title = (citation.get("title") or "").strip()

    # FIX bug P: this line USED TO BE "citation.get("context_sentence")
    # or title" -- since NOWHERE in the pipeline (app.py,
    # citation_extractor.py) ever SET the "context_sentence" field, this line
    # ALWAYS fell back to the title, making Step D (semantic match) silently compare
    # the TITLE with the abstract instead of the REAL citing sentence in the essay body --
    # a fundamentally wrong assessment (a title is usually a close summary of the abstract,
    # "matching" artificially, missing the case of citing the right source but
    # MISREPRESENTING ITS CONTENT). app.py now calls find_context_sentence()
    # and sets this field correctly BEFORE calling verify_all() -- None if no
    # citation marker is found in the body.
    #
    # There's NO implicit fallback to the title anymore -- if context_sentence is
    # None, Step D is SKIPPED entirely (semantic_score = None + a separate note
    # "khong tim thay trich dan trong than bai", NOT wrongly computed with the
    # title). See the separate branch in Step D below.
    cited_sentence = citation.get("context_sentence")

    failed_sources = []
    health = current_lookup_health()

    def _safe(source, fn, *args):
        """3B-4d: a lookup source failed -> records the source name, treated as no candidates from that source yet (NOT
        concluding "not there"). 3B-5 task 0a: a source already "unavailable" in this job -> not called, recorded like a
        failed source."""
        if health is not None and health.is_down(source):
            failed_sources.append(source)
            return []
        try:
            out = fn(*args)
        except LookupUnavailable as e:
            failed_sources.append(e.source)
            if health is not None:
                health.failure(e.source)
            return []
        if health is not None:
            health.success(source)
        return out

    # 3B-8 batch 2 (j): an entry with no title -> never «Không tìm thấy» / «Bịa». 3A-7 fix 1: checked BEFORE the empty-title
    # branch (the splitter now leaves the title empty for these); with lookup on, looked up by DOI or by journal / volume /
    # page (_verify_no_title); lookup off -> «Không kiểm được» as before.
    if is_no_title_entry(citation):
        result.update(link_ok=None, checked_url=None)
        if use_crossref and _no_title_fields(citation):
            if ev is not None:
                ev["path"] = "no_title"
            return _verify_no_title(citation, result, _safe, failed_sources, ev)
        if ev is not None:
            ev["path"] = "no_title"
        result.update(best_match=None, similarity=0.0, semantic_score=None,
                      status="UNVERIFIABLE", doc_types={"cited": "no_title", "candidate": None},
                      explanation="Nguồn không có tiêu đề để đối chiếu (dạng «tác giả, năm, tạp chí, tập, trang») — không "
                                  "kiểm được tự động; cần kiểm tay theo tạp chí, tập và trang.")
        return result

    # FIX Bug E: an empty title (citation_extractor.py's fallback heuristic sometimes
    # can't extract a title) -> the APIs are NOT called with an empty query, since
    # CrossRef/arXiv may return random/popular results for an empty
    # query, leading to a wrong match and a fake VERIFIED status.
    if not title:
        if ev is not None:
            ev["path"] = "empty_title"
        result.update(
            best_match=None,
            similarity=0.0,
            semantic_score=None,
            link_ok=None,
            checked_url=None,
            status="UNVERIFIABLE",
            explanation="Could not extract a title from this citation (possibly due to "
                        "non-standard citation formatting) -- cannot look it up "
                        "automatically; needs manual review by the instructor.",
        )
        return result

    # --- Step A: Link validation ---  (2F-1 task 3: lookup off -> NO network calls, including doi.org/URL)
    # 3B-4b task 2: an entry with a DOI -> look up Crossref /works/{doi} FIRST; if there's a record, the DOI exists (link_ok =
    # True), no need for doi.org to return 200 (many publishers block automated checks). The record is reused for rule C.2 below.
    link_ok = None
    check_url = None
    doi_records = []
    if citation.get("doi"):
        check_url = f"https://doi.org/{citation['doi']}"
    elif citation.get("url"):
        check_url = citation["url"]
    doi_arxiv_id = None
    if use_crossref and citation.get("doi") and title:
        _doi = citation["doi"].strip()
        _m = ARXIV_DOI.match(_doi)
        if _m:
            doi_arxiv_id = _m.group(1)                  # 3B-8 batch 2 (k): an arXiv DOI -> look up arXiv by id (below)
        elif _doi.lower().startswith(DATACITE_DOI_PREFIXES):
            doi_records = _safe("doi.org (DOI)", lookup_doi_csl, _doi)
        else:
            doi_records = _safe("CrossRef (DOI)", lookup_crossref_doi, _doi)
            if not doi_records and "CrossRef (DOI)" not in failed_sources:
                doi_records = _safe("doi.org (DOI)", lookup_doi_csl, _doi)       # not on Crossref -> doi.org
    if check_url and use_crossref:
        link_ok = True if doi_records else check_link_alive(check_url)
    result["link_ok"] = link_ok
    result["checked_url"] = check_url if use_crossref else None
    result["link_note"] = LINK_BLOCKED_NOTE if (use_crossref and check_url and link_ok is None) else None
    if ev is not None:
        ev.update(l=link_ok, has_doi=bool(citation.get("doi")), n_doi_records=len(doi_records), d=None)

    # use_crossref=False (task 7, round "2A-2b"): turns off ALL of steps B/C/D -- the "existence" component becomes "not checkable"
    # (quality_score.existence_score() maps UNVERIFIABLE -> None, automatically excluded from the score, exactly as required:
    # "not counted in the score"). search_crossref/search_arxiv/search_google_scholar aren't called -- nothing is sent out for lookup.
    if use_crossref and is_web_source(citation):
        if ev is not None:
            ev["path"] = "web"
        return _verify_web_source(checker, citation, result, title, link_ok)

    if not use_crossref:
        if ev is not None:
            ev["path"] = "offline"
        result.update(
            best_match=None,
            similarity=0.0,
            semantic_score=None,
            status="UNVERIFIABLE",
            explanation="Đã tắt tra cứu trực tuyến theo lựa chọn của người dùng -- không kiểm được nguồn này có tồn "
                        "tại thật hay không, không so khớp nội dung với nguồn, không kiểm link DOI/URL (khác với "
                        "trường hợp không trích được tiêu đề).",
        )
        return result

    # --- Step B: API calls to find candidates (3 sources) ---
    # FIX bug L: uses the cleaned query_title (markdown "_"/"*"/"`" +
    # edition suffix removed) instead of the raw title -- see _clean_search_query()
    # above. "title" (the original variable) stays unchanged, used for fuzzy_match_title()
    # below and everywhere it's displayed -- NOT changed.
    query_title = _clean_search_query(title)

    # FIX bug M: the query sent to CROSSREF (CrossRef only -- see the explanation at
    # _extract_first_author_surname() for why it's NOT applied to arXiv) gets the
    # first author's surname added if it can be recognized with confidence -- improving
    # CrossRef's relevance ranking, verified directly (the Gelman case:
    # "Bayesian data analysis" didn't find the right book in the top results; "Bayesian
    # data analysis Gelman" found it at #1 right away). If the author can't be
    # recognized (None) -> crossref_query == query_title, exactly the bug-L behavior
    # before, with no change/extra risk for that case.
    author_surname = _extract_first_author_surname(citation.get("raw") or "")
    crossref_query = f"{query_title} {author_surname}" if author_surname else query_title
    result["author_year_match"] = dict(_NO_AUTHOR_YEAR)

    # --- 3A-2 task 3: look up DIRECTLY by identifier BEFORE searching by title ---
    # A by-id record whose title matches (token_sort >= 85) -> used as the ONLY candidate, NO title search anymore;
    # a moderate match (60-85) -> added to the candidate list, and the title search still runs.
    id_candidates, direct = [], None
    doi = citation.get("doi")
    if doi:
        for rec in doi_records:
            ts = checker.fuzzy_match_title(title, [rec["title"]]).strict_score
            if ts < checker.needs_verification_threshold / 100 and record_title_in_raw(rec["title"], citation.get("raw")):
                # 3B-8 batch 2 (l): the DOI record's name appears verbatim in the source string -> a title-SPLITTING error,
                # not another work's DOI: the record name is used as the title for further comparison, NOT concluding «Bịa».
                result["title_parsed"], title = title, rec["title"]
                result["title"] = rec["title"]
                result["title_note"] = "tiêu đề tách sai; dùng tên bản ghi DOI (có nguyên văn trong mục trích)"
                ts = checker.fuzzy_match_title(title, [rec["title"]]).strict_score
            if ev is not None:
                ev.setdefault("doi_records", []).append(dict(_ev_candidate(rec), t=ts))
                ev["d"] = 0 if ts < checker.needs_verification_threshold / 100 else 1
            if ts < checker.needs_verification_threshold / 100 and skip_doi_rule:
                id_candidates.append(rec)       # 3A-6, evaluation only: skip rule C.2, carry on with the title search
                continue
            if ts < checker.needs_verification_threshold / 100:
                # 3A-2 rule C.2: the DOI resolves but belongs to a DIFFERENT work -> evidence of misattribution
                if ev is not None:
                    _aym = compare_author_year(citation, rec)
                    ev.update(path="doi_other_work", a=_aym["author"], y=_aym["year"])
                result.update(
                    best_match=_match_view(rec),
                    similarity=ts,
                    semantic_score=None,
                    status="HALLUCINATED",
                    explanation=f"DOI thuộc về công trình khác: {rec['title']}",
                    author_year_match=compare_author_year(citation, rec),
                )
                return result
            id_candidates.append(rec)
            if ts >= checker.fuzzy_threshold / 100 and rec.get("authors"):     # 3B-4b: must have authors to be used on its own
                direct = rec
    arxiv_id = (doi_arxiv_id or extract_arxiv_id(citation.get("raw") or "")) if direct is None else None
    if arxiv_id:
        for rec in _safe("arXiv (mã)", lookup_arxiv_id, arxiv_id):
            id_candidates.append(rec)
            if (checker.fuzzy_match_title(title, [rec["title"]]).strict_score >= checker.fuzzy_threshold / 100
                    and rec.get("authors")):
                direct = rec

    if direct is not None:
        candidates = [direct]
    else:
        candidates = id_candidates + (
            _safe("CrossRef", search_crossref, crossref_query) + _safe("arXiv", search_arxiv, query_title)
            + _safe("Google Scholar", search_google_scholar, query_title)
        )
    result["lookup_failed"] = bool(failed_sources)
    result["lookup_failed_sources"] = sorted({_health_key(x) for x in failed_sources})      # 3A-7 fix 4 (final pass)
    # 3B-7b task 2: only a REQUIRED source failing blocks a "not there" conclusion; a non-required source failing -> conclude + note
    _failed_keys = {_health_key(s) for s in failed_sources}
    _required = required_lookup_sources(citation)
    missing_required = sorted(_failed_keys & _required)
    _queried = ["CrossRef", "arXiv"] + (["Google Scholar"] if SERPAPI_KEY else [])
    lookup_note = _lookup_note([s for s in _queried if s not in _failed_keys], sorted(_failed_keys - _required))
    if ev is not None:
        ev.update(direct=direct is not None, n_candidates=len(candidates), failed_sources=list(failed_sources),
                  missing_required=missing_required, sources=sorted({c.get("source") for c in candidates}))

    if not candidates and ev is not None:
        ev["path"] = "no_candidates"
    if missing_required and not candidates:
        # 3B-4d: a lookup source failed and there are no candidates -> NO conclusion yet (not NOT_FOUND)
        result.update(best_match=None, similarity=0.0, semantic_score=None, status="UNVERIFIABLE",
                      explanation=f"Không tra cứu được ({', '.join(failed_sources)} lỗi mạng hoặc dịch vụ) — chưa kết "
                                  "luận; chạy lại khi có mạng.")
        return result

    if not candidates:
        # 3A-2 rule C.1: NOT found != fabricated (books, Vietnamese documents, legal documents often aren't in these 3
        # sources) -> NOT_FOUND, needs a manual check.
        result.update(
            best_match=None,
            similarity=0.0,
            semantic_score=None,
            status="NOT_FOUND",
            explanation="Không tìm thấy bản ghi nào trên CrossRef/arXiv/Google Scholar cho tiêu đề này. Không tìm thấy "
                        "KHÔNG có nghĩa là bịa — sách, tài liệu tiếng Việt, văn bản pháp luật, tạp chí khu vực thường "
                        "không có trên 3 nguồn này. Cần kiểm tay (DOI, tác giả, nơi xuất bản)." + lookup_note,
        )
        return result

    # --- Step C: TITLE matching with TextSimilarityChecker ---
    candidate_titles = [c["title"] for c in candidates]
    title_result = checker.fuzzy_match_title(title, candidate_titles)
    if ev is not None:
        from rapidfuzz import fuzz as _fz
        _closest = _best_candidate(checker, title, candidates)
        ev.update(t=title_result.strict_score, p=title_result.score, best=_ev_candidate(_closest),
                  p_partial=round(_fz.partial_ratio(title.lower(), _closest["title"].lower()) / 100, 3),
                  path="title_match" if title_result.is_match else "title_no_match")

    # FIX: the hard 85% threshold (title_result.is_match) used to label HALLUCINATED
    # ("fabricated source") EVERY case below 85%, even a small difference (a missing
    # subtitle, a missing author -- very common when people/AI write
    # references, NOT the same as fabrication) was condemned like a case
    # where nothing at all was found. Pure fuzzy string matching easily
    # "over-penalizes" such small differences -- a "needs manual verification"
    # buffer zone (60-85%) is added instead of jumping straight from VERIFIED to HALLUCINATED,
    # HALLUCINATED only being assigned when the score is REALLY low (<60%, almost
    # certainly not the same paper).
    # FIX bug S: result["similarity"] (shown at the top of the evidence card, next to
    # the status badge) MUST ALWAYS be strict_score (the pure token_sort_ratio
    # -- the very basis of is_match/the 85% VERIFIED threshold), NOT
    # title_result.score (which may have been loosened by partial_ratio per bug N,
    # only used internally for the 60% NEEDS_VERIFICATION threshold). Before the fix: both
    # numbers were assigned to the same "similarity" field, causing a real display
    # contradiction -- e.g. citation [7] Benjamini & Hochberg (1706.00933v7.md) showed
    # "Similarity: 100.0%" (from .score, pushed up by partial_ratio) next to
    # the NEEDS_VERIFICATION status, while strict_score (the REAL basis deciding it
    # wasn't VERIFIED) was only 80.9%. Guarantees the invariant: status ==
    # VERIFIED <=> displayed similarity >= 85% (since is_match is computed
    # DIRECTLY from strict_score >= 85%).
    if not title_result.is_match:
        closest = _best_candidate(checker, title, candidates)          # 3A-2 task 2E: the card records the closest candidate
        result["author_year_match"] = compare_author_year(citation, closest)
        if missing_required:
            # 3B-4d: a REQUIRED source failed -> the right record may be in that source -> no conclusion yet (3B-7b: required sources only)
            result.update(best_match=_match_view(closest), similarity=title_result.strict_score, semantic_score=None,
                          status="UNVERIFIABLE",
                          explanation=f"Không tra cứu đủ ({', '.join(failed_sources)} lỗi mạng hoặc dịch vụ); các nguồn "
                                      f"còn lại chỉ có ứng viên khớp {title_result.strict_score:.0%} — chưa kết luận; "
                                      "chạy lại khi có mạng.")
            return result
        if title_result.score >= checker.needs_verification_threshold / 100:
            result.update(
                best_match=_match_view(closest),
                record_abstract=closest.get("abstract") or "",     # 3F round 2b (display only)
                similarity=title_result.strict_score,
                semantic_score=None,
                status="NEEDS_VERIFICATION",
                explanation="The cited title matches a real paper found only "
                             f"{title_result.strict_score:.0%} exactly (below the 85% auto-confirm "
                             f"threshold), but a looser comparison reaches {title_result.score:.0%} -- "
                             "the difference could just be a shortened title (missing subtitle), a "
                             "missing/extra author name, or another minor formatting issue, NOT "
                             "necessarily fabrication. Check the DOI/author name/page number "
                             "manually before deciding." + _calc_note(title_result) + lookup_note,
            )
        else:
            # 3A-2 rule C.1: the best candidate still has a mismatched title (< 60) -> NOT_FOUND (previously HALLUCINATED)
            result.update(
                best_match=_match_view(closest),
                similarity=title_result.strict_score,
                semantic_score=None,
                status="NOT_FOUND",
                explanation="Không tìm thấy bản ghi khớp tiêu đề: ứng viên gần nhất chỉ khớp "
                            f"{title_result.strict_score:.0%} (\"{closest['title']}\", {closest['source']}). Không tìm "
                            "thấy KHÔNG có nghĩa là bịa — cần kiểm tay (DOI, tác giả, nơi xuất bản)." + _calc_note(title_result)
                            + lookup_note,
            )
        return result

    # 3B-4b task 1: picks the candidate by BOTH author/year among the title-matching candidates (token_sort >= 85) from EVERY source
    best_match, aym, edition_note = _pick_by_author_year(checker, title, citation, candidates)
    result["best_match"] = _match_view(best_match)
    # 3F round 2b: the matching record's abstract (the text step D compares with, also a Scholar snippet), kept for the
    # display-only closeness of each citing sentence (checker/in_text_support); never read by the verdict or the score
    result["record_abstract"] = best_match.get("abstract") or ""
    result["similarity"] = title_result.strict_score
    result["author_year_match"] = aym
    result["edition_note"] = edition_note
    if ev is not None:
        ev.update(a=aym["author"], y=aym["year"], best=_ev_candidate(best_match), edition_note=edition_note)

    # --- Step D: SEMANTIC matching of the citing sentence's content against the real abstract ---
    semantic_score = None
    status = "VERIFIED"
    explanation = (
        f"Found a closely matching paper (title match {title_result.strict_score:.0%}) "
        f"on {best_match['source']}."
    )

    abstract = best_match.get("abstract", "")
    is_google_scholar_snippet = best_match["source"] == "Google Scholar"

    # FIX bug P: if NO real cited_sentence is found in the body
    # (context_sentence = None -- the citation isn't cited anywhere
    # in the essay body, or the marker is in a format that can't be
    # recognized), Step D is SKIPPED entirely -- the title must NOT be silently used
    # instead (that would compare title-with-abstract, "matching" artificially since a title
    # is usually very close to the abstract's content, not reflecting the question
    # that really needs answering: "does the student REPRESENT the source's content CORRECTLY
    # in THEIR OWN SENTENCE"). semantic_score = None + a separate note
    # so the instructor knows this is "not assessable", DIFFERENT from a case
    # that was assessed but scored low.
    if cited_sentence is None:
        explanation += (
            " (Note: could not find where this source is cited in the essay body -- "
            "semantic content match was skipped. This could mean a non-standard citation "
            "marker format, or the source may not actually be cited anywhere in the text "
            "despite being listed in the References -- worth checking manually.)"
        )
    elif abstract:
        semantic_result = checker.semantic_match(cited_sentence, abstract)
        semantic_score = semantic_result.score
        # 3B-4c task 1: the reason records the best-matching abstract sentence (shortened) and c(r)
        best_sent = getattr(semantic_result, "best_sentence", None)
        semantic_note = (f" (So ngữ nghĩa theo từng câu tóm tắt: c(r) = {semantic_score:.2f}, khớp nhất với «"
                         f"{best_sent if len(best_sent) <= 140 else best_sent[:137] + '…'}».)") if best_sent else \
            f" (So ngữ nghĩa với cả tóm tắt: c(r) = {semantic_score:.2f}.)"
        explanation += semantic_note

        if not semantic_result.is_match:
            if is_google_scholar_snippet:
                # A Google Scholar snippet is too short (2-3 lines) compared with a real
                # abstract -- not enough grounds to lower the status to SUSPICIOUS just
                # because of a low semantic match. Only a note, the status is unchanged.
                explanation += (
                    f" (Note: semantic match against the snippet is only {semantic_result.score:.0%}, "
                    "but the source is a short Google Scholar snippet, so this number is less "
                    "reliable than matching against a full abstract -- not used to lower confidence.")
            else:
                # 3B-8 batch 2 (f): a low semantic score NO LONGER lowers the verdict to «Nghi vấn» on its own — on 22
                # independently verified dev entries, the 0.55 threshold cut 50% (chan_doan_3A-3e.md section f). The semantic
                # score is kept in the score formula and the note; the 0.55 threshold is unchanged.
                explanation += (f" (Ghi chú: câu trích có thể chưa sát nội dung nguồn — điểm ngữ nghĩa "
                                f"{semantic_result.score:.0%} < {getattr(checker, 'semantic_threshold', 0.55):.0%}; không dùng để hạ kết luận.)")
                result["semantic_low"] = True

    # If the link is clearly dead -> lower the confidence, even when the title/content already match
    if link_ok is False and status == "VERIFIED":
        status = "SUSPICIOUS"
        explanation += " Also, the accompanying DOI/URL link is not reachable."

    # 3A-2 rules C.3 / C.4 (the title already matches >= 85): first author / year compared with the real record. Applied
    # BEFORE the conclusion above (C.5); semantic_score is still kept for scoring.
    wrong = [f for f in ("author", "year") if aym[f] is False]
    cited_type, cand_type = cited_doc_type(citation.get("raw")), candidate_doc_type(best_match)
    result["doc_types"] = {"cited": cited_type, "candidate": cand_type}
    if ev is not None:
        ev.update(doc_types_compatible=doc_types_compatible(cited_type, cand_type), candidate_doc_type=cand_type)
    if len(wrong) == 2 and not doc_types_compatible(cited_type, cand_type):
        # 3B-7b task 1: a same-named record of a DIFFERENT type (e.g. book <-> a journal book review) -> no "Bịa" conclusion
        status = "NEEDS_VERIFICATION"
        explanation = (f"Bản ghi trùng tên nhưng khác loại tài liệu ({DOC_TYPE_VI[cited_type]} ↔ "
                       f"{DOC_TYPE_VI.get(cand_type, cand_type)}), có thể là bài điểm sách hoặc bài cùng tên: trích "
                       f"\"{_cited_author(citation)}\", {citation.get('year')}; bản ghi ({best_match['source']}) "
                       f"\"{aym['candidate_author']}\", {aym['candidate_year']}. Cần kiểm tay.")
    elif len(wrong) == 2:
        status = "HALLUCINATED"
        explanation = (f"Tiêu đề có thật nhưng sai cả tác giả và năm: trích \"{_cited_author(citation)}\", "
                       f"{citation.get('year')}; bản ghi ({best_match['source']}) \"{aym['candidate_author']}\", "
                       f"{aym['candidate_year']}.")
    elif len(wrong) == 1:
        what = ("tác giả thứ nhất: trích \"{}\", bản ghi \"{}\"".format(_cited_author(citation), aym["candidate_author"])
                if wrong[0] == "author" else
                "năm: trích {}, bản ghi {}".format(citation.get("year"), aym["candidate_year"]))
        prior = "" if status == "VERIFIED" else f" Ngoài ra: {explanation}"
        status = "SUSPICIOUS"
        explanation = f"Tiêu đề khớp bản ghi thật ({best_match['source']}) nhưng lệch {what}.{prior}"
    elif (RECORD_MISSING_AUTHOR_RULE and aym["author"] is None and not best_match.get("authors")
          and _cited_author(citation)):
        # 3A-7 (v2) fix 5: the matching RECORD has no author to compare with (the entry does have a person author) — no
        # longer «Đã xác minh» on the title alone. year matches -> «Nghi vấn»; no year to compare either -> «Cần xác minh»
        # (a mismatched year already gives «Nghi vấn», above). If the entry is already «Nghi vấn» for another reason (a
        # dead link), the stricter «Nghi vấn» is kept and this reason added. An entry with no person author of its own
        # (an organization) is unchanged.
        if aym["year"] is True:
            new, why = "SUSPICIOUS", "bản ghi không có tác giả để đối chiếu; năm khớp"
        else:
            new, why = "NEEDS_VERIFICATION", "bản ghi không có tác giả và năm để đối chiếu"
        if status == "VERIFIED":
            explanation = (f"Tiêu đề khớp bản ghi thật ({best_match['source']}) nhưng {why} — cần kiểm tay tác giả. "
                           + explanation)
        else:
            explanation += f" Ngoài ra: {why}."
        status = "SUSPICIOUS" if "SUSPICIOUS" in (status, new) else new
        result["record_missing_author"] = True

    if failed_sources:
        explanation += f" (Lưu ý: {', '.join(failed_sources)} không trả lời; kết luận dựa trên các nguồn còn lại.)"
    if result.get("edition_note"):
        explanation += f" (Năm lệch nhưng không tính là sai: {result['edition_note']}.)"
    if result.get("link_note"):
        explanation += f" (Không kiểm được link {result['checked_url']}: {result['link_note']} — không hạ mức tin cậy.)"
    result["semantic_score"] = semantic_score
    result["status"] = status
    result["explanation"] = explanation
    return result


def verify_all(citations: list, checker: TextSimilarityChecker = None, use_crossref: bool = True) -> list:
    """
    checker is created once outside the loop (if not passed in) to
    avoid reloading the SBERT model for each citation -> keeps the app from slowing down.

    use_crossref=False (round "2A-2b", task 7): turns off ALL of steps B/C/D (CrossRef/arXiv/Google Scholar lookup + semantic
    matching) -- not just CrossRef, since these 3 sources all serve ONE question, "existence", and the requirement is
    explicit that "the existence component becomes not checkable" when off (not "exists if found via another source").
    2F-1 task 3: step A (DOI/URL link check) is ALSO off — lookup off means NO network requests at all; link_ok = None
    (not checkable).
    """
    if checker is None:
        checker = TextSimilarityChecker()
    return [verify_citation(c, checker, use_crossref=use_crossref) for c in citations]