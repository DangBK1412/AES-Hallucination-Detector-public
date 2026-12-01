"""
Test for classify_hallucination_type() (run_pipeline_2.py) -- the
intrinsic-vs-extrinsic hallucination classifier built on top of MiniCheck.

Part 1: pure unit tests on classify_hallucination_type() itself (fast,
deterministic, no model needed) -- covers all 3 branches plus the "no
matching retrieval entry" edge case.

Part 2: integration test through the REAL Stage 4 (BM25 retrieval) + Stage 5
(MiniCheck) pipeline, with hand-picked claims -- bypasses feedback
generation / claim extraction on purpose, since those are irrelevant to
what's being tested here and would make results non-deterministic depending
on whether Ollama happens to be running.

USAGE:
    python test_intrinsic_classification.py
        Run the built-in regression tests above (synthetic essay, known
        expected outcomes, hard assertions).

    python test_intrinsic_classification.py path/to/essay.md
        Explore mode: run a handful of generic claims against a REAL
        essay's content sections through the same retrieval+MiniCheck+
        classify pipeline, and just print the results (no assertions --
        there's no known ground truth for an arbitrary file).

    python test_intrinsic_classification.py path/to/essay.md "claim one" "claim two" ...
        Same, but with your own claims instead of the generic defaults.

    For testing against a real essay with REAL generated claims (not
    hand-picked), use run_pipeline_1.py instead:
        python run_pipeline_1.py path/to/essay.md --mode full
"""

import json
import os
import sys

from run_pipeline_2 import NEGATION_PATTERN, classify_hallucination_type
from step01_parse_sections import parse_file, attach_full_text
from step04_evidence_retrieval import retrieve_evidence
from hallucination_checker.check_minicheck import check_feedback_against_essay


# ---------------------------------------------------------------------------
# Shared: run a batch of claims through Stage 4 (BM25) + Stage 5 (MiniCheck)
# + classify_hallucination_type(), against a given *_sections.json.
# ---------------------------------------------------------------------------

def classify_claims(claims: list[str], sections: list[dict], sections_json_path: str) -> list[dict]:
    retrieval_results = retrieve_evidence(claims, sections_json_path, backend="bm25", top_k=1)
    scores = [r.top_chunks[0]["score"] for r in retrieval_results]
    # Same ~25th-percentile threshold run_pipeline_2.py's Stage 4 uses.
    scores_sorted = sorted(scores)
    threshold = scores_sorted[len(scores_sorted) // 4] if len(scores_sorted) >= 4 else 0
    print(f"BM25 scores: {dict(zip(claims, scores))} (threshold={threshold})")

    retrieval_out = []
    for r in retrieval_results:
        top = r.top_chunks[0]
        is_negation = bool(NEGATION_PATTERN.search(r.claim))
        is_low_score = top["score"] <= threshold
        retrieval_out.append({
            "claim": r.claim,
            "flagged": is_low_score or is_negation,
            "low_score": is_low_score,
            "top_chunk": top,
        })

    content_sections = [s for s in sections if s.get("section_type") == "content"]
    # Pass each claim its own retrieved chunk as evidence -- NOT the whole
    # essay (see check_feedback_against_essay()'s docstring). Without this,
    # a large real essay (dozens/hundreds of sections) takes minutes PER
    # CLAIM instead of ~1s: confirmed directly on output3.md (121 sections)
    # -- ~380s/claim joining the whole essay vs ~1s/claim with just the
    # retrieved chunk.
    evidence_docs = [r["top_chunk"]["text"] for r in retrieval_out]
    mc_results = check_feedback_against_essay(claims, content_sections, evidence_docs=evidence_docs)
    retrieval_by_claim = {r["claim"]: r for r in retrieval_out}
    for mc in mc_results:
        mc["hallucination_type"] = classify_hallucination_type(mc, retrieval_by_claim.get(mc["claim"]))
        tag = mc["hallucination_type"] or ("supported" if mc["supported"] else "unsupported (no retrieval match)")
        print(f"  [{tag:>28}] (conf={mc['confidence']}) {mc['claim']}")

    return mc_results


# ---------------------------------------------------------------------------
# Explore mode: run claims against a REAL .md file's content
# ---------------------------------------------------------------------------

DEFAULT_EXPLORE_CLAIMS = [
    "The essay does not use any caching mechanism.",
    "The essay does not discuss scalability.",
    "The essay does not mention its testing strategy.",
    "The essay does not describe its deployment process.",
    "The essay does not mention any third-party integrations.",
]

# run_pipeline_2.py's Stage 4 threshold only becomes the real ~25th
# percentile when there are >= 4 claims; below that it silently falls back
# to a flat 0 cutoff. On real essays (positive BM25 scores) that fallback
# marks EVERY claim as "found evidence" regardless of topic, so every
# unsupported claim comes back "intrinsic" no matter what the claim or
# essay actually says -- looks like "changing the input does nothing"
# because the input stopped mattering. Pad up to this floor automatically
# so explore mode can't silently hit that trap.
MIN_CLAIMS_FOR_THRESHOLD = 4


def explore_md_file(md_path: str, claims: list[str] | None = None) -> None:
    sections = parse_file(md_path)
    attach_full_text(sections)
    sections_dicts = [
        {"level": s.level, "title": s.title, "section_type": s.section_type,
         "page_start": s.page_start, "text": s.text, "full_text": s.full_text}
        for s in sections
    ]
    n_content = sum(1 for s in sections_dicts if s["section_type"] == "content")
    if n_content == 0:
        print(f"No content sections found in {md_path} -- nothing to classify.")
        return

    tmp_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_explore_intrinsic_sections.json")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(sections_dicts, f)

    claims = list(claims) if claims else list(DEFAULT_EXPLORE_CLAIMS)
    if len(claims) < MIN_CLAIMS_FOR_THRESHOLD:
        filler = [c for c in DEFAULT_EXPLORE_CLAIMS if c not in claims]
        n_needed = MIN_CLAIMS_FOR_THRESHOLD - len(claims)
        added = filler[:n_needed]
        print(f"Only {len(claims)} claim(s) given -- padding with {len(added)} filler claim(s) so the "
              f"retrieval threshold isn't degenerate (see MIN_CLAIMS_FOR_THRESHOLD comment). Added:")
        for c in added:
            print(f"  + {c}")
        print()
        claims += added

    print(f"{md_path}: {n_content} content section(s), testing {len(claims)} claim(s)\n")
    try:
        classify_claims(claims, sections_dicts, tmp_path)
    finally:
        os.remove(tmp_path)


# ---------------------------------------------------------------------------
# Part 1 -- unit tests on the classifier itself
# ---------------------------------------------------------------------------

def test_classify_unit() -> None:
    supported = {"claim": "x", "supported": True, "confidence": 0.9}
    unsupported = {"claim": "x", "supported": False, "confidence": 0.1}

    # supported=True -> never a hallucination, regardless of retrieval signal
    assert classify_hallucination_type(supported, {"low_score": True}) is None
    assert classify_hallucination_type(supported, {"low_score": False}) is None
    assert classify_hallucination_type(supported, None) is None

    # supported=False -> split by whether retrieval found on-topic content
    assert classify_hallucination_type(unsupported, {"low_score": True}) == "extrinsic"
    assert classify_hallucination_type(unsupported, {"low_score": False}) == "intrinsic"

    # No matching retrieval entry at all (claim wasn't in the retrieval
    # batch) -- can't confirm "nothing found", so defaults to intrinsic
    # rather than silently assuming extrinsic.
    assert classify_hallucination_type(unsupported, None) == "intrinsic"

    print("Part 1 (unit tests on classify_hallucination_type) -- all passed")


# ---------------------------------------------------------------------------
# Part 2 -- integration test through real BM25 retrieval + MiniCheck
# ---------------------------------------------------------------------------

def test_classify_integration(tmp_json_path: str) -> None:
    # Multiple distinct-topic chapters, not one short paragraph: BM25 needs
    # a real corpus of several chunks to discriminate "on-topic" from
    # "off-topic" -- a single tiny chunk degenerates (near-uniform negative
    # scores from corpus-size-1 IDF), which is exactly what broke the first
    # version of this test (see git history / conversation).
    chapters = {
        "CHAPTER 1. CONCURRENCY": (
            "The system uses Apache Kafka to handle concurrent users during peak "
            "traffic, absorbing bursts of events from thousands of simultaneous "
            "connections without overwhelming the backend."
        ),
        "CHAPTER 2. DATA STORAGE": (
            "MongoDB is used as the primary database, storing student records as "
            "flexible documents with a schema that adapts to different course types."
        ),
        "CHAPTER 3. FRONTEND": (
            "The frontend is built with React and communicates with the backend "
            "over a REST API secured by JSON Web Tokens."
        ),
        "CHAPTER 4. TESTING": (
            "Automated tests cover unit, integration, and end-to-end scenarios "
            "using pytest and Selenium, run automatically in the CI pipeline."
        ),
        "CHAPTER 5. DEPLOYMENT": (
            "The application is deployed to a Kubernetes cluster with horizontal "
            "pod autoscaling based on CPU and memory usage."
        ),
    }
    sections = [
        {"level": 1, "title": title, "section_type": "content", "page_start": i + 1,
         "text": text, "full_text": text}
        for i, (title, text) in enumerate(chapters.items())
    ]
    with open(tmp_json_path, "w", encoding="utf-8") as f:
        json.dump(sections, f)

    claims = [
        "The system uses Apache Kafka to handle concurrent users.",          # true -> supported
        "The system uses RabbitMQ, not Kafka, to handle concurrent users.",  # on-topic (matches Ch.1), contradicts -> intrinsic
        "The system supports biometric login via fingerprint scanning.",     # off-topic, no matching chapter -> extrinsic
        "The application supports voice-controlled navigation.",             # off-topic, no matching chapter -> extrinsic
        "MongoDB stores student records as flexible documents.",             # true -> supported
        "Automated tests run in the CI pipeline using pytest.",              # true -> supported
    ]
    # 2 clearly off-topic claims (vs 1 before) so the ~25th-percentile
    # threshold lands on THOSE, not on the on-topic RabbitMQ claim's own
    # score by coincidence -- see the assertion failure this replaced.

    mc_results = classify_claims(claims, sections, tmp_json_path)
    by_claim = {mc["claim"]: mc for mc in mc_results}

    assert by_claim[claims[0]]["supported"] is True
    assert by_claim[claims[0]]["hallucination_type"] is None

    # XFAIL TRK-001 (eval/BACKLOG.md) -- NOT a flaky test: this assertion was written for the
    # library's MiniCheck threshold of 0.5. After calibrating the absolute threshold
    # MINICHECK_SUPPORTED_THRESHOLD=0.03 (2026-09-22, deliberate: 94% of "intrinsic" claims in practice
    # weren't real contradictions), the RabbitMQ claim's confidence of 0.0451 >= 0.03 makes it count as
    # "supported". Measured 2026-09-24: 0.0451 (the other claims: 0.0044 / 0.0046 / 0.98 / 0.95).
    # Remove the xfail once D2's semantics change or the threshold is re-chosen.
    rabbit = by_claim[claims[1]]
    if rabbit["supported"] is True:
        print(f"XFAIL TRK-001: RabbitMQ claim supported=True conf={rabbit.get('confidence')} "
              f"(threshold 0.03) -- reproduced as expected")
    else:
        assert rabbit["hallucination_type"] == "intrinsic", f"got {rabbit['hallucination_type']!r}"
        print("XPASS TRK-001: RabbitMQ claim is now unsupported+intrinsic -- REMOVE the xfail branch")

    assert by_claim[claims[2]]["supported"] is False, "expected the biometric-login claim to come back unsupported"
    assert by_claim[claims[2]]["hallucination_type"] == "extrinsic", (
        f"expected extrinsic, got {by_claim[claims[2]]['hallucination_type']!r}"
    )

    print("\nPart 2 (integration test through real retrieval + MiniCheck) -- all passed")


if __name__ == "__main__":
    from tests.model_cache import skip_without_minicheck
    skip_without_minicheck("test_intrinsic_classification")
    if len(sys.argv) > 1:
        explore_md_file(sys.argv[1], claims=sys.argv[2:] or None)
    else:
        test_classify_unit()

        tmp_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test_intrinsic_sections.json")
        try:
            test_classify_integration(tmp_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
