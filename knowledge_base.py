"""
knowledge_base.py
------------------
A persistent knowledge store, searchable by MEANING (semantic search) -- used for
"grounding" the feedback/rubric generation step (step02_feedback_generation.py),
instead of letting the LLM grade based only on its pre-trained memory (see the discussion
in the chat). Assembled from pieces ALREADY IN the project, with no extra
dependencies:

  - verifier.search_web()                 -- web lookup via SerpApi (the existing
                                              cache/rate-limit infrastructure)
  - text_similarity.TextSimilarityChecker -- REUSES the very SBERT model already
                                              loaded for citation verification
  - MongoDB                                -- persistent storage (title,
                                              snippet, url, embedding)
  - FAISS                                  -- a LOCAL semantic-search index,
                                              no cloud dependency

Why it's designed this way (see more in the chat):
  - Embeddings are computed ONCE at ingest() and STORED in Mongo, not
    recomputed on every retrieve() -- that's the slowest cost of semantic
    search, so avoiding repeating it is the most important speed optimization.
  - FAISS runs locally (no network round-trip like MongoDB Atlas Vector
    Search) -- at this project's data scale (a few hundred/thousand documents),
    local is faster with no network latency, and the corpus isn't big enough to need
    Atlas's dedicated ANN index.

SETUP:
    pip install pymongo faiss-cpu

    MongoDB running locally -- the quickest way is via Docker:
        docker run -d --name citation-checker-mongo -p 27017:27017 \\
            -v citation-checker-mongo-data:/data/db mongo:7

    Use a different URI (e.g. MongoDB Atlas) with the MONGODB_URI environment variable
    (add a MONGODB_URI=... line to .env).

USAGE:
    python knowledge_base.py
        Runs a demo: ingests 1 sample term, then tries a retrieve.

    from knowledge_base import KnowledgeBase
    kb = KnowledgeBase()
    kb.ingest("Apache Kafka concurrency handling")
    results = kb.retrieve("How does the system handle many simultaneous users?", top_k=3)
"""

import os
import time

import faiss
import numpy as np
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from text_similarity import TextSimilarityChecker

from checker import config as _config   # 1.0.0: 3-layer config

MONGODB_URI = _config.get("mongo.uri")
DB_NAME = _config.get("mongo.db_name")
COLLECTION_NAME = "web_knowledge"


def get_mongo_client(mongodb_uri: str = MONGODB_URI) -> MongoClient:
    """Connects + pings MongoDB -- logic SHARED by KnowledgeBase (below)
    and verifier.py's citation cache (see verifier.py::_get_cache_collection()),
    to avoid rewriting/diverging the connection logic in 2 places. Raises ConnectionError if
    it can't connect/the ping fails -- does NOT catch the exception here, since the 2
    callers want different handling: KnowledgeBase.__init__() lets it fail
    hard (kb is a best-effort feature, the caller in run_pipeline_3.py catches
    Exception on creation), while verifier.py catches it right at the call site to
    silently cache-miss instead of crashing the whole /scan request."""
    client = MongoClient(mongodb_uri, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
    except PyMongoError as e:
        raise ConnectionError(
            f"Không kết nối được MongoDB tại {mongodb_uri!r}. "
            f"Chạy 'docker run -d -p 27017:27017 -v citation-checker-mongo-data:/data/db mongo:7' "
            f"hoặc chỉnh biến môi trường MONGODB_URI. Lỗi gốc: {e}"
        ) from e
    return client


class KnowledgeBase:
    """1 instance = 1 Mongo connection + 1 FAISS index in RAM. The index is
    rebuilt from the embeddings ALREADY STORED in Mongo on every init/ingest --
    fast, since it only loads existing vectors, NOT re-encoding text."""

    def __init__(self, mongodb_uri: str = MONGODB_URI, embedder: TextSimilarityChecker | None = None):
        self.client = get_mongo_client(mongodb_uri)

        self.collection = self.client[DB_NAME][COLLECTION_NAME]
        self.collection.create_index("term")

        # Reuses the VERY SBERT model used for citation verification --
        # pass `embedder` in if the caller already has a TextSimilarityChecker
        # (e.g. app.py) to avoid loading a 2nd, RAM-hungry copy of the model.
        self.embedder = embedder or TextSimilarityChecker()

        self._index: faiss.Index | None = None
        self._doc_ids: list = []  # order matches self._index -- FAISS only returns positions (int), not documents
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        docs = list(self.collection.find({}, {"_id": 1, "embedding": 1}))
        self._doc_ids = [d["_id"] for d in docs]
        if not docs:
            self._index = None
            return
        vectors = np.array([d["embedding"] for d in docs], dtype="float32")
        faiss.normalize_L2(vectors)  # normalized so inner product = cosine similarity
        self._index = faiss.IndexFlatIP(vectors.shape[1])
        self._index.add(vectors)

    def ingest(self, term: str, num_results: int = 5, force: bool = False) -> int:
        """Looks up `term` on the web if NOT yet in Mongo (unless force=True),
        stores it with the precomputed embedding, updates the FAISS index.
        Returns the number of NEW documents added (0 if already cached)."""
        if not force and self.collection.count_documents({"term": term}, limit=1) > 0:
            return 0

        from verifier import search_web  # late import -- avoids a circular dependency if verifier.py later needs knowledge_base
        results = search_web(term, num_results=num_results)
        if not results:
            return 0

        texts = [f"{r['title']}. {r['snippet']}" for r in results]
        embeddings = self.embedder.model.encode(texts)

        now = time.time()
        docs = [
            {
                "term": term,
                "title": r["title"],
                "snippet": r["snippet"],
                "url": r["url"],
                "source": r["source"],
                "embedding": [float(x) for x in emb],
                "fetched_at": now,
            }
            for r, emb in zip(results, embeddings)
        ]
        result = self.collection.insert_many(docs)
        self._rebuild_index()  # simple, fast enough at this project's scale (see the class docstring)
        return len(result.inserted_ids)

    def auto_ingest(self, essay_text: str, top_k: int = 3, num_results: int = 5) -> tuple[list[str], int]:
        """Automatically extracts topic keywords from `essay_text` (see keyword_extraction.py)
        then ingest()s each keyword -- NO need to type `term` by hand. Each ingest() already
        caches by `term`, so calling it again for the same essay passage costs no
        extra web requests. Returns (the list of keywords used, the total number of
        NEW documents added)."""
        from keyword_extraction import extract_keywords  # late import, for the same reason as `from verifier import search_web` in ingest()
        terms = extract_keywords(essay_text, embedder=self.embedder, top_k=top_k)
        total_new = 0
        for term in terms:
            total_new += self.ingest(term, num_results=num_results)
        return terms, total_new

    def retrieve(self, query: str, top_k: int = 3) -> list[dict]:
        """Finds the top_k documents most related to `query` in the WHOLE
        stored knowledge base (not limited by the `term` used at ingest -- the
        query may be phrased differently from the original keyword, which is exactly why
        semantic search is needed instead of an exact-key lookup like
        verifier.py's citation cache, which only needs an EXACT title match after normalization)."""
        if self._index is None or self._index.ntotal == 0:
            return []

        query_vec = self.embedder.model.encode([query]).astype("float32")
        faiss.normalize_L2(query_vec)
        top_k = min(top_k, self._index.ntotal)
        scores, indices = self._index.search(query_vec, top_k)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1:
                continue
            doc = self.collection.find_one({"_id": self._doc_ids[idx]})
            if doc:
                results.append({
                    "title": doc["title"],
                    "snippet": doc["snippet"],
                    "url": doc["url"],
                    "term": doc["term"],
                    "score": round(float(score), 4),
                })
        return results

    def close(self) -> None:
        self.client.close()


_shared_instance: "KnowledgeBase | None" = None


def get_shared_knowledge_base(mongodb_uri: str = MONGODB_URI) -> "KnowledgeBase":
    """Returns 1 KnowledgeBase SHARED by the whole process (a module-level
    singleton) -- avoids reloading the SBERT model + re-pinging MongoDB +
    rebuilding FAISS FROM SCRATCH on every call (measured at ~14s each before the fix,
    mostly from reloading the SBERT model). The same idea as how step02/step03
    share 1 Ollama client (_client = ollama.Client(...) at module scope)
    instead of creating one per request.

    Safe for a single process (a one-off CLI run, a Flask dev server with 1
    worker/process) -- if multiple workers are run later (gunicorn -w N,...),
    each worker gets its own singleton (still correct, just loaded N times
    instead of once, not once per REQUEST)."""
    global _shared_instance
    if _shared_instance is None:
        _shared_instance = KnowledgeBase(mongodb_uri)
    return _shared_instance


if __name__ == "__main__":
    kb = KnowledgeBase()
    try:
        term = "Apache Kafka concurrency handling"
        n = kb.ingest(term)
        print(f"Ingested {n} new document(s) for {term!r} (0 = already cached)")

        query = "How does the system handle many simultaneous users?"
        results = kb.retrieve(query, top_k=3)
        print(f"\nRetrieved {len(results)} result(s) for {query!r}:")
        for r in results:
            print(f"  [score={r['score']}] {r['title']}  ({r['url']})")
            print(f"    {r['snippet'][:150]}")
    finally:
        kb.close()
