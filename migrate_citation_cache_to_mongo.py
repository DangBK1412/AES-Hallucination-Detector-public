# -*- coding: utf-8 -*-
"""
migrate_citation_cache_to_mongo.py
-----------------------------------
A ONE-OFF migration script: reads citation_search_cache.json (the old API cache, format
{"source::title_normalized": [results...]}) and inserts it into the MongoDB
collection citation_search_cache (the same "citation_checker" database used
for knowledge_base.py -- see verifier.py::_get_cache_collection()).

Reason: this JSON file was accidentally committed to Git before (commit 1d26319, 14149
lines) and only kept growing over time. Moving to Mongo reuses the existing
infrastructure, avoids committing it by mistake again, and lets several processes/workers
share 1 cache instead of each worker having its own JSON file.

Document schema (1 document / cache entry):
    {
        "_id": "crossref::attention is all you need",  # = the original cache_key in the JSON, used as an O(1) lookup key
        "source": "crossref",                            # crossref | arxiv | google_scholar | web
        "title_normalized": "attention is all you need", # the part after "::" of the cache_key
        "results": [...],                                 # the old JSON value INTACT (the result list)
        "cached_at": <datetime UTC>,                       # THE MIGRATION TIME -- the original JSON stores NO per-entry
                                                            # timestamp, so the real time can't be recovered
    }

USAGE:
    python migrate_citation_cache_to_mongo.py [--json-path FILE] [--dry-run]

    --dry-run: only reads + validates + prints stats, does NOT write to Mongo -- used
    to check before running for real.

Idempotent: uses upsert (_id = cache_key) -- safe to rerun many times,
no duplicate documents.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

from pymongo.errors import PyMongoError

from knowledge_base import DB_NAME, get_mongo_client

DEFAULT_JSON_PATH = os.path.join(os.path.dirname(__file__), "citation_search_cache.json")
from checker import config as _config   # 1.0.0: 3-layer config
CITATION_CACHE_COLLECTION = _config.get("lookup.cache_collection")


def load_json_cache(json_path: str) -> dict:
    if not os.path.exists(json_path):
        print(f"[error] File not found: {json_path}")
        sys.exit(1)
    with open(json_path, encoding="utf-8") as f:
        return json.load(f)


def migrate(json_path: str = DEFAULT_JSON_PATH, dry_run: bool = False) -> dict:
    cache = load_json_cache(json_path)
    n_total = len(cache)
    print(f"Read {n_total} entries from {json_path}")

    if n_total == 0:
        print("The JSON file is empty -- nothing to migrate.")
        return {"total": 0, "migrated": 0, "skipped_malformed": 0}

    now = datetime.now(timezone.utc)
    docs = []
    skipped = []
    for key, results in cache.items():
        if "::" not in key:
            skipped.append(key)
            continue
        source, title_normalized = key.split("::", 1)
        docs.append({
            "_id": key,
            "source": source,
            "title_normalized": title_normalized,
            "results": results,
            "cached_at": now,
        })

    if skipped:
        print(f"[warn] Skipped {len(skipped)} keys not in the 'source::title' format "
              f"(e.g.: {skipped[:3]!r})")

    if dry_run:
        print(f"[dry-run] Would write {len(docs)} documents to MongoDB "
              f"({DB_NAME}.{CITATION_CACHE_COLLECTION}) -- NOT actually written.")
        return {"total": n_total, "migrated": len(docs), "skipped_malformed": len(skipped)}

    try:
        client = get_mongo_client()
    except ConnectionError as e:
        print(f"[error] Can't connect to MongoDB -- migration STOPPED, NO data lost "
              f"(the JSON file is intact). Details: {e}")
        sys.exit(1)

    collection = client[DB_NAME][CITATION_CACHE_COLLECTION]
    collection.create_index("cached_at")

    migrated = 0
    try:
        from pymongo import ReplaceOne
        ops = [ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs]
        BATCH = 500
        for i in range(0, len(ops), BATCH):
            batch = ops[i:i + BATCH]
            result = collection.bulk_write(batch, ordered=False)
            migrated += result.upserted_count + result.modified_count
            print(f"  ... {min(i + BATCH, len(ops))}/{len(ops)} documents processed")
        n_in_mongo = collection.count_documents({})
    except PyMongoError as e:
        print(f"[error] Error while writing to MongoDB midway: {e}. "
              f"The original JSON file IS STILL INTACT (not deleted) -- the script can be rerun (idempotent).")
        client.close()
        sys.exit(1)
    client.close()
    print(f"\nMigration done: {len(docs)} documents upserted (bulk_write reported {migrated}).")
    print(f"Total documents now in the collection: {n_in_mongo}")
    if n_in_mongo < len(docs):
        print(f"[warn] Documents in Mongo ({n_in_mongo}) < entries just migrated ({len(docs)}) -- "
              f"check again (possibly the collection already had data with duplicate _ids).")

    return {"total": n_total, "migrated": len(docs), "skipped_malformed": len(skipped), "n_in_mongo": n_in_mongo}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json-path", default=DEFAULT_JSON_PATH, help="Path to citation_search_cache.json (default: the script's folder)")
    parser.add_argument("--dry-run", action="store_true", help="Only check, don't write to Mongo")
    args = parser.parse_args()

    stats = migrate(args.json_path, dry_run=args.dry_run)
    print(f"\n=== Tom tat ===\n{stats}")
