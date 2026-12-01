"""Disk cache for per-chunk/per-candidate LLM results -- moved verbatim out
of run_pipeline_5.py (pure file-split, no logic changes).

FIX (file-split correctness, not a logic change): _CACHE_DIR used to be
derived from run_pipeline_5.py's own location at the repo root
(os.path.dirname(os.path.abspath(__file__))). Now that this code lives one
directory deeper (pipeline5/cache.py), the SAME expression would resolve to
<repo_root>/pipeline5/.audit_cache instead of <repo_root>/.audit_cache --
an accidental behavior change from the split. Goes up one extra level to
keep the cache in the exact same place as before.
"""

import hashlib
import json
import os
from threading import Lock

# =====================================================================
# An ON-DISK CACHE of LLM results per chunk/candidate -- ADDITIVE, no change to
# behavior/results: downstream (_reclassify(), the various guardrails...) always
# RE-RUNS on the RAW TEXT taken from the cache exactly as if just really called -- it only avoids
# CALLING THE LLM AGAIN when the prompt (chunk/claim content + template) hasn't changed since
# the previous run.
#
# Cache key = sha256(PROMPT_VERSION[namespace] + the FULLY RENDERED prompt).
# Since the rendered prompt INCLUDES both the dynamic content (chunk text / claim + evidence
# list -- see _check_contradictions: prompt = claim + the whole evidence_block,
# so this key is NATURALLY a key per (claim, evidence list) PAIR as required,
# with no special handling) AND the static template, this hash AUTOMATICALLY invalidates when:
#   (a) the chunk/claim/evidence content changes (the rendered prompt differs), OR
#   (b) the prompt template is edited (e.g. adding/removing 1 instruction line -- the rendered
#       prompt differs even for the same chunk).
# PROMPT_VERSION is a MANUAL "escape hatch" -- bump it to force-bust the cache
# even WITHOUT editing the prompt text (e.g. to refresh the whole cache once).
# =====================================================================
_CACHE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".audit_cache"
)
_PROMPT_VERSION = {
    "classify": "v1",          # UNSUPPORTED_ONLY_PROMPT (_find_unsupported_in_chunk)
    "audit_full": "v1",        # COMBINED_CLAIM_AUDIT_PROMPT (_audit_chunk, che do day du)
    "factual_error": "v1",     # FACTUAL_ERROR_PROMPT (Step 2)
    "contradiction": "v1",     # CONTRADICTION_PROMPT (Step 3)
}
_CACHE_LOCK = Lock()


def _cache_key(namespace: str, prompt: str) -> str:
    version = _PROMPT_VERSION.get(namespace, "v1")
    return hashlib.sha256(f"{version}\x00{prompt}".encode("utf-8")).hexdigest()


def _cache_path(namespace: str, key: str) -> str:
    # 1 flat .audit_cache/ folder, file names distinguished by namespace
    # (e.g. classify_<hash>.json, factual_error_<hash>.json).
    return os.path.join(_CACHE_DIR, f"{namespace}_{key}.json")


def _cache_get(namespace: str, key: str) -> str | None:
    p = _cache_path(namespace, key)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None    # cache hong -> coi nhu miss, goi LLM lai binh thuong


def _cache_set(namespace: str, key: str, raw: str) -> None:
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        with open(_cache_path(namespace, key), "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False)
    except OSError:
        pass    # the cache is a cost optimization, it must NOT fail the audit if the disk write fails


def _cached_llm_call(llm_call_fn, namespace: str, prompt: str, use_cache: bool = True,
                     stats: dict | None = None, label: str = "") -> str:
    """Calls llm_call_fn(prompt) WITH an on-disk CACHE (.audit_cache/). Returns
    exactly the RAW TEXT llm_call_fn(prompt) would return (from the cache or a real call).

    use_cache=False -> skips the cache ENTIRELY (no read, no write) -- used
    for --no-cache when debugging / to see the model's real variance.
    stats: a dict {'hits':int,'misses':int} ACCUMULATED UNDER A LOCK -- several
    chunks/candidates may run in parallel (ThreadPoolExecutor)."""
    def _bump(k):
        if stats is not None:
            with _CACHE_LOCK:
                stats[k] = stats.get(k, 0) + 1

    if not use_cache:
        _bump("misses")
        return llm_call_fn(prompt)

    key = _cache_key(namespace, prompt)
    cached = _cache_get(namespace, key)
    if cached is not None:
        _bump("hits")
        if label:
            print(f"[cache hit] {namespace} - {label}")
        return cached

    raw = llm_call_fn(prompt)
    _bump("misses")
    _cache_set(namespace, key, raw)
    return raw
