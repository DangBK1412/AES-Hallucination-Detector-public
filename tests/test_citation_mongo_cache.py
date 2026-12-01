# -*- coding: utf-8 -*-
"""
test_citation_mongo_cache.py
==============================
Tests for the new citation cache (verifier.py, moved from a local JSON file to
MongoDB -- see migrate_citation_cache_to_mongo.py). Uses a MOCK/FAKE Mongo (no
real Mongo needs to be running) for hit/miss + fallback, and 1 fake collection
for the migration script -- see the limitations at the end of the file
(requirement 8: a CI environment / no real Mongo).

1. test_cache_miss_then_hit -- the first call MISSES (calls fetch_fn, writes to
   "Mongo"), the 2nd call HITS (doesn't call fetch_fn again).
2. test_cache_read_error_falls_back_to_fetch -- find_one fails (PyMongoError)
   -> still returns the real result from fetch_fn, no crash.
3. test_cache_write_error_does_not_crash -- replace_one fails -> fetch_fn is
   still called and returns correctly, the write error is swallowed (only the
   next call's speed-up is lost).
4. test_mongo_unreachable_never_crashes -- get_mongo_client() raises
   ConnectionError (simulating Mongo really being down, not via the fake
   collection) -> _cached_search() still returns the real result, raising
   nothing outward.
5. test_migrate_dry_run_matches_json_count -- reads a temp JSON file,
   dry-runs the migration, confirms the number of entries due to be migrated =
   the number of entries in the JSON.
6. test_migrate_writes_all_entries_to_fake_mongo -- a real migration (not a
   dry run) with a fake Mongo client/collection, confirms the document count
   after migrating MATCHES the original JSON's entry count (the user's
   requirement 4).

USAGE:
    python test_citation_mongo_cache.py
"""

import json
import os
import tempfile

from pymongo.errors import PyMongoError


def _with_patched_attr(obj, name, value):
    class _Ctx:
        def __enter__(self):
            self.old = getattr(obj, name)
            setattr(obj, name, value)
            return self

        def __exit__(self, *exc):
            setattr(obj, name, self.old)
            return False

    return _Ctx()


class _FakeCollection:
    """A minimal fake pymongo Collection -- only the methods verifier.py / the
    migration script actually use."""

    def __init__(self):
        self.docs = {}
        self.find_one_error = None
        self.write_error = None
        self.find_one_calls = 0
        self.write_calls = 0

    def create_index(self, *a, **k):
        pass

    def find_one(self, query):
        self.find_one_calls += 1
        if self.find_one_error:
            raise self.find_one_error
        return self.docs.get(query["_id"])

    def replace_one(self, query, doc, upsert=False):
        self.write_calls += 1
        if self.write_error:
            raise self.write_error
        self.docs[query["_id"]] = dict(doc)

    def count_documents(self, query):
        return len(self.docs)

    def bulk_write(self, ops, ordered=True):
        from pymongo import ReplaceOne
        n_upsert = 0
        for op in ops:
            assert isinstance(op, ReplaceOne)
            _id = op._filter["_id"]
            is_new = _id not in self.docs
            self.docs[_id] = dict(op._doc)
            if is_new:
                n_upsert += 1

        class _Result:
            upserted_count = n_upsert
            modified_count = 0
        return _Result()


def _reset_verifier_cache_globals(verifier_mod):
    verifier_mod._mongo_client = None
    verifier_mod._cache_collection = None
    verifier_mod._mongo_unavailable = False


def test_cache_miss_then_hit():
    import verifier

    fake = _FakeCollection()
    calls = {"n": 0}

    def fetch_fn():
        calls["n"] += 1
        return [{"title": "Real API Result"}]

    with _with_patched_attr(verifier, "_get_cache_collection", lambda: fake):
        r1 = verifier._cached_search("crossref", "Some Paper Title", fetch_fn)
        assert calls["n"] == 1
        assert r1 == [{"title": "Real API Result"}]

        r2 = verifier._cached_search("crossref", "Some Paper Title", fetch_fn)
        assert calls["n"] == 1, "Second call should be a cache HIT -- fetch_fn must not run again"
        assert r2 == r1

    assert fake.docs["crossref::some paper title"]["results"] == r1
    print("test_cache_miss_then_hit -- passed")


def test_cache_read_error_falls_back_to_fetch():
    import verifier

    fake = _FakeCollection()
    fake.find_one_error = PyMongoError("simulated read failure")
    calls = {"n": 0}

    def fetch_fn():
        calls["n"] += 1
        return [{"title": "Fallback Result"}]

    with _with_patched_attr(verifier, "_get_cache_collection", lambda: fake):
        result = verifier._cached_search("arxiv", "Another Title", fetch_fn)

    assert calls["n"] == 1
    assert result == [{"title": "Fallback Result"}]
    print("test_cache_read_error_falls_back_to_fetch -- passed")


def test_cache_write_error_does_not_crash():
    import verifier

    fake = _FakeCollection()
    fake.write_error = PyMongoError("simulated write failure")
    calls = {"n": 0}

    def fetch_fn():
        calls["n"] += 1
        return [{"title": "Result Despite Write Failure"}]

    with _with_patched_attr(verifier, "_get_cache_collection", lambda: fake):
        result = verifier._cached_search("google_scholar", "Yet Another Title", fetch_fn)

    assert calls["n"] == 1
    assert result == [{"title": "Result Despite Write Failure"}]
    assert fake.docs == {}, "Write failed, so nothing should have been persisted -- but that must not surface as an error"
    print("test_cache_write_error_does_not_crash -- passed")


def test_mongo_unreachable_never_crashes():
    import verifier

    def _raise_connection_error():
        raise ConnectionError("simulated: MongoDB is down")

    calls = {"n": 0}

    def fetch_fn():
        calls["n"] += 1
        return [{"title": "Live API Result, no cache available"}]

    _reset_verifier_cache_globals(verifier)
    with _with_patched_attr(verifier, "get_mongo_client", _raise_connection_error):
        result = verifier._cached_search("web", "Some Query", fetch_fn)
        assert calls["n"] == 1
        assert result == [{"title": "Live API Result, no cache available"}]
        assert verifier._mongo_unavailable is True

        # The 2nd call -- must not try to reconnect (get_mongo_client is patched
        # to raise, so if it were called again it would raise right here instead of being swallowed).
        calls["n"] = 0
        result2 = verifier._cached_search("web", "Some Query", fetch_fn)
        assert calls["n"] == 1
        assert result2 == result

    _reset_verifier_cache_globals(verifier)
    print("test_mongo_unreachable_never_crashes -- passed")


def test_migrate_dry_run_matches_json_count():
    import migrate_citation_cache_to_mongo as migrate_mod

    sample_cache = {
        "crossref::paper a": [{"title": "Paper A"}],
        "arxiv::paper b": [],
        "web::some query": [{"title": "Web Result"}],
    }
    tmp_dir = tempfile.mkdtemp(prefix="migrate_test_")
    json_path = os.path.join(tmp_dir, "citation_search_cache.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(sample_cache, f)

    stats = migrate_mod.migrate(json_path, dry_run=True)
    assert stats["total"] == len(sample_cache) == 3
    assert stats["migrated"] == 3
    assert stats["skipped_malformed"] == 0
    print("test_migrate_dry_run_matches_json_count -- passed")


def test_migrate_writes_all_entries_to_fake_mongo():
    import migrate_citation_cache_to_mongo as migrate_mod

    sample_cache = {
        "crossref::paper a": [{"title": "Paper A"}],
        "arxiv::paper b": [],
        "web::some query": [{"title": "Web Result"}],
        "google_scholar::paper c": [{"title": "Paper C"}, {"title": "Paper C variant"}],
    }
    tmp_dir = tempfile.mkdtemp(prefix="migrate_test_")
    json_path = os.path.join(tmp_dir, "citation_search_cache.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(sample_cache, f)

    fake_collection = _FakeCollection()

    class _FakeClient:
        def __getitem__(self, db_name):
            return {migrate_mod.CITATION_CACHE_COLLECTION: fake_collection}

        def close(self):
            pass

    with _with_patched_attr(migrate_mod, "get_mongo_client", lambda: _FakeClient()):
        stats = migrate_mod.migrate(json_path, dry_run=False)

    assert stats["total"] == len(sample_cache) == 4
    assert stats["n_in_mongo"] == len(sample_cache), (
        f"Document count after migration ({stats['n_in_mongo']}) must match "
        f"the original JSON entry count ({len(sample_cache)}) -- no data loss."
    )
    for key, results in sample_cache.items():
        assert fake_collection.docs[key]["results"] == results
        source, title_normalized = key.split("::", 1)
        assert fake_collection.docs[key]["source"] == source
        assert fake_collection.docs[key]["title_normalized"] == title_normalized
        assert "cached_at" in fake_collection.docs[key]
    print("test_migrate_writes_all_entries_to_fake_mongo -- passed")


if __name__ == "__main__":
    test_cache_miss_then_hit()
    test_cache_read_error_falls_back_to_fetch()
    test_cache_write_error_does_not_crash()
    test_mongo_unreachable_never_crashes()
    test_migrate_dry_run_matches_json_count()
    test_migrate_writes_all_entries_to_fake_mongo()
    print("\nAll citation-mongo-cache tests passed.")

    print(
        "\n[LIMITATION] The tests above use a FAKE Mongo (no real Mongo needed) --\n"
        "like test_verifier_query_cleaning.py/test_text_similarity.py, which used\n"
        "cache-only/offline mode when there was no real SerpApi quota. This session's\n"
        "environment DID in fact have a local MongoDB running (confirmed by running\n"
        "migrate_citation_cache_to_mongo.py for real + verifier.search_crossref() reading the real cache\n"
        "-- see the report). If rerun in an environment WITHOUT Mongo, the tests above still\n"
        "PASS normally (they don't depend on a real Mongo), but end-to-end integration\n"
        "with a real Mongo (as done by hand this time) needs Mongo running."
    )
