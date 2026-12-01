"""run_pipeline5_collect() -- the main entry point that ties chunking,
audit, factual_error and contradiction checks together -- moved verbatim
out of run_pipeline_5.py (pure file-split, no logic changes)."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

from step02_feedback_generation import _client as feedback_client
from step03_claim_extraction import call_llm_ollama, mock_llm_call

from .audit_core import _audit_chunk, _find_unsupported_in_chunk
from .chunking import _load_claim_chunks
from .contradiction import _check_contradictions
from .design_spec_filter import _design_spec_exclusion
from .factual_error import _check_factual_errors_in_chunk


def ollama_is_reachable() -> bool:
    try:
        feedback_client.list()
        return True
    except Exception:
        return False


def _resolve_llm_backend(backend: str):
    """Returns (llm_call_fn, backend_label). backend:
      - "ollama" (default): local qwen3:4b -- needs Ollama running, otherwise
        falls back to mock_llm_call (NOT real results).
      - "openai": the OpenAI API (llm_cloud.call_llm_openai, model gpt-4o-mini) --
        faster + allows parallel calls, costs tokens, needs
        OPENAI_API_KEY. See llm_cloud.py."""
    if backend == "openai":
        from llm_cloud import call_llm_openai, openai_is_available
        if not openai_is_available():
            raise RuntimeError(
                "backend='openai' but OPENAI_API_KEY / the openai SDK wasn't found. "
                "pip install openai and set OPENAI_API_KEY (or add it to .env)."
            )
        return call_llm_openai, "openai (gpt-4o-mini)"
    if backend == "ollama":
        use_ollama = ollama_is_reachable()
        return (call_llm_ollama if use_ollama else mock_llm_call), (
            "ollama (qwen3:4b-instruct)" if use_ollama else "MOCK (Ollama unreachable)"
        )
    raise ValueError(f"unsupported backend: {backend!r} (only 'ollama' or 'openai')")


def run_pipeline5_collect(json_path: str, chunk_words: int = 400, max_chunks: int | None = None,
                           unsupported_only: bool = False, progress_cb=None,
                           backend: str = "ollama", max_workers: int = 1,
                           check_factual_errors: bool = False,
                           check_contradictions: bool = False,
                           use_cache: bool = True,
                           self_description_filter: bool = False,
                           llm_call_fn=None) -> dict:
    """progress_cb: if passed, it's called as progress_cb(done_chunks,
    total_chunks) AFTER EACH chunk -- so the UI (app.py running in the background + polling progress)
    shows a progress bar. No effect if left as None.

    backend: 'ollama' (default) or 'openai' -- see _resolve_llm_backend().
    max_workers: >1 -> runs chunks IN PARALLEL (ThreadPoolExecutor). Only
    set >1 with backend='openai' (the API copes with many concurrent requests);
    with local Ollama on 1 small GPU, parallelism doesn't help, keep 1.

    check_factual_errors: True -> adds 1 SEPARATE LLM CALL per chunk checking
    for 'misattributing technology features A<->B' (claim_type='factual_error', severity
    high). Default False (old cost/behavior unchanged); lecturer mode and
    --check-factual-errors turn it on. Only effective when unsupported_only=True.

    use_cache: True (default) -- uses the on-disk cache (.audit_cache/) for all
    3 kinds of LLM calls (classify/audit_full, factual_error, contradiction).
    A chunk/candidate UNCHANGED from the previous run -> the old result is reused,
    the LLM isn't called again. False (--no-cache) -> skips the cache entirely, used when
    debugging or to see the model's real variance.

    self_description_filter (2D-1 -> 2D-4): DEFAULT False -- keeps the old behavior (no extra LLM calls, identical results).
    True = DE-PRIORITIZE MODE (2D-4, eval/changes/2026-10-15_priority_mode.md): NO sentence is dropped; each claim gets
    'priority' ('cao'|'thap') + 'priority_rule'; type (a) sentences -- neutral descriptions of the essay's own system,
    including system requirements -- are 'thap' and sorted LAST. The deterministic rules are in self_description_config.json
    -- see pipeline5/self_description.py. Only effective when unsupported_only=True.

    llm_call_fn (3B-6): DEFAULT None -- keeps the old behavior (_resolve_llm_backend chooses by backend). Pass a function
    prompt -> text to REPLACE the LLM call (e.g. the unified flow: calling OpenAI with a total time limit + its own token
    counting); backend is still used for recording the label."""
    _start = time.perf_counter()
    stage_times = {}
    cache_stats = {"classify": {}, "audit_full": {}, "factual_error": {}, "contradiction": {}, "scope": {}}

    _t = time.perf_counter()
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    all_content = [s["title"] for s in sections if s.get("section_type") == "content"]
    chunks = _load_claim_chunks(sections, max_words_per_chunk=chunk_words)
    if max_chunks is not None:
        chunks = chunks[:max_chunks]
    # Issue 4 (new requirement): traces the chunk count per section -> a section with NO
    # chunk = dropped at the chunking step (e.g. treated as a parent), not
    # "randomly lost" in later steps.
    chunks_by_section: dict[str, int] = {}
    for ch in chunks:
        chunks_by_section[ch["section_title"]] = chunks_by_section.get(ch["section_title"], 0) + 1
    sections_no_chunk = [t for t in all_content if t not in chunks_by_section]
    stage_times["parsing"] = round(time.perf_counter() - _t, 2)
    if progress_cb:
        progress_cb(0, len(chunks))

    _t = time.perf_counter()
    if llm_call_fn is None:
        llm_call_fn, backend_label = _resolve_llm_backend(backend)
    else:
        backend_label = "openai (gpt-4o-mini)" if backend == "openai" else backend
    stage_times["backend_check"] = round(time.perf_counter() - _t, 2)
    if backend == "openai":
        # Reset before running so the usage returned at the end of the function ONLY counts this
        # run (Part 2: tracking OpenAI's prompt-cache AUTO ratio).
        from llm_cloud import reset_openai_usage_summary
        reset_openai_usage_summary()

    _audit_fn = _find_unsupported_in_chunk if unsupported_only else _audit_chunk
    _audit_cache_ns = "classify" if unsupported_only else "audit_full"
    _do_factual = check_factual_errors and unsupported_only

    # Issue Gap-7 #2: previously a per-chunk exception was only printed to the console ("[warn]")
    # and then silently continued with items=[] -- the job still finished "done" but was missing
    # claims without anyone knowing (an incomplete audit looked identical to a complete one).
    # The failed chunks are now counted and returned in the result (failed_chunks) so
    # app.py/the UI shows a clear warning instead of staying silent -- see
    # test_background_audit_tracks_failed_chunks.
    _failed_chunks_lock = Lock()
    failed_chunk_sections: list[str] = []

    def _process_one(chunk):
        try:
            items = _audit_fn(chunk, llm_call_fn, use_cache=use_cache,
                              stats=cache_stats[_audit_cache_ns])
        except Exception as e:
            print(f"[warn] audit chunk that bai ({chunk.get('section_title')!r}): {e}")
            items = []
            with _failed_chunks_lock:
                failed_chunk_sections.append(chunk.get("section_title", ""))
        if _do_factual:
            try:
                items = list(items) + _check_factual_errors_in_chunk(
                    chunk, llm_call_fn, use_cache=use_cache, stats=cache_stats["factual_error"])
            except Exception as e:
                print(f"[warn] factual_error check that bai ({chunk.get('section_title')!r}): {e}")
        for it in items:
            it["section_title"] = chunk["section_title"]
            if unsupported_only:
                # Temporarily keeps the chunk text for the system-spec pre-filter below
                # (it needs to check whether the chunk is "table-heavy"). Removed from the
                # final returned result.
                it["_chunk_text"] = chunk["text"]
        return items

    _t = time.perf_counter()
    claim_entries = []
    if max_workers and max_workers > 1:
        done = 0
        lock = Lock()
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futures = [ex.submit(_process_one, c) for c in chunks]
            for fut in as_completed(futures):
                items = fut.result()
                with lock:
                    claim_entries.extend(items)
                    done += 1
                    if progress_cb:
                        progress_cb(done, len(chunks))
    else:
        for chunk_i, chunk in enumerate(chunks, start=1):
            claim_entries.extend(_process_one(chunk))
            if progress_cb:
                progress_cb(chunk_i, len(chunks))
    stage_times["claim_extraction_and_support_check"] = round(time.perf_counter() - _t, 2)

    n_raw = len(claim_entries)  # Issue 4: total claims the LLM returned, BEFORE dedupe
    raw_by_section: dict[str, int] = {}
    for c in claim_entries:
        raw_by_section[c["section_title"]] = raw_by_section.get(c["section_title"], 0) + 1

    # Safety net: drops DUPLICATE claims by normalized content (lowercase, collapsed
    # whitespace, trailing punctuation removed) -- _load_claim_chunks() already drops parent
    # sections so most duplicates are gone; this only catches the remaining cases where the model
    # phrases the same claim differently in 2 sections. Keeps the first record.
    seen_claims = set()
    deduped = []
    for c in claim_entries:
        key = re.sub(r"\s+", " ", c["claim"].lower()).strip().rstrip(".!?\"'")
        if key in seen_claims:
            continue
        seen_claims.add(key)
        deduped.append(c)
    n_dedupe_dropped = len(claim_entries) - len(deduped)  # Issue 4
    claim_entries = deduped

    if not unsupported_only:
        return {
            "backend": backend_label,
            "use_ollama": backend_label.startswith("ollama"),
            "n_chunks": len(chunks),
            "claims": claim_entries,
            "unsupported_only": unsupported_only,
            "elapsed_seconds": round(time.perf_counter() - _start, 2),
            "stage_times": stage_times,
            "failed_chunks": len(failed_chunk_sections),
            "failed_chunk_sections": failed_chunk_sections,
        }

    # --- System-spec pre-filter: separates real claims from table rows of
    #     use-cases / requirements / actors -- see _design_spec_exclusion().
    kept, excluded = [], []
    chunk_of = {}   # id(claim) -> (section_title, chunk_text) -- cho bo loc tu mo ta (2D-1)
    n_candidates = len(claim_entries)
    kept_by_section: dict[str, int] = {}
    excl_by_section: dict[str, int] = {}
    for c in claim_entries:
        st = c.get("section_title", "")
        _chunk_text = c.pop("_chunk_text", "")
        chunk_of[id(c)] = (st, _chunk_text)
        # factual_error = WRONG content -> always kept, never treated as a
        # "system-spec table row" even if a pattern matches.
        why = (None if c.get("claim_type") == "factual_error"
               else _design_spec_exclusion(c["claim"], st, _chunk_text))
        if why:
            excluded.append({
                "claim": c["claim"],
                "claim_vi": c.get("claim_vi", c["claim"]),
                "section_title": st,
                "exclude_reason": why,
                "suggested_action": "no_action_needed",
            })
            excl_by_section[st] = excl_by_section.get(st, 0) + 1
        else:
            kept.append(c)
            kept_by_section[st] = kept_by_section.get(st, 0) + 1

    # Step 3: 1 cross-section pass AFTER the kept list exists -- compares positive
    # self-assessment sentences with the Testing chapter's figures. Findings are merged STRAIGHT into
    # kept (claim_type='contradicted_by_evidence', severity high) and counted
    # as new candidates (n_candidates += ...).
    n_contradictions = 0
    if check_contradictions and unsupported_only:
        _t = time.perf_counter()
        contra = _check_contradictions(kept, sections, llm_call_fn, max_workers=max_workers,
                                       use_cache=use_cache, stats=cache_stats["contradiction"])
        stage_times["contradiction_check"] = round(time.perf_counter() - _t, 2)
        for f in contra:
            kept.append(f)
            kept_by_section[f["section_title"]] = kept_by_section.get(f["section_title"], 0) + 1
        n_contradictions = len(contra)
        n_candidates += n_contradictions

    # 2D-1: drops the flag on sentences describing the essay's own system (rule a), keeps (b)/(c). Runs AFTER the
    # contradiction check so that step's candidate set doesn't change.
    self_desc_stats = None
    if self_description_filter:
        from .self_description import apply_filter
        _t = time.perf_counter()
        kept, sd_excl, self_desc_stats = apply_filter(kept, lambda c: chunk_of.get(id(c), (c.get("section_title", ""), "")),
                                                      llm_call_fn, use_cache=use_cache, stats=cache_stats["scope"])
        stage_times["self_description_filter"] = round(time.perf_counter() - _t, 2)
        kept_by_section = {}
        for c in kept:
            kept_by_section[c["section_title"]] = kept_by_section.get(c["section_title"], 0) + 1
        for e in sd_excl:
            excluded.append(e)
            excl_by_section[e["section_title"]] = excl_by_section.get(e["section_title"], 0) + 1

    severity_counts = {"high": 0, "medium": 0, "low": 0, "excluded": len(excluded)}
    for c in kept:
        severity_counts[c["severity"]] += 1
    n_review_flagged = sum(1 for c in kept if c.get("review_flag"))  # Issue 2 (new requirement)

    # Issue 4: checks the counts DON'T drift -- fails loudly if the total of the severity buckets
    # (+ excluded) doesn't equal the total candidate claims. Catches group/dedupe bugs early.
    bucket_sum = severity_counts["high"] + severity_counts["medium"] + severity_counts["low"]
    if bucket_sum != len(kept):
        raise AssertionError(
            f"[run_pipeline_5] severity buckets {dict(severity_counts)} sum to {bucket_sum} "
            f"but kept has {len(kept)} claims -- 1 claim has a severity outside high/medium/low.")
    if len(kept) + len(excluded) != n_candidates:
        raise AssertionError(
            f"[run_pipeline_5] kept {len(kept)} + excluded {len(excluded)} = "
            f"{len(kept) + len(excluded)} != candidates {n_candidates} -- claim bi mat hoac dem 2 lan.")

    # Prints cache stats: "N/M ... from cache, K ... new LLM calls" for each
    # active namespace (skipping unused namespaces, e.g. audit_full while
    # running unsupported_only).
    _CACHE_NS_LABEL = {
        "classify": "Classification", "audit_full": "Audit (full mode)",
        "factual_error": "factual_error check", "contradiction": "contradiction check",
        "scope": "self-description scope (2D-1)",
    }
    for ns, st in cache_stats.items():
        hits, misses = st.get("hits", 0), st.get("misses", 0)
        total = hits + misses
        if total == 0:
            continue
        print(f"[cache] {_CACHE_NS_LABEL.get(ns, ns)}: {hits}/{total} chunks from cache, "
              f"{misses} chunks with new LLM calls")

    # Part 2: OpenAI AUTOMATICALLY caches the prompt prefix (not controllable from
    # code) when the structure is right: static instructions ALWAYS FIRST, dynamic
    # content (chunk/claim+evidence) ALWAYS LAST -- see the PROMPTs at the top of the
    # file. Only for OBSERVING the actual hit rate, no effect on the logic.
    openai_usage = None
    if backend == "openai":
        from llm_cloud import get_openai_usage_summary
        openai_usage = get_openai_usage_summary()
        if openai_usage["calls"]:
            pt = openai_usage["prompt_tokens"]
            pct = (100 * openai_usage["cached_tokens"] / pt) if pt else 0
            print(f"[openai cache] {openai_usage['calls']} lenh goi that -> {pt} prompt token "
                  f"({openai_usage['cached_tokens']} OpenAI tu cache = {pct:.0f}%), "
                  f"{openai_usage['completion_tokens']} completion token")

    # Issue 4: traces the funnel per section -- to verify the Actor table / 5.1.1 etc.
    # are REALLY processed (have chunks, raw claims, go through the whole pipeline) rather than
    # "randomly lost". A section with chunks but raw=0 => the LLM flagged nothing
    # (valid); a section with no chunks => dropped at the chunking step (parent-skip).
    trace_sections = sorted(
        set(list(chunks_by_section) + list(raw_by_section)),
        key=lambda t: t,
    )
    per_section_trace = [{
        "section": t,
        "chunks": chunks_by_section.get(t, 0),
        "raw_claims": raw_by_section.get(t, 0),
        "kept": kept_by_section.get(t, 0),
        "excluded": excl_by_section.get(t, 0),
    } for t in trace_sections]

    return {
        "backend": backend_label,
        "use_ollama": backend_label.startswith("ollama"),
        "n_chunks": len(chunks),
        # Issue 4: the full funnel raw -> dedupe -> candidates -> (excluded | kept)
        "funnel": {
            "raw_claims": n_raw,
            "dedupe_dropped": n_dedupe_dropped,
            "candidates": n_candidates,
            "excluded": len(excluded),
            "kept": len(kept),
        },
        "n_candidates": n_candidates,
        "cache_stats": cache_stats,                  # {'classify': {'hits':.., 'misses':..}, ...}
        "openai_usage": openai_usage,                 # None neu backend != 'openai'
        "n_review_flagged": n_review_flagged,       # Issue 2 (new requirement)
        "sections_no_chunk": sections_no_chunk,      # Issue 4: sections dropped at the chunking step
        "per_section_trace": per_section_trace,      # Issue 4
        # The list of content-section titles IN DOCUMENT ORDER -- lecturer mode
        # uses it to attach unnumbered subsections (bullet '• Flexible'...) to
        # the right parent chapter.
        "content_sections_ordered": all_content,
        "check_factual_errors": _do_factual,   # Step 2: whether the factual_error check ran
        "n_factual_errors": sum(1 for c in kept if c.get("claim_type") == "factual_error"),
        "check_contradictions": bool(check_contradictions and unsupported_only),  # Step 3
        "n_contradictions": n_contradictions,
        "self_description_filter": bool(self_description_filter),   # 2D-1
        "self_description_stats": self_desc_stats,                  # 2D-1
        "claims": kept,
        "excluded": excluded,
        "severity_counts": severity_counts,
        "unsupported_only": unsupported_only,
        "elapsed_seconds": round(time.perf_counter() - _start, 2),
        "stage_times": stage_times,
        "failed_chunks": len(failed_chunk_sections),
        "failed_chunk_sections": failed_chunk_sections,
    }
