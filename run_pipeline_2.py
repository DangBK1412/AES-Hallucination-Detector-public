"""
Full pipeline runner: chains all 6 modules built so far into one script.

    1. parse_sections.py            -- Essay Parsing
    2. step_feedback_generation.py  -- AES: generate feedback per criterion
    3. step_claim_extraction_ollama.py -- decompose feedback into claims
    4. step_evidence_retrieval.py   -- find supporting text in the essay
    5. step_minicheck.py            -- NLI-based faithfulness check (optional,
                                        needs a downloaded model -- skipped
                                        gracefully if unavailable)
    6. step_z3.py                   -- Z3 verification of objective criteria

USAGE:
    python run_full_pipeline.py sections.json
    # or, to parse a fresh .md file first:
    python run_full_pipeline.py essay.md --raw

    # or import run_pipeline_collect() from the Flask app (app.py) to get a
    # structured dict instead of printed output -- used to render the
    # Turnitin-style highlighted report + PDF export.

Each stage prints its output before the next stage runs, so you can see
exactly what data flows between modules.
"""

import argparse
import json
import re
import sys
import time

from step01_parse_sections import parse_file, attach_full_text, sections_to_json
from step02_feedback_generation import generate_feedback, mock_generate_feedback, _client as feedback_client
from step03_claim_extraction import decompose_claims, mock_llm_call, call_llm_ollama
from step04_evidence_retrieval import retrieve_evidence
from step05_z3 import extract_facts, verify_rubric_criterion

try:
    from hallucination_checker.check_minicheck import check_feedback_against_essay
    MINICHECK_AVAILABLE = True
except ImportError:
    MINICHECK_AVAILABLE = False

NEGATION_PATTERN = re.compile(r"\b(not|no|never|isn't|doesn't|does not|cannot|can't|thiếu|không)\b", re.I)


def ollama_is_reachable() -> bool:
    try:
        feedback_client.list()
        return True
    except Exception:
        return False


def classify_hallucination_type(minicheck_result: dict, retrieval_entry: dict | None) -> str | None:
    """Intrinsic vs extrinsic hallucination, using signals ALREADY produced
    by Stage 4 (BM25 retrieval score) + Stage 5 (MiniCheck) -- no extra
    model needed, since MiniCheck itself only outputs a binary
    supported/not-supported label (it's a binary fact-checker, not a 3-way
    NLI model), collapsing "essay says the opposite" and "essay never
    mentions this" into the same False.

        - supported=True                          -> None (no hallucination)
        - supported=False AND retrieval found an
          on-topic passage (not flagged "low score") -> "intrinsic"
          (there IS relevant content in the essay about this, but the
          claim contradicts or isn't backed by what's actually there)
        - supported=False AND retrieval found nothing
          on-topic (flagged "low score")           -> "extrinsic"
          (nothing in the essay to check the claim against at all)
    """
    if minicheck_result["supported"]:
        return None
    if retrieval_entry is not None and retrieval_entry.get("low_score"):
        return "extrinsic"
    return "intrinsic"


def run_pipeline_collect(json_path: str, criterion: str, target_section_keyword: str) -> dict:
    """Runs the same 6-stage pipeline as run_pipeline(), but returns a
    structured dict instead of printing -- used by the Flask UI to render
    the highlighted report and export it as a PDF."""
    _start_time = time.perf_counter()
    stage_times = {}  # stage_name -> seconds, populated as each stage finishes -- see run_pipeline() for CLI printout and app.py for the web UI breakdown table

    _t = time.perf_counter()
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    content_sections = [s for s in sections if s["section_type"] == "content"]

    target = next(
        (s for s in content_sections if target_section_keyword.lower() in s["title"].lower()),
        content_sections[0] if content_sections else None,
    )
    if target is None:
        raise ValueError("Report has no content sections to grade.")
    essay_excerpt = target["full_text"] or target["text"]
    stage_times["parsing"] = round(time.perf_counter() - _t, 2)

    _t = time.perf_counter()
    use_ollama = ollama_is_reachable()
    stage_times["ollama_check"] = round(time.perf_counter() - _t, 2)

    # Stage 2 -- Feedback Generation
    _t = time.perf_counter()
    feedback_fn = generate_feedback if use_ollama else mock_generate_feedback
    feedback = feedback_fn(criterion, essay_excerpt)
    stage_times["feedback_generation"] = round(time.perf_counter() - _t, 2)

    # Stage 3 -- Claim Extraction
    _t = time.perf_counter()
    claim_llm_fn = call_llm_ollama if use_ollama else mock_llm_call
    claims = decompose_claims(feedback, llm_call_fn=claim_llm_fn)
    stage_times["claim_extraction"] = round(time.perf_counter() - _t, 2)

    # Stage 4 -- Evidence Retrieval (BM25, offline-safe)
    _t = time.perf_counter()
    retrieval_results = retrieve_evidence(claims, json_path, backend="bm25", top_k=1)

    scores = [r.top_chunks[0]["score"] for r in retrieval_results] if retrieval_results else []
    scores_sorted = sorted(scores)
    threshold = scores_sorted[len(scores_sorted) // 4] if len(scores_sorted) >= 4 else 0  # ~25th percentile

    retrieval_out = []
    flagged_claims = []
    for r in retrieval_results:
        top = r.top_chunks[0]
        is_negation = bool(NEGATION_PATTERN.search(r.claim))
        is_low_score = top["score"] <= threshold
        is_flagged = is_low_score or is_negation
        reason = "negation claim" if is_negation and not is_low_score else ("low score" if is_low_score else "")
        retrieval_out.append({
            "claim": r.claim,
            "top_chunk": top,
            "flagged": is_flagged,
            "reason": reason,
            "low_score": is_low_score,
        })
        if is_flagged:
            flagged_claims.append(r.claim)
    stage_times["evidence_retrieval"] = round(time.perf_counter() - _t, 2)

    # Stage 5 -- Hallucination Detection (MiniCheck, only for flagged claims)
    _t = time.perf_counter()
    minicheck_out = None
    minicheck_error = None
    if flagged_claims and MINICHECK_AVAILABLE:
        try:
            retrieval_by_claim = {r["claim"]: r for r in retrieval_out}
            # Pass each claim its own retrieved chunk as evidence, NOT the
            # whole essay -- see check_feedback_against_essay()'s docstring.
            # For a large real essay this is the difference between ~1s and
            # ~380s per claim, and it's also more accurate (MiniCheck checks
            # the actually-relevant passage instead of the entire document).
            evidence_docs = [retrieval_by_claim[c]["top_chunk"]["text"] for c in flagged_claims]
            mc_results = check_feedback_against_essay(flagged_claims, content_sections, evidence_docs=evidence_docs)
            for mc in mc_results:
                mc["hallucination_type"] = classify_hallucination_type(mc, retrieval_by_claim.get(mc["claim"]))
            minicheck_out = mc_results
        except Exception as e:
            minicheck_error = str(e)
    stage_times["minicheck"] = round(time.perf_counter() - _t, 2)

    # Stage 6 -- Logic Checker (Z3, objective rubric criteria)
    _t = time.perf_counter()
    facts = extract_facts(sections)
    z3_checks = [
        verify_rubric_criterion(facts["n_chapters"], "n_chapters", min_required=6),
        verify_rubric_criterion(facts["n_citations"], "n_citations", min_required=5),
    ]
    stage_times["z3_logic_checker"] = round(time.perf_counter() - _t, 2)

    return {
        "target_section": {"title": target["title"], "page_start": target["page_start"]},
        "criterion": criterion,
        "use_ollama": use_ollama,
        "feedback": feedback,
        "claims": claims,
        "retrieval": retrieval_out,
        "flagged_claims": flagged_claims,
        "minicheck": minicheck_out,
        "minicheck_available": MINICHECK_AVAILABLE,
        "minicheck_error": minicheck_error,
        "facts": facts,
        "z3_checks": z3_checks,
        "elapsed_seconds": round(time.perf_counter() - _start_time, 2),
        "stage_times": stage_times,
    }


def run_pipeline(json_path: str, criterion: str, target_section_keyword: str) -> None:
    print("=" * 70)
    print("STAGE 1 -- Essay Parsing (load already-parsed sections)")
    print("=" * 70)
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    content_sections = [s for s in sections if s["section_type"] == "content"]
    print(f"Loaded {len(sections)} sections ({len(content_sections)} content sections)")

    result = run_pipeline_collect(json_path, criterion, target_section_keyword)

    print(f"Target section: {result['target_section']['title']!r} (page {result['target_section']['page_start']})")
    print(f"\nOllama reachable: {result['use_ollama']} "
          f"({'using real qwen3:4b-instruct' if result['use_ollama'] else 'falling back to mock functions'})")

    print("\n" + "=" * 70)
    print("STAGE 2 -- Feedback Generation (AES)")
    print("=" * 70)
    print(result["feedback"])

    print("\n" + "=" * 70)
    print("STAGE 3 -- Claim Extraction (decompose feedback into atomic claims)")
    print("=" * 70)
    for c in result["claims"]:
        print(f"  - {c}")

    print("\n" + "=" * 70)
    print("STAGE 4 -- Evidence Retrieval (BM25, offline-safe)")
    print("=" * 70)
    for r in result["retrieval"]:
        top = r["top_chunk"]
        status = f"FLAGGED ({r['reason']})" if r["flagged"] else f"found in {top['section_title']!r}"
        print(f"  [{status}] (score={top['score']}) {r['claim']}")

    print("\n" + "=" * 70)
    print("STAGE 5 -- Hallucination Detection (MiniCheck, only for flagged claims)")
    print("=" * 70)
    if not result["flagged_claims"]:
        print("No claims flagged by retrieval -- skipping MiniCheck.")
    elif result["minicheck_available"]:
        if result["minicheck_error"]:
            print(f"MiniCheck model not downloaded/available in this environment: {result['minicheck_error']}")
            print("(Run on a machine with internet access to huggingface.co to use this stage.)")
        else:
            for r in result["minicheck"]:
                if r["supported"]:
                    tag = "supported"
                elif r["hallucination_type"] == "intrinsic":
                    tag = "INTRINSIC -- contradicts essay content"
                else:
                    tag = "EXTRINSIC -- unverifiable, no matching content"
                print(f"  [{tag}] ({r['confidence']}) {r['claim']}")
    else:
        print("MiniCheck module not importable -- skipping this stage.")

    print("\n" + "=" * 70)
    print("STAGE 6 -- Logic Checker (Z3, objective rubric criteria)")
    print("=" * 70)
    print(f"Extracted facts: {result['facts']}")
    for c in result["z3_checks"]:
        icon = "confirmed" if c["verdict"] == "confirmed" else "REFUTED"
        print(f"  [{icon}] {c['criterion']} (observed: {c['observed_value']})")

    print("\n" + "=" * 70)
    print("PIPELINE COMPLETE -- processing time breakdown")
    print("=" * 70)
    stage_labels = {
        "parsing": "Essay Parsing",
        "ollama_check": "Ollama reachability check",
        "feedback_generation": "Stage 2 -- Feedback Generation (LLM)",
        "claim_extraction": "Stage 3 -- Claim Extraction (LLM)",
        "evidence_retrieval": "Stage 4 -- Evidence Retrieval (BM25)",
        "minicheck": "Stage 5 -- Hallucination Detection (MiniCheck)",
        "z3_logic_checker": "Stage 6 -- Logic Checker (Z3)",
    }
    for key, label in stage_labels.items():
        secs = result["stage_times"].get(key, 0)
        print(f"  {label:<45} {secs:>8.2f}s")
    print(f"  {'Total':<45} {result['elapsed_seconds']:>8.2f}s")
    print("=" * 70)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Path to *_sections.json (output of parse_sections.py)")
    parser.add_argument("--raw", action="store_true", help="Treat input as a raw .md file and parse it first")
    parser.add_argument("--criterion", default="System design quality -- does the solution address scalability challenges?")
    parser.add_argument("--section", default="concurrent", help="Keyword to pick which section to grade")
    args = parser.parse_args()

    json_path = args.json_path
    if args.raw:
        sections = parse_file(json_path)
        attach_full_text(sections)
        json_path = json_path.rsplit(".", 1)[0] + "_sections.json"
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(sections_to_json(sections))
        print(f"Parsed raw file -> {json_path}\n")

    run_pipeline(json_path, args.criterion, args.section)
