"""
keyword_extraction.py
----------------------
Extracts the keyphrases representing the TOPIC of 1 essay passage -- used to
automatically call knowledge_base.KnowledgeBase.ingest() instead of typing `term`
by hand every time "grounding" is wanted for a new topic (Cloud, AI agent, AI law,
modern web, ...).

How (KeyBERT-style, REUSING the SBERT already in text_similarity.py,
NO new dependency -- the project has no spaCy/NLTK so "proper" noun-phrase
extraction isn't possible, n-grams + a stopword filter are used instead):

    1. Generate candidates: every run of 1-3 consecutive words not starting/ending with
       a stopword.
    2. Encode BOTH the essay passage and each candidate with SBERT.
    3. Score candidates = cosine similarity with the embedding of the WHOLE essay
       passage -- the higher, the more "representative" of that passage's content.
    4. Take the top_k, dropping substring-duplicate phrases (e.g. keep "Apache
       Kafka", drop a standalone "Kafka" if it scores lower).
"""

import re

import numpy as np

from text_similarity import TextSimilarityChecker

# A trimmed English stopword list, enough for filtering n-grams (no need to be
# as complete as NLTK's -- only the most common function words need removing).
_STOPWORDS = {
    "a", "an", "the", "this", "that", "these", "those", "is", "are", "was",
    "were", "be", "been", "being", "and", "or", "but", "if", "so", "as",
    "of", "in", "on", "at", "to", "for", "with", "by", "from", "about",
    "into", "through", "during", "before", "after", "above", "below",
    "up", "down", "out", "off", "over", "under", "again", "further",
    "then", "once", "here", "there", "when", "where", "why", "how", "all",
    "any", "both", "each", "few", "more", "most", "other", "some", "such",
    "no", "nor", "not", "only", "own", "same", "than", "too", "very",
    "can", "will", "just", "should", "now", "it", "its", "it's", "we",
    "our", "they", "their", "he", "she", "his", "her", "you", "your",
    "i", "my", "me", "us", "which", "who", "whom", "what", "does", "do",
    "did", "has", "have", "had", "also", "may", "must", "could", "would",
    "shall", "one", "two", "three", "using", "used", "use", "based",
}

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+/#\-]*")


def _candidate_ngrams(text: str, max_n: int = 3, max_candidates: int = 80) -> list[str]:
    words = _WORD_RE.findall(text)
    candidates: list[str] = []
    seen = set()
    n = len(words)
    for i in range(n):
        if words[i].lower() in _STOPWORDS:
            continue
        for size in range(1, max_n + 1):
            if i + size > n:
                break
            gram = words[i:i + size]
            if gram[-1].lower() in _STOPWORDS:
                continue
            phrase = " ".join(gram)
            key = phrase.lower()
            if len(phrase) < 3 or key in seen:
                continue
            seen.add(key)
            candidates.append(phrase)
            if len(candidates) >= max_candidates:
                return candidates
    return candidates


def extract_keywords(text: str, embedder: TextSimilarityChecker | None = None, top_k: int = 3) -> list[str]:
    """Returns the top_k most representative keyphrases for `text` (empty if the text is too
    short/has no valid candidates)."""
    candidates = _candidate_ngrams(text)
    if not candidates:
        return []

    embedder = embedder or TextSimilarityChecker()
    doc_vec = embedder.model.encode([text])[0]
    cand_vecs = embedder.model.encode(candidates)

    doc_norm = doc_vec / (np.linalg.norm(doc_vec) + 1e-9)
    scored = []
    for cand, vec in zip(candidates, cand_vecs):
        v = vec / (np.linalg.norm(vec) + 1e-9)
        scored.append((cand, float(np.dot(doc_norm, v))))
    scored.sort(key=lambda x: x[1], reverse=True)

    picked: list[str] = []
    for cand, _score in scored:
        if any(cand.lower() in p.lower() or p.lower() in cand.lower() for p in picked):
            continue
        picked.append(cand)
        if len(picked) >= top_k:
            break
    return picked


if __name__ == "__main__":
    sample = (
        "The system uses Apache Kafka to handle concurrent user requests and "
        "MongoDB as the primary database in a MERN stack architecture. Each "
        "microservice is containerized with Docker and orchestrated via "
        "Kubernetes for horizontal scaling."
    )
    print(extract_keywords(sample, top_k=3))
