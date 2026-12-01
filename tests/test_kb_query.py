import sys

from knowledge_base import KnowledgeBase

try:
    kb = KnowledgeBase()
except ConnectionError as e:   # 2F-2 task 0b
    print(f"test_kb_query.py: SKIPPED — needs a running MongoDB (MONGODB_URI): {str(e)[:120]}")
    sys.exit(0)
try:
    kb.ingest("RAG retrieval augmented generation")
    kb.ingest("LLM agent orchestration")
    for r in kb.retrieve("how does the system use retrieval to reduce hallucination", top_k=5):
        print(f"[{r['score']}] {r['title']} -- {r['url']}")
finally:
    kb.close()
