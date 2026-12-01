from verifier import verify_all
from text_similarity import TextSimilarityChecker


def print_result(test_name, results):
    print(f"\n{'=' * 80}")
    print(test_name)
    print('=' * 80)

    for i, r in enumerate(results, 1):
        print(f"\nCitation {i}:")
        print("  Status     :", r.get("status"))
        print("  Explanation:", r.get("explanation"))

        for key, value in r.items():
            if key not in {"status", "explanation"}:
                print(f"  {key:<13}: {value}")


def main():

    print("Loading TextSimilarityChecker...")
    checker = TextSimilarityChecker()

    # ============================================================
    # TEST CITATIONS
    # ============================================================

    citations = [
        {
            "title": "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
            "context_sentence": (
                "Retrieval-Augmented Generation (RAG) combines a language model "
                "with an external retrieval system to improve performance on "
                "knowledge-intensive natural language processing tasks."
            ),
            "doi": None,
            "url": None,
        },

        {
            "title": (
                "BERT: Pre-training of Deep Bidirectional Transformers "
                "for Language Understanding"
            ),
            "context_sentence": (
                "BERT is a bidirectional Transformer-based language model "
                "that is pretrained on large amounts of unlabeled text "
                "and can be fine-tuned for downstream NLP tasks."
            ),
            "doi": None,
            "url": None,
        },

        {
            "title": (
                "Sentence-BERT: Sentence Embeddings using "
                "Siamese BERT-Networks"
            ),
            "context_sentence": (
                "Sentence-BERT uses Siamese and triplet network structures "
                "to generate semantically meaningful sentence embeddings "
                "that can be efficiently compared using cosine similarity."
            ),
            "doi": None,
            "url": None,
        },

        {
            "title": "MTEB: Massive Text Embedding Benchmark",
            "context_sentence": (
                "MTEB is a comprehensive benchmark designed to evaluate "
                "text embedding models across a wide range of tasks "
                "and datasets."
            ),
            "doi": None,
            "url": None,
        },

        {
            "title": "Building a RAG Pipeline",
            "context_sentence": (
                "A RAG pipeline typically consists of document ingestion, "
                "text chunking, embedding generation, vector retrieval, "
                "and generation using a language model."
            ),
            "doi": None,
            "url": None,
        },
    ]

    # ============================================================
    # RUN VERIFIER
    # ============================================================

    results = verify_all(citations, checker)

    print_result(
        "TEST - IEEE citations: RAG, BERT, Sentence-BERT, MTEB, RAG Pipeline",
        results
    )


if __name__ == "__main__":
    main()