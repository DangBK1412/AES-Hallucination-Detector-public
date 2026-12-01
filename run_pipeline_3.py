"""
Full pipeline runner -- SAME 6 stages as run_pipeline_2.py, PLUS a new
stage 3 that grounds Feedback Generation with real-world web knowledge
before the claims are decomposed:

    1. parse_sections.py            -- Essay Parsing
    2. step_feedback_generation.py  -- AES: generate feedback per criterion
    3. knowledge_base.py            -- NEW: auto-extract topic keywords from
                                        the essay excerpt, retrieve semantically
                                        related web content, inject it into the
                                        feedback prompt as grounding context
                                        (best-effort: skipped, not fatal, if
                                        MongoDB isn't reachable)
    4. step_claim_extraction_ollama.py -- decompose feedback into claims
    5. step_evidence_retrieval.py   -- find supporting text in the essay
    6. step_minicheck.py            -- NLI-based faithfulness check (optional,
                                        needs a downloaded model -- skipped
                                        gracefully if unavailable)
    7. step_z3.py                   -- Z3 verification of objective criteria

USAGE:
    python run_pipeline_3.py sections.json
    # or, to parse a fresh .md file first:
    python run_pipeline_3.py essay.md --raw

    # or import run_pipeline_collect() to get a structured dict instead of
    # printed output.

Each stage prints its output before the next stage runs, so you can see
exactly what data flows between modules. See run_pipeline_2.py for the
version WITHOUT knowledge-base grounding (kept unchanged/side-by-side).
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
from run_pipeline_5 import _BARE_QUALITY_RE, _SYSTEM_BEHAVIOR_RE

try:
    from hallucination_checker.check_minicheck import check_feedback_against_essay
    MINICHECK_AVAILABLE = True
except ImportError:
    MINICHECK_AVAILABLE = False

NEGATION_PATTERN = re.compile(r"\b(not|no|never|isn't|doesn't|does not|cannot|can't|thiếu|không)\b", re.I)


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Linearly interpolated percentile (like numpy.percentile's default),
    working CORRECTLY for EVERY list size -- even just 1-3 values.

    Replaces the old `scores_sorted[len // 4] if len >= 4 else 0`:
    the old way made the threshold COLLAPSE TO 0 when an essay produced too few claims
    (<4), so `is_low_score = score <= 0` was almost NEVER true even with
    really weak evidence (a BM25 score is always > 0) -- a real bug that was
    found: 1 claim with a clearly weak BM25 score (8.896, only ~1/4 of the
    strongest claim's 33.641 in the same 3-claim grading batch) was still treated as
    "not low_score" only because the threshold was disabled, leading to it being
    wrongly labelled intrinsic instead of the more accurate extrinsic."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    k = (len(sorted_values) - 1) * pct
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f)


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


def _is_subjective_unformalizable(claim: str) -> bool:
    """Proxy for _reclassify()'s self_assessment/unattributed_quality_claim
    decision -- NOT the full function (that needs an LLM-seeded initial
    claim_type this pipeline doesn't produce). Approximation: a bare quality/
    experience adjective (_BARE_QUALITY_RE) present AND the sentence isn't an
    objective system-behavior description (_SYSTEM_BEHAVIOR_RE) -- matches
    the one branch in _reclassify() that doesn't depend on an initial label.

    KNOWN LIMITATION (do not shorten this comment): this proxy has NOT been
    through the same false-positive-correction iterations that the real
    _reclassify() in run_pipeline_5.py went through (see that file's
    docstrings/comments referencing "Issue 2", "Issue 3", "Point 1", "Point 3" for
    the history of fixes). It may over- or under-exclude claims relative to
    the real 9-category classifier -- known limitation, not a bug. If a
    criterion's score looks wrong, check sc1_n_excluded_subjective in the
    score dict first before assuming SC1/SC2/SC3 or the Z3 facts are wrong."""
    return bool(_BARE_QUALITY_RE.search(claim)) and not bool(_SYSTEM_BEHAVIOR_RE.search(claim))


def _compute_criterion_score(
    claims: list[str],
    retrieval_by_claim: dict,
    content_sections: list[dict],
    z3_checks: list[dict],
) -> dict:
    """D1 (grounded -- the ratio of claims MiniCheck confirms as supported, continuous
    0-1) + D2 (no_contradiction -- no claim labelled "intrinsic")
    + D3 (structural -- Z3, see step05_z3.py) -> 1 score 0-10 for the criterion/
    section just graded. The returned fields STILL keep the names sc1_*/sc2_*/sc3_* (not
    renamed to d1_*/d2_*/d3_*) to reduce churn for app.py/templates/tests
    reading these names -- "D1/D2/D3" are only concept names in the design
    document, "SC1/SC2/SC3" remain the actual field names.

    [NEW ARCHITECTURE -- Phase 1, replacing the old flagged_claims architecture]
    D1 AND D2 NOW HAVE THE SAME SCOPE: both consider ALL valid_claims (subjective
    ones excluded), NO LONGER distinguishing "flagged_claims" (previously only ~50-70% of
    claims were chosen by BM25 percentile for MiniCheck to assess for D2/the banner,
    while D1 was assessed separately over a wider scope) -- that WAS the root of the
    "scope-mismatch" bug found and temporarily patched with a cross-warning in the UI
    (see the git history/earlier report). This architecture removes it at the root: there is
    only 1 SINGLE MiniCheck call on valid_claims, shared by D1
    (the supported ratio) and D2 (whether any claim is intrinsic) AND by
    result["minicheck"] shown in the UI (see _run_stage4_to_6() -- no
    separate MiniCheck for "flagged_claims" anymore).

    HISTORY (kept to explain why the old design was like that): originally D2/SC2 ONLY
    considered flagged_claims because 1 experiment extending SC2 to all claims (like D1)
    gave SC2=FALSE for almost EVERY essay -- even good essays with no real
    contradiction -- because most "not low_score" claims were still scored
    unsupported by MiniCheck (a paraphrase not matching 100%, not a real contradiction).
    This NEW DESIGN decision ACCEPTS that trade-off (D2=FALSE will happen
    more often) in exchange for removing scope-mismatch entirely --
    see the Phase 1 rollout report for the measured before/after figures on
    13 essays (how much the D2=FALSE rate rose).

    ALL thresholds (0.7, min 5 claims) and score bands ([0,3]/[3,6]/[3,10]) below
    are UNCALIBRATED PLACEHOLDERS -- there's no real grader data yet
    to calibrate with (see aes_current_state.md).

    TRIED CALIBRATING the 0.7 threshold (after the non-determinism fix temperature=0+
    seed=42 made r stable across runs -- see the earlier fix report): run
    on 13 essays (11 test_reports/*.md fixtures + 2 REAL student theses
    in output/), the measured r spanned [0.0, 0.667] -- NO essay reached
    0.7, and the "good" essay (report_01_good_match.md, r=0.333) was LOWER than
    the essay named "unsupported_claims" (report_05, r=0.5). There's NO clear
    boundary between good/poor essays in this data -- it's not just a
    small-sample issue (13 essays is around the 10-15 minimum), but EVIDENCE
    that r OVERLAPS between the 2 groups, so the DECISION IS TO KEEP 0.7 (not forcing
    an artificially "calibrated" number out of data that isn't reliable enough) instead of
    switching to another value with no firmer basis. See the calibration
    report for the full data table + the proposed way to collect more real data
    before fixing the threshold.

    The formula (instead of the old flat if/else): uses 1 single continuous ratio `r`
    throughout, instead of SC1's separate TRUE/FALSE deciding the branch --
    avoiding the bug "SC2,SC3 both TRUE but a low SC1 still lands on the floor of the
    [3,10] band" (found and fixed before coding):
        SC2=FALSE                -> band [0,3],  position = 3*r
        SC2=TRUE, SC3=FALSE      -> band [3,6],  position = 3+3*r
        SC2=TRUE, SC3=TRUE       -> band [3,10], position = 3+7*r
    r=None (no valid claim to check) -> the middle of that band.

    The SC1 status (true/false/undetermined) is ONLY a qualitative display (badge),
    NOT used to choose the formula branch -- the actual score always uses the continuous `r`
    directly."""
    excluded = [c for c in claims if _is_subjective_unformalizable(c)]
    excluded_set = set(excluded)
    valid_claims = [c for c in claims if c not in excluded_set]
    n_excluded = len(excluded)
    print(f"[scoring] D1/D2: excluded {n_excluded}/{len(claims)} claims as subjective "
          f"(the _is_subjective_unformalizable proxy, NOT run_pipeline_5.py's real _reclassify()).")

    r = None
    n_supported = 0
    sc2_intrinsic_claims = []
    minicheck_error = None
    mc_by_claim: dict = {}  # claim text -> mc_results entry (supported/hallucination_type) -- used to build claim_details below, for the UI "Score breakdown" showing each claim (see report_result.html), AND for _run_stage4_to_6() to reuse as result["minicheck"] (1 SINGLE MiniCheck call, no separate 2nd call for "flagged_claims" as before)

    if valid_claims and MINICHECK_AVAILABLE:
        try:
            evidence_docs = [retrieval_by_claim[c]["top_chunk"]["text"] for c in valid_claims]
            mc_results = check_feedback_against_essay(valid_claims, content_sections, evidence_docs=evidence_docs)
            for mc in mc_results:
                mc["hallucination_type"] = classify_hallucination_type(mc, retrieval_by_claim.get(mc["claim"]))
                mc_by_claim[mc["claim"]] = mc
                if mc["supported"]:
                    n_supported += 1
                elif mc["hallucination_type"] == "intrinsic":
                    # NEW ARCHITECTURE: no more "and in flagged_claims" condition
                    # as before -- D2 considers ALL valid_claims, the same scope as D1.
                    sc2_intrinsic_claims.append(mc["claim"])
            r = n_supported / len(valid_claims)
        except Exception as e:
            minicheck_error = str(e)
    elif not MINICHECK_AVAILABLE:
        minicheck_error = "MiniCheck not available -- D1 undetermined"

    # Details of EACH claim considered for SC1/SC2 -- transparency for the UI (requirement:
    # the instructor sees which claims were excluded as subjective, which claims
    # MiniCheck confirmed supported/intrinsic/extrinsic, instead of just 2
    # aggregate numbers r/sc2_status). Keeps the ORIGINAL claim ORDER (before
    # splitting excluded/valid) so the UI shows them in the order claim extraction returned.
    sc2_intrinsic_set = set(sc2_intrinsic_claims)
    sc1_sc2_claim_details = []
    for c in claims:
        if c in excluded_set:
            sc1_sc2_claim_details.append({
                "claim": c, "excluded_subjective": True,
                "supported": None, "hallucination_type": None, "sc2_flagged": False,
            })
        else:
            mc = mc_by_claim.get(c)
            sc1_sc2_claim_details.append({
                "claim": c, "excluded_subjective": False,
                "supported": mc["supported"] if mc else None,
                "hallucination_type": mc["hallucination_type"] if mc else None,
                "sc2_flagged": c in sc2_intrinsic_set,
                # The raw MiniCheck probability (BEFORE applying MINICHECK_SUPPORTED_
                # THRESHOLD) -- stored for OFFLINE re-evaluation whenever the
                # threshold changes, without rerunning the whole pipeline (6-9 minutes/essay). See
                # hallucination_checker/check_minicheck.py::
                # MINICHECK_SUPPORTED_THRESHOLD.
                "minicheck_confidence": mc["confidence"] if mc else None,
            })

    # [NEW ARCHITECTURE] n_intrinsic_outside_sc2_scope IS NOW AN INVARIANT CHECK,
    # no longer a gap to warn about in the UI: D2 and the "Suspicious-Passage
    # Index" banner now SHARE 1 MiniCheck source (minicheck_results below) and
    # SHARE the scope (all valid_claims) -- mathematically, this result
    # is ALWAYS = 0 from now on (n_intrinsic_total and len(sc2_intrinsic_claims)
    # both count over EXACTLY 1 set). This computation is kept (cheap, no
    # extra MiniCheck call) as a guard: if someone later accidentally splits the 2
    # scopes again (regressing to the old architecture), this value will become > 0 again and show
    # immediately. See the Phase 1 rollout report for the empirical confirmation = 0.
    n_intrinsic_total = sum(1 for d in sc1_sc2_claim_details if d["hallucination_type"] == "intrinsic")
    n_intrinsic_outside_sc2_scope = n_intrinsic_total - len(sc2_intrinsic_claims)

    n_valid = len(valid_claims)
    if r is None or n_valid < 5:
        sc1_status = "undetermined"
    else:
        sc1_status = "true" if r >= 0.7 else "false"

    sc2_status = len(sc2_intrinsic_claims) == 0
    sc3_status = all(c["verdict"] == "confirmed" for c in z3_checks) if z3_checks else True

    if not sc2_status:
        lo, hi, band = 0.0, 3.0, "[0,3] (SC2=FALSE, internal contradiction)"
    elif not sc3_status:
        lo, hi, band = 3.0, 6.0, "[3,6] (SC3=FALSE, missing chapters/citations)"
    else:
        lo, hi, band = 3.0, 10.0, "[3,10] (SC2,SC3 both TRUE)"

    if r is None:
        score = (lo + hi) / 2
        position_note = "r=None (no valid claim to check) -- fallback to the middle of the band"
    else:
        score = lo + (hi - lo) * r
        position_note = f"r={r:.3f} -> {lo}+{hi - lo}*{r:.3f}"

    return {
        "score_0_10": round(score, 2),
        "score_band": band,
        "is_placeholder_uncalibrated": True,
        "sc1_status": sc1_status,
        "sc1_ratio": round(r, 3) if r is not None else None,
        "sc1_n_valid_claims": n_valid,
        "sc1_n_supported": n_supported,
        "sc1_n_excluded_subjective": n_excluded,
        "sc1_minicheck_error": minicheck_error,
        "sc2_status": sc2_status,
        "sc2_intrinsic_claims": sc2_intrinsic_claims,
        "sc3_status": sc3_status,
        "position_note": position_note,
        "sc1_sc2_claim_details": sc1_sc2_claim_details,
        "n_intrinsic_total": n_intrinsic_total,
        "n_intrinsic_outside_sc2_scope": n_intrinsic_outside_sc2_scope,
        # The RAW MiniCheck results (claim/supported/confidence/hallucination_type),
        # for _run_stage4_to_6() to reuse as result["minicheck"] instead of
        # calling MiniCheck a second time separately -- merging 2 calls into 1, see the docstring.
        "minicheck_results": list(mc_by_claim.values()),
        "minicheck_error": minicheck_error,
    }


def _run_stage4_to_6(claims: list[str], json_path: str, sections: list[dict], content_sections: list[dict]) -> dict:
    """Stage 4 (BM25 retrieval) -> Stage 5 (MiniCheck) -> Stage 6 (Z3),
    split out of run_pipeline_collect() so it can be reused by
    run_pipeline_collect_merged() too -- the input claims can come from 1
    section or from feedback ALREADY MERGED across several sections, the logic of these 3 stages
    doesn't change (retrieval still always scans ALL content_sections).

    [NEW ARCHITECTURE -- Phase 1] There's no "flagged_claims" concept anymore
    (previously = claims with a BM25 score <= THIS BATCH's 25th percentile, OR
    matching NEGATION_PATTERN -- 1 RELATIVE STATISTICAL threshold used to CHOOSE a
    subset of claims for MiniCheck to assess). MiniCheck now runs ONLY ONCE,
    on ALL valid_claims, inside _compute_criterion_score() --
    that result (score["minicheck_results"]) is reused as
    result["minicheck"] here, NO LONGER calling MiniCheck a second time separately as
    before (cutting cost: from ~1.5-1.7x the number of claims down to 1x, see the design
    report). `is_low_score` (BM25 percentile) IS STILL KEPT -- no longer
    used to CHOOSE which claims get assessed, only to CLASSIFY
    intrinsic/extrinsic (see classify_hallucination_type()), a completely different
    purpose, unrelated to the scope-mismatch that was fixed."""
    stage_times = {}

    _t = time.perf_counter()
    retrieval_results = retrieve_evidence(claims, json_path, backend="bm25", top_k=1)

    scores = [r.top_chunks[0]["score"] for r in retrieval_results] if retrieval_results else []
    scores_sorted = sorted(scores)
    threshold = _percentile(scores_sorted, 0.25)

    retrieval_out = []
    for r in retrieval_results:
        top = r.top_chunks[0]
        is_negation = bool(NEGATION_PATTERN.search(r.claim))
        is_low_score = top["score"] <= threshold
        reason = "negation claim" if is_negation and not is_low_score else ("low score" if is_low_score else "")
        retrieval_out.append({
            "claim": r.claim,
            "top_chunk": top,
            "reason": reason,
            "low_score": is_low_score,
        })
    retrieval_by_claim = {r["claim"]: r for r in retrieval_out}
    stage_times["evidence_retrieval"] = round(time.perf_counter() - _t, 2)

    _t = time.perf_counter()
    facts = extract_facts(sections)
    z3_checks = [
        verify_rubric_criterion(facts["n_chapters"], "n_chapters", min_required=6),
        verify_rubric_criterion(facts["n_citations"], "n_citations", min_required=5),
    ]
    stage_times["z3_logic_checker"] = round(time.perf_counter() - _t, 2)

    # D1/D2/D3 -- the 1 SINGLE MiniCheck call happens inside this function,
    # on ALL valid_claims -- its result is shared by the scores AND the
    # UI highlight/banner (see minicheck_out below).
    _t = time.perf_counter()
    score = _compute_criterion_score(claims, retrieval_by_claim, content_sections, z3_checks)
    stage_times["minicheck"] = round(time.perf_counter() - _t, 2)

    minicheck_out = score["minicheck_results"] if score["minicheck_results"] else None

    return {
        "retrieval": retrieval_out,
        "minicheck": minicheck_out,
        "minicheck_available": MINICHECK_AVAILABLE,
        "minicheck_error": score["minicheck_error"],
        "facts": facts,
        "z3_checks": z3_checks,
        "score": score,
        "stage_times": stage_times,
    }


def run_pipeline_collect(json_path: str, criterion: str, target_section_keyword: str,
                          ollama_reachable: bool | None = None) -> dict:
    """Runs the same 6-stage pipeline as run_pipeline(), but returns a
    structured dict instead of printing -- used by the Flask UI to render
    the highlighted report and export it as a PDF.

    ollama_reachable: the ollama_is_reachable() result already known by the caller (e.g.
    app.py checked it earlier at pre-flight). Passed in to avoid TOCTOU: if
    this function called ollama_is_reachable() again on its own, Ollama might have dropped
    off the network between the 2 checks, and previously that made the function silently fall back to
    mock_generate_feedback/mock_llm_call without reporting any error -- reproducing
    exactly the bug commit 95be04a set out to fix, just at a different check point (see
    test_run_pipeline_collect_silently_mocks_on_toctou_race).

    If None (e.g. called directly from a CLI/test not via app.py), the function checks
    ollama_is_reachable() itself as before. In BOTH CASES, if the result is
    False, the function RAISES RuntimeError IMMEDIATELY instead of falling into the mock -- exactly
    as run_pipeline_collect_merged() does."""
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
    use_ollama = ollama_is_reachable() if ollama_reachable is None else ollama_reachable
    if not use_ollama:
        raise RuntimeError(
            "Ollama LLM backend unreachable -- STOPPED before running the AES "
            "pipeline (not running on mock data)."
        )
    stage_times["ollama_check"] = round(time.perf_counter() - _t, 2)

    # If no criterion is passed (empty/None) -- infers 1 criterion MATCHING
    # THE ESSAY'S TOPIC instead of always using 1 generic default sentence, based
    # on the essay's own Abstract/Background (see criterion_inference.py).
    _t = time.perf_counter()
    criterion_auto_inferred = False
    if not criterion:
        from criterion_inference import infer_grading_criterion, FALLBACK_CRITERION
        if use_ollama:
            criterion = infer_grading_criterion(sections)
        else:
            criterion = FALLBACK_CRITERION
        criterion_auto_inferred = True
    stage_times["criterion_inference"] = round(time.perf_counter() - _t, 2)

    # Stage 3 -- Knowledge Base grounding (best-effort). If MongoDB isn't
    # running / pymongo-faiss isn't installed, it's skipped, NOT breaking the pipeline --
    # feedback is still produced as in run_pipeline_2.py (just without external
    # grounding).
    _t = time.perf_counter()
    kb = None
    grounding_terms = []
    try:
        # Uses the process-wide shared singleton (get_shared_knowledge_base)
        # instead of a new KnowledgeBase() each time -- avoids reloading the SBERT model +
        # re-pinging MongoDB + rebuilding FAISS on every pipeline run (~14s each
        # before the fix, see the get_shared_knowledge_base() docstring).
        from knowledge_base import get_shared_knowledge_base
        kb = get_shared_knowledge_base()
        grounding_terms, _new_docs = kb.auto_ingest(essay_excerpt)
    except Exception as e:
        kb = None
        grounding_error = str(e)
    else:
        grounding_error = None
    stage_times["knowledge_base_grounding"] = round(time.perf_counter() - _t, 2)

    _t = time.perf_counter()
    # Stage 2 -- Feedback Generation (grounded with Stage 3's knowledge_base)
    # The connection is NO LONGER closed (kb.close()) after each run -- kb is now
    # a process-wide shared singleton, and closing it here would force the next call
    # to reopen from scratch, losing exactly the benefit just optimized.
    feedback_fn = generate_feedback if use_ollama else mock_generate_feedback
    feedback = feedback_fn(criterion, essay_excerpt, knowledge_base=kb)
    stage_times["feedback_generation"] = round(time.perf_counter() - _t, 2)

    # Stage 3 -- Claim Extraction
    _t = time.perf_counter()
    claim_llm_fn = call_llm_ollama if use_ollama else mock_llm_call
    claims = decompose_claims(feedback, llm_call_fn=claim_llm_fn)
    stage_times["claim_extraction"] = round(time.perf_counter() - _t, 2)

    # Stage 4-6 -- Evidence Retrieval (BM25) -> MiniCheck -> Z3 (shared
    # with run_pipeline_collect_merged(), see _run_stage4_to_6())
    stage_4_to_6 = _run_stage4_to_6(claims, json_path, sections, content_sections)
    stage_times.update(stage_4_to_6.pop("stage_times"))

    return {
        "target_section": {"title": target["title"], "page_start": target["page_start"]},
        "criterion": criterion,
        "criterion_auto_inferred": criterion_auto_inferred,
        "use_ollama": use_ollama,
        "grounding_terms": grounding_terms,
        "grounding_error": grounding_error,
        "feedback": feedback,
        "claims": claims,
        "elapsed_seconds": round(time.perf_counter() - _start_time, 2),
        "stage_times": stage_times,
        **stage_4_to_6,
    }


def run_pipeline_collect_merged(json_path: str, criterion: str, section_keywords: list[str]) -> dict:
    """Grades SEVERAL sections but MERGES them into 1 SINGLE RESULT, unlike
    run_pipeline_collect_multi() (which grades and returns N separate results):

        Stage 2 (generating feedback) -- still runs SEPARATELY for EACH section, using
        that section's own excerpt -- KEEPING the original design reason
        (giving the LLM several sections at once produces generic feedback,
        hard to split into claims/find concrete evidence for -- see the
        generate_feedback() docstring).

        Stage 3 (claim splitting) onward -- MERGES all the sections' feedback
        into 1 text, then splits claims ONLY ONCE on that
        merged text -- yielding MORE claims, covering more sections,
        checked (Stage 4-6) together in 1 single batch instead of
        N separate batches.

    In other words: Stage 2 stays "narrow" (only looking at 1 section each time, avoiding vagueness),
    but Stage 3 onward is "wide" (merging several feedback sources, checking
    them together once) -- combining the strengths of both approaches discussed."""
    # This function is currently NOT called by app.py (only run_pipeline_collect() is
    # called from the web). It still hard-blocks early here -- in case someone later wires this
    # function into the web or calls it directly from a CLI meaning to use it FOR REAL -- so as not to
    # repeat the silent mock-fallback bug (feedback_fn/claim_llm_fn below
    # automatically falling back to mock_generate_feedback/mock_llm_call without telling anyone)
    # fixed in app.py's report_scan().
    if not ollama_is_reachable():
        raise RuntimeError(
            "Ollama LLM backend unreachable -- STOPPED before running the AES "
            "pipeline (not running on mock data)."
        )

    _start_time = time.perf_counter()
    stage_times = {}

    _t = time.perf_counter()
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    content_sections = [s for s in sections if s["section_type"] == "content"]

    targets = []
    for keyword in section_keywords:
        target = next((s for s in content_sections if keyword.lower() in s["title"].lower()), None)
        if target is not None:
            targets.append(target)
        else:
            print(f"[warn] No content section matched keyword {keyword!r} -- skipped.")
    if not targets:
        raise ValueError("None of the given section keywords matched any content section.")
    stage_times["parsing"] = round(time.perf_counter() - _t, 2)

    _t = time.perf_counter()
    use_ollama = ollama_is_reachable()
    stage_times["ollama_check"] = round(time.perf_counter() - _t, 2)

    _t = time.perf_counter()
    criterion_auto_inferred = False
    if not criterion:
        from criterion_inference import infer_grading_criterion, FALLBACK_CRITERION
        criterion = infer_grading_criterion(sections) if use_ollama else FALLBACK_CRITERION
        criterion_auto_inferred = True
    stage_times["criterion_inference"] = round(time.perf_counter() - _t, 2)

    _t = time.perf_counter()
    kb = None
    grounding_terms_all = []
    grounding_error = None
    try:
        from knowledge_base import get_shared_knowledge_base
        kb = get_shared_knowledge_base()
        for target in targets:
            excerpt = target["full_text"] or target["text"]
            terms, _new_docs = kb.auto_ingest(excerpt)
            grounding_terms_all.extend(t for t in terms if t not in grounding_terms_all)
    except Exception as e:
        kb = None
        grounding_error = str(e)
    stage_times["knowledge_base_grounding"] = round(time.perf_counter() - _t, 2)

    # Stage 2 -- 1 feedback generation SEPARATELY for EACH section (keeping its specific excerpt)
    _t = time.perf_counter()
    feedback_fn = generate_feedback if use_ollama else mock_generate_feedback
    per_section_feedback = []
    for target in targets:
        excerpt = target["full_text"] or target["text"]
        fb = feedback_fn(criterion, excerpt, knowledge_base=kb)
        per_section_feedback.append({"section_title": target["title"], "feedback": fb})
    # Merged into 1 single text, clearly marking which section each feedback belongs to
    # -- so the LLM in Stage 3 (claim splitting) still knows the context, even though
    # it processes them together once.
    combined_feedback = "\n\n".join(
        f"[Section: {p['section_title']}]\n{p['feedback']}" for p in per_section_feedback
    )
    stage_times["feedback_generation"] = round(time.perf_counter() - _t, 2)

    # Stage 3 -- claims split ONLY ONCE on the MERGED feedback
    _t = time.perf_counter()
    claim_llm_fn = call_llm_ollama if use_ollama else mock_llm_call
    claims = decompose_claims(combined_feedback, llm_call_fn=claim_llm_fn)
    stage_times["claim_extraction"] = round(time.perf_counter() - _t, 2)

    # Stage 4-6 -- as usual, on ALL the merged claims
    stage_4_to_6 = _run_stage4_to_6(claims, json_path, sections, content_sections)
    stage_times.update(stage_4_to_6.pop("stage_times"))

    return {
        "target_sections": [{"title": t["title"], "page_start": t["page_start"]} for t in targets],
        "per_section_feedback": per_section_feedback,
        "criterion": criterion,
        "criterion_auto_inferred": criterion_auto_inferred,
        "use_ollama": use_ollama,
        "grounding_terms": grounding_terms_all,
        "grounding_error": grounding_error,
        "feedback": combined_feedback,
        "claims": claims,
        "elapsed_seconds": round(time.perf_counter() - _start_time, 2),
        "stage_times": stage_times,
        **stage_4_to_6,
    }


def run_pipeline_collect_multi(json_path: str, criterion: str, section_keywords: list[str]) -> list[dict]:
    """Grades SEVERAL sections, EACH section COMPLETELY INDEPENDENT through
    run_pipeline_collect() -- a separate Stage 2-6 batch (feedback/claim/
    retrieval/minicheck/z3) for EACH keyword, not merging essay_excerpt
    -- avoiding diluted information (see the chat discussion: merging several sections
    into 1 makes feedback generic, hard to split into claims/find concrete
    evidence). Skips (no raise) any section matching no keyword, printing a
    warning stderr-style instead of crashing the grading batch of the remaining
    sections."""
    results = []
    for keyword in section_keywords:
        try:
            result = run_pipeline_collect(json_path, criterion, keyword)
        except ValueError as e:
            print(f"[warn] Skipping section keyword {keyword!r}: {e}")
            continue
        result["section_keyword"] = keyword
        results.append(result)
        # From the 2nd keyword on, REUSE the criterion already used (no need to
        # auto-infer again -> calling Ollama again -- several sections) and keep the
        # criterion consistent across the sections in the same grading run.
        criterion = result["criterion"]
    return results


def _print_pipeline_result(result: dict) -> None:
    """Prints the whole result of 1 grading run (1 section) -- split out of
    run_pipeline() so it can be reused by the multi-section mode
    (run_pipeline_multi)."""
    if "target_sections" in result:
        titles = ", ".join(f"{t['title']!r} (page {t['page_start']})" for t in result["target_sections"])
        print(f"Target sections ({len(result['target_sections'])}, merged): {titles}")
    else:
        print(f"Target section: {result['target_section']['title']!r} (page {result['target_section']['page_start']})")
    print(f"\nOllama reachable: {result['use_ollama']} "
          f"({'using real qwen3:4b-instruct' if result['use_ollama'] else 'falling back to mock functions'})")
    if result["criterion_auto_inferred"]:
        print(f"Criterion (auto-inferred from Abstract/Background, none was given): {result['criterion']!r}")
    else:
        print(f"Criterion: {result['criterion']!r}")

    print("\n" + "=" * 70)
    print("STAGE 2/3 -- Feedback Generation (AES), grounded via knowledge_base.py")
    print("=" * 70)
    if result["grounding_terms"]:
        print(f"Grounding terms (auto-extracted, from knowledge_base.py): {result['grounding_terms']}")
    elif result["grounding_error"]:
        print(f"Grounding skipped (knowledge_base unavailable): {result['grounding_error']}")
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
        status = f"low score ({r['reason']})" if r["low_score"] else f"found in {top['section_title']!r}"
        print(f"  [{status}] (score={top['score']}) {r['claim']}")

    print("\n" + "=" * 70)
    print("STAGE 5 -- Hallucination Detection (MiniCheck, on all valid claims)")
    print("=" * 70)
    if not result["minicheck"]:
        print("No valid claims to check -- skipping MiniCheck.")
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
        "criterion_inference": "Criterion auto-inference (Abstract/Background)",
        "knowledge_base_grounding": "Stage 3 -- Knowledge Base grounding (MongoDB+FAISS)",
        "feedback_generation": "Stage 2 -- Feedback Generation (LLM)",
        "claim_extraction": "Stage 3 -- Claim Extraction (LLM)",
        "evidence_retrieval": "Stage 4 -- Evidence Retrieval (BM25)",
        "minicheck": "Stage 5 -- Hallucination Detection (MiniCheck)",
        "z3_logic_checker": "Stage 6 -- Logic Checker (Z3)",
    }
    for key, label in stage_labels.items():
        secs = result["stage_times"].get(key, 0)
        print(f"  {label:<52} {secs:>8.2f}s")
    print(f"  {'Total':<52} {result['elapsed_seconds']:>8.2f}s")
    print("=" * 70)


def run_pipeline(json_path: str, criterion: str, target_section_keyword: str) -> None:
    """Grades 1 single section -- the OLD behavior, kept for compatibility
    with previous callers."""
    print("=" * 70)
    print("STAGE 1 -- Essay Parsing (load already-parsed sections)")
    print("=" * 70)
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    content_sections = [s for s in sections if s["section_type"] == "content"]
    print(f"Loaded {len(sections)} sections ({len(content_sections)} content sections)")

    result = run_pipeline_collect(json_path, criterion, target_section_keyword)
    _print_pipeline_result(result)


def run_pipeline_multi(json_path: str, criterion: str, section_keywords: list[str]) -> None:
    """Grades SEVERAL sections, printing each section's result INDEPENDENTLY --
    see the run_pipeline_collect_multi() docstring for why they aren't merged."""
    print("=" * 70)
    print("STAGE 1 -- Essay Parsing (load already-parsed sections)")
    print("=" * 70)
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    content_sections = [s for s in sections if s["section_type"] == "content"]
    print(f"Loaded {len(sections)} sections ({len(content_sections)} content sections)")
    print(f"Grading {len(section_keywords)} section(s), independently, keyword by keyword: {section_keywords}")

    results = run_pipeline_collect_multi(json_path, criterion, section_keywords)

    for i, result in enumerate(results, start=1):
        print("\n" + "#" * 70)
        print(f"# SECTION {i}/{len(results)} -- keyword: {result['section_keyword']!r}")
        print("#" * 70)
        _print_pipeline_result(result)

    print("\n" + "=" * 70)
    print(f"ALL {len(results)} SECTION(S) COMPLETE -- total time: "
          f"{sum(r['elapsed_seconds'] for r in results):.2f}s")
    print("=" * 70)


def run_pipeline_merged(json_path: str, criterion: str, section_keywords: list[str]) -> None:
    """Grades SEVERAL sections, MERGING the feedback before claim splitting -- see the
    run_pipeline_collect_merged() docstring."""
    print("=" * 70)
    print("STAGE 1 -- Essay Parsing (load already-parsed sections)")
    print("=" * 70)
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    content_sections = [s for s in sections if s["section_type"] == "content"]
    print(f"Loaded {len(sections)} sections ({len(content_sections)} content sections)")
    print(f"Grading {len(section_keywords)} section(s), MERGED before claim extraction: {section_keywords}")

    result = run_pipeline_collect_merged(json_path, criterion, section_keywords)
    _print_pipeline_result(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Path to *_sections.json (output of parse_sections.py)")
    parser.add_argument("--raw", action="store_true", help="Treat input as a raw .md file and parse it first")
    parser.add_argument(
        "--criterion", default=None,
        help="Rubric criterion. Omit to auto-infer from the essay's Abstract/Background (criterion_inference.py).",
    )
    parser.add_argument(
        "--section", default="concurrent",
        help="Keyword to pick which section to grade. Pass multiple, "
             "comma-separated keywords (e.g. --section \"concurrent,risk pipeline,zalopay\") "
             "to grade several sections -- see --merge for how they're combined.",
    )
    parser.add_argument(
        "--merge", action="store_true",
        help="With multiple --section keywords: generate feedback separately per section "
             "(keeps each Stage 2 call specific/grounded) but MERGE all feedback together "
             "before claim extraction, so Stage 3 onward runs ONCE on more, broader-coverage "
             "claims. Without this flag, multiple sections are graded fully INDEPENDENTLY "
             "instead (separate claims/evidence/MiniCheck run per section, not merged).",
    )
    args = parser.parse_args()

    json_path = args.json_path
    if args.raw:
        sections = parse_file(json_path)
        attach_full_text(sections)
        json_path = json_path.rsplit(".", 1)[0] + "_sections.json"
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(sections_to_json(sections))
        print(f"Parsed raw file -> {json_path}\n")

    section_keywords = [s.strip() for s in args.section.split(",") if s.strip()]
    if len(section_keywords) > 1 and args.merge:
        run_pipeline_merged(json_path, args.criterion, section_keywords)
    elif len(section_keywords) > 1:
        run_pipeline_multi(json_path, args.criterion, section_keywords)
    else:
        run_pipeline(json_path, args.criterion, section_keywords[0] if section_keywords else "")
