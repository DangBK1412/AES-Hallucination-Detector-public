"""
Unit tests for the CACHE LAYER (Part 1 of the audit cost-optimization
request) -- _cached_llm_call() / _cache_get() / _cache_set() / _cache_key() in
run_pipeline_5.py.

Uses a TEMPORARY cache folder (not the project's real .audit_cache/) so the
test is fully independent -- never reading/writing the machine's real cache by
mistake, and unaffected by any existing real cache.

USAGE:
    python test_pipeline5_cache.py
"""

import json
import os
import shutil
import tempfile

import run_pipeline_5 as rp5
from pipeline5 import cache as rp5_cache


def _with_temp_cache_dir(fn):
    """Decorator: runs fn() with _CACHE_DIR pointing at an empty temp folder,
    restoring the old value afterwards (even if fn() raises).

    FIX (after run_pipeline_5.py was split into the pipeline5/ package): must
    reassign on the MODULE pipeline5.cache (rp5_cache._CACHE_DIR), NOT on
    run_pipeline_5 (rp5._CACHE_DIR as before). run_pipeline_5.py now only
    RE-EXPORTS the name _CACHE_DIR (from pipeline5 import *) -- reassigning
    rp5._CACHE_DIR only rebinds a name INSIDE run_pipeline_5's namespace, with no
    effect on the REAL _CACHE_DIR variable that _cache_path()/_cache_get()/
    _cache_set() (defined in pipeline5/cache.py) actually read -- the cache
    would accidentally read/write the project's real .audit_cache/ instead of
    the temp folder if it were still assigned on rp5."""
    def wrapper():
        old_dir = rp5_cache._CACHE_DIR
        tmp = tempfile.mkdtemp(prefix="audit_cache_test_")
        rp5_cache._CACHE_DIR = tmp
        try:
            fn()
        finally:
            rp5_cache._CACHE_DIR = old_dir
            shutil.rmtree(tmp, ignore_errors=True)
    return wrapper


@_with_temp_cache_dir
def test_cache_hit_no_llm_call():
    """Cache hit -> returns exactly the stored result, WITHOUT calling llm_call_fn
    (call count asserted via the mock)."""
    calls = {"n": 0}

    def mock_llm(prompt):
        calls["n"] += 1
        return json.dumps({"ok": True, "call": calls["n"]})

    stats = {}
    r1 = rp5._cached_llm_call(mock_llm, "classify", "PROMPT A", True, stats)
    assert calls["n"] == 1
    assert stats == {"misses": 1}

    r2 = rp5._cached_llm_call(mock_llm, "classify", "PROMPT A", True, stats)
    assert calls["n"] == 1            # does NOT call the LLM a 2nd time -- cache hit
    assert r2 == r1                    # returns EXACTLY the stored result
    assert stats == {"misses": 1, "hits": 1}
    print("test_cache_hit_no_llm_call -- passed")


@_with_temp_cache_dir
def test_cache_miss_writes_new_entry():
    """Cache miss -> calls the real LLM + writes 1 new cache file with the right namespace/hash."""
    calls = {"n": 0}

    def mock_llm(prompt):
        calls["n"] += 1
        return f"raw-{calls['n']}"

    stats = {}
    r1 = rp5._cached_llm_call(mock_llm, "factual_error", "PROMPT B", True, stats)
    assert calls["n"] == 1
    assert stats == {"misses": 1}

    key = rp5._cache_key("factual_error", "PROMPT B")
    path = rp5._cache_path("factual_error", key)
    assert os.path.exists(path), "a cache miss must write 1 new cache file"
    with open(path, encoding="utf-8") as f:
        assert json.load(f) == r1     # the file stores the RAW TEXT intact
    print("test_cache_miss_writes_new_entry -- passed")


@_with_temp_cache_dir
def test_cache_different_content_misses():
    """DIFFERENT chunk/prompt content -> a different hash -> never wrongly sharing
    each other's cache (still 2 real LLM calls, not 1 fake cache hit)."""
    calls = {"n": 0}

    def mock_llm(prompt):
        calls["n"] += 1
        return f"raw-for-{prompt}"

    stats = {}
    rp5._cached_llm_call(mock_llm, "classify", "chunk text A", True, stats)
    rp5._cached_llm_call(mock_llm, "classify", "chunk text B", True, stats)
    assert calls["n"] == 2
    assert stats == {"misses": 2}
    print("test_cache_different_content_misses -- passed")


@_with_temp_cache_dir
def test_prompt_version_bump_invalidates():
    """Requirement 9 (Part 1, item 2): changing PROMPT_VERSION[namespace]
    (simulating an edit to the classification prompt template) -> the OLD cache
    (computed under the old version) must NOT be reused -- must be a MISS,
    calling the LLM again."""
    calls = {"n": 0}

    def mock_llm(prompt):
        calls["n"] += 1
        return f"raw-{calls['n']}"

    stats = {}
    rp5._cached_llm_call(mock_llm, "classify", "same chunk text", True, stats)
    assert calls["n"] == 1

    old_version = rp5._PROMPT_VERSION["classify"]
    rp5._PROMPT_VERSION["classify"] = old_version + "-bumped"
    try:
        rp5._cached_llm_call(mock_llm, "classify", "same chunk text", True, stats)
        assert calls["n"] == 2, "changing the prompt version must cause a cache MISS, never reuse the old result"
    finally:
        rp5._PROMPT_VERSION["classify"] = old_version   # restore it, so other tests aren't affected
    print("test_prompt_version_bump_invalidates -- passed")


@_with_temp_cache_dir
def test_no_cache_flag_skips_read_and_write():
    """--no-cache (use_cache=False): SKIPS the cache entirely -- no read, no write
    -- every call is a real LLM call even if the prompt is identical to before."""
    calls = {"n": 0}

    def mock_llm(prompt):
        calls["n"] += 1
        return f"raw-{calls['n']}"

    stats = {}
    rp5._cached_llm_call(mock_llm, "classify", "chunk X", False, stats)
    rp5._cached_llm_call(mock_llm, "classify", "chunk X", False, stats)
    assert calls["n"] == 2                    # called AGAIN both times
    assert stats == {"misses": 2}             # no "hits" at all
    key = rp5._cache_key("classify", "chunk X")
    assert not os.path.exists(rp5._cache_path("classify", key)), "use_cache=False must not write a cache file"
    print("test_no_cache_flag_skips_read_and_write -- passed")


@_with_temp_cache_dir
def test_namespace_isolation():
    """The same prompt content but THROUGH 2 different kinds of check (classify vs.
    factual_error) -> 2 SEPARATE cache entries (not shared -- 1 chunk can go
    through several kinds of check, see requirement item 5)."""
    calls = {"n": 0}

    def mock_llm(prompt):
        calls["n"] += 1
        return f"raw-{calls['n']}"

    stats_a, stats_b = {}, {}
    r1 = rp5._cached_llm_call(mock_llm, "classify", "same prompt text", True, stats_a)
    r2 = rp5._cached_llm_call(mock_llm, "factual_error", "same prompt text", True, stats_b)
    assert calls["n"] == 2, "2 different namespaces must not share 1 cache entry"
    assert r1 != r2
    print("test_namespace_isolation -- passed")


if __name__ == "__main__":
    test_cache_hit_no_llm_call()
    test_cache_miss_writes_new_entry()
    test_cache_different_content_misses()
    test_prompt_version_bump_invalidates()
    test_no_cache_flag_skips_read_and_write()
    test_namespace_isolation()
    print("\nAll cache-layer unit tests passed.")
