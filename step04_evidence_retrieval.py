"""
The Evidence Retrieval module: for 1 feedback sentence (claim), finds the most relevant
passage in the essay itself (not a web search -- see the explanation in an earlier
chat turn: this is a FEVER-style problem over a CLOSED store, just 1 essay).

2 BACKENDS:
  - "bm25": no model download needed, runs offline right away -- used to TEST the pipeline
            LOGIC first, and as a baseline for comparison in the thesis.
  - "bge_m3": the REAL backend per the chosen technology (dense embeddings,
            better semantic understanding than BM25) -- needs a model download from HuggingFace,
            only runs on a machine with internet access to huggingface.co.

SETUP for the bge_m3 backend:
    pip install -U FlagEmbedding
"""

import json
import re
from dataclasses import dataclass

import numpy as np
from rank_bm25 import BM25Okapi


@dataclass
class RetrievedEvidence:
    claim: str
    top_chunks: list[dict]  # each dict: {"text":..., "score":..., "section_title":...}


# ---------------------------------------------------------------------------
# Step 1 -- Prepare chunks from the split JSON file (parse_sections.py)
# Split further if a section is too long, so the returned evidence isn't diluted.
# ---------------------------------------------------------------------------
def load_chunks(json_path: str, max_words_per_chunk: int = 150) -> list[dict]:
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)

    chunks = []
    for s in sections:
        if s["section_type"] != "content":
            continue
        text = s.get("full_text") or s.get("text") or ""
        if not text.strip():
            continue

        words = text.split()
        for i in range(0, len(words), max_words_per_chunk):
            chunk_text = " ".join(words[i:i + max_words_per_chunk])
            chunks.append({
                "text": chunk_text,
                "section_title": s["title"],
                "page_start": s["page_start"],
            })
    return chunks


# ---------------------------------------------------------------------------
# Backend 1 -- BM25 (offline, runs right away, used for tests/baseline)
# ---------------------------------------------------------------------------
def _tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


class BM25Retriever:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        tokenized = [_tokenize(c["text"]) for c in chunks]
        self.bm25 = BM25Okapi(tokenized)

    def retrieve(self, claim: str, top_k: int = 3) -> list[dict]:
        scores = self.bm25.get_scores(_tokenize(claim))
        top_idx = np.argsort(scores)[::-1][:top_k]
        return [
            {**self.chunks[i], "score": round(float(scores[i]), 3)}
            for i in top_idx
        ]

    def retrieve_batch(self, claims: list[str], top_k: int = 3) -> list[list[dict]]:
        """BM25 is already fast enough (milliseconds/claim) so no real batching is needed --
        only for the same interface as BGEM3Retriever.retrieve_batch(), so
        retrieve_evidence() calls it uniformly regardless of backend."""
        return [self.retrieve(c, top_k=top_k) for c in claims]


# ---------------------------------------------------------------------------
# Backend 2 -- BGE-M3 (real embeddings, needs internet access to HuggingFace)
# ---------------------------------------------------------------------------
class BGEM3Retriever:
    def __init__(self, chunks: list[dict]):
        from FlagEmbedding import BGEM3FlagModel  # late import, avoiding an error if not installed
        import torch
        self.chunks = chunks
        # TESTED FOR REAL: forcing fp32 on the CPU (on the hypothesis that fp16 without a GPU would be
        # slower) was actually SLOWER than fp16 (844s vs 689s per 10 claims,
        # see intrinsic_report_week4.md) -- most likely because fp16 uses less
        # memory bandwidth, and on a CPU the bottleneck is usually memory
        # bandwidth, not whether there are fp16 tensor cores. use_fp16=True is
        # KEPT fixed (as in the original).
        #
        # Automatically runs on the GPU if the machine has one (torch.cuda.is_available()) --
        # tens to hundreds of times faster than the CPU for exactly this kind of computation
        # (big matrix multiplications across many transformer layers), see the explanation
        # in intrinsic_report_week4.md. Only matters when the right
        # CUDA build of torch is installed (torch+cu1xx, not torch+cpu).
        self._device = "cuda:0" if torch.cuda.is_available() else "cpu"
        self.model = BGEM3FlagModel("BAAI/bge-m3", use_fp16=True, devices=self._device)
        texts = [c["text"] for c in chunks]
        self.chunk_embeddings = self.model.encode(texts)["dense_vecs"]  # [N, dim]
        self._chunk_norms = np.linalg.norm(self.chunk_embeddings, axis=1)

    def unload(self) -> None:
        """Frees VRAM right after Stage 4 finishes -- CALLED EXPLICITLY
        (not automatically in __del__, since __del__ isn't guaranteed to run at the right time)
        instead of leaving the BGE-M3 model in VRAM until the process
        exits. Important because VRAM is only 4GB and must be shared with the
        Ollama model (qwen3:4b) in Stages 2/3/5 -- keeping both models in
        VRAM at once easily causes OOM. Safe to call several times / with no GPU
        (does nothing when running on the CPU)."""
        import gc
        import torch
        del self.model
        gc.collect()
        if self._device.startswith("cuda"):
            torch.cuda.empty_cache()

    def retrieve(self, claim: str, top_k: int = 3) -> list[dict]:
        claim_emb = self.model.encode([claim])["dense_vecs"][0]  # [dim]
        sims = self.chunk_embeddings @ claim_emb / (
            self._chunk_norms * np.linalg.norm(claim_emb) + 1e-8
        )
        top_idx = np.argsort(sims)[::-1][:top_k]
        return [
            {**self.chunks[i], "score": round(float(sims[i]), 4)}
            for i in top_idx
        ]

    def retrieve_batch(self, claims: list[str], top_k: int = 3) -> list[list[dict]]:
        """TESTED FOR REAL: putting all claims into 1 single model.encode(claims)
        call was actually SLOWER than calling encode([1 claim]) separately for each
        claim (862s vs 689s per 10 claims, see intrinsic_report_week4.md) --
        most likely because the library has to PAD every claim to the length of the LONGEST
        claim in the batch before computing, wasting work on the shorter
        claims instead of saving anything. The loop calling retrieve() separately
        for each claim is KEPT (the fastest benchmarked version), and
        retrieve_batch() is ONLY used as an interface uniform with BM25Retriever, not
        merging encode() into 1 call again until a new benchmark
        proves otherwise."""
        return [self.retrieve(c, top_k=top_k) for c in claims]


# ---------------------------------------------------------------------------
# A unified API -- 1 shared function, the backend chosen via a parameter
# ---------------------------------------------------------------------------
def retrieve_evidence(claims: list[str], json_path: str, backend: str = "bm25", top_k: int = 3) -> list[RetrievedEvidence]:
    chunks = load_chunks(json_path)
    if not chunks:
        raise ValueError("No content section found in the JSON file.")

    if backend == "bm25":
        retriever = BM25Retriever(chunks)
    elif backend == "bge_m3":
        retriever = BGEM3Retriever(chunks)
    else:
        raise ValueError(f"Unsupported backend: {backend}")

    # Called ONCE for ALL claims (retrieve_batch) instead of looping
    # claim by claim -- for the bge_m3 backend that's the main optimization (see the
    # BGEM3Retriever.retrieve_batch() docstring); for bm25 it doesn't affect
    # performance (already fast enough) but shares 1 interface for simplicity.
    all_top_chunks = retriever.retrieve_batch(claims, top_k=top_k)

    results = []
    for claim, top_chunks in zip(claims, all_top_chunks):
        # Prints the claim + the chunks BM25/bge_m3 judged the most relevant evidence
        # -- lets you see directly on the console (even when running via the web,
        # see the server log) which essay passage BM25 is matching each claim to.
        print(f"\n[evidence_retrieval] Claim: {claim}")
        for chunk in top_chunks:
            preview = chunk["text"][:120].replace("\n", " ")
            print(f"  [score={chunk['score']:>7}] ({chunk['section_title']}) {preview!r}")
        results.append(RetrievedEvidence(claim=claim, top_chunks=top_chunks))

    # Frees VRAM as soon as Stage 4 is done (only meaningful for bge_m3,
    # BM25Retriever has no unload()) -- avoids leaving the BGE-M3 model
    # in the 4GB GPU while Stages 2/3/5 still need VRAM for Ollama.
    if hasattr(retriever, "unload"):
        retriever.unload()

    return results


if __name__ == "__main__":
    example_claims = [
        "Hệ thống sử dụng Apache Kafka để giải quyết vấn đề nhiều người dùng đồng thời.",
        "Ứng dụng dùng MongoDB làm cơ sở dữ liệu chính trong kiến trúc MERN stack.",
        "Bài viết có đề cập đến việc sử dụng Docker để đóng gói container.",  # a claim NOT actually in the essay -> tests catching hallucination
    ]
    
    claims = [
        " The essay is well organized",           
        "The essay uses Apache Kafka to handle concurrent users",
        "The essay uses MongoDB as the primary database",
        "The essay uses Docker to containerize each microservice",
        "The argument in the conclusion is not entirely convincing",
    ]

    results = retrieve_evidence(claims, r"C:\Users\anhem\Downloads\citation_checker\output2_sections.json", backend="bge_m3", top_k=2)

    for r in results:
        print(f"\nClaim: {r.claim}")
        for chunk in r.top_chunks:
            preview = chunk["text"][:80].replace("\n", " ")
            print(f"  [score={chunk['score']:6.2f}] ({chunk['section_title']}) {preview!r}")