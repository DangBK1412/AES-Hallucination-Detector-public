# -*- coding: utf-8 -*-
"""
Calls the LOCAL LLM via Ollama (round 33 "2A-2") -- shared by rubric_stream_detect.py (Layer 2) and
rubric_llm_extract.py (Task 3). EXACTLY the same convention already used in step03_claim_extraction.py: model
"qwen3:4b-instruct", temperature=0, a fixed seed, host http://127.0.0.1:11434 -- does NOT use an external LLM
service (per the "everything runs locally" constraint).

KEYED CACHE (round "2A-2d", task 2b) -- key = (model digest, prompt hash). The rubric reader's prompt ALWAYS embeds
the unit text directly (quote-grounded, see rubric_llm_extract.py), so the prompt hash ALREADY covers the unit
text's hash -- no separate extra key is needed. The cache is STORED ON DISK (eval_scratch/ollama_call_cache.json) so
results stay IDENTICAL across SCRIPT RE-RUNS (not just within one process) -- this is the ONLY way to guarantee
reproducibility with certainty, since fixing temperature=0/seed/num_ctx/top_k/top_p does NOT guarantee bit-identical
results across different process launches (the order of floating-point reduction on the GPU depends on how batches
are arranged by the KV-cache, as noted in ollama_config.py -- a llama.cpp/Ollama phenomenon that CANNOT be fixed at
the application layer). The cache can be disabled with `use_cache=False` (used to MEASURE real variance, see
eval/measure_rubric_reader.py --no-cache).
"""
import hashlib
import json
import re
import threading
from pathlib import Path

import ollama

from ollama_config import OLLAMA_NUM_CTX, OLLAMA_SEED

from checker import config as _config   # 1.0.0: 3-layer configuration

OLLAMA_MODEL = _config.get("ollama.model")
# 2C-4: TIMEOUT FOR every call (previously none -> one stuck call would hang forever). 900 s: enough for the
# longest call measured so far (~210 s for 800 tokens at ~3.8 tokens/second), times out -> OllamaUnavailable
# (NOT cached).
OLLAMA_TIMEOUT_S = _config.get("ollama.timeout_s")
_client = ollama.Client(host=_config.get("ollama.host"), timeout=OLLAMA_TIMEOUT_S)

_CACHE_PATH = Path(__file__).resolve().parent.parent / "eval_scratch" / "ollama_call_cache.json"
_CACHE_LOCK = threading.Lock()
_cache = None  # loaded from disk when needed, kept in memory for the process's lifetime
_model_digest_cache = None


class OllamaUnavailable(Exception):
    """The Ollama server isn't running / unreachable — the caller above MUST handle this explicitly (e.g. return
    'stream unclear'), must NOT silently treat it as 'no signal' without reporting it."""


def model_digest():
    """-> digest (truncated sha256) of the model in use, via `ollama list` -- attached to every rubric-reader
    measurement report (round "2A-2d" task 2a) to know which MODEL VERSION a measurement corresponds to."""
    global _model_digest_cache
    if _model_digest_cache is None:
        for m in _client.list()["models"]:
            if m["model"] == OLLAMA_MODEL:
                _model_digest_cache = m["digest"][:16]
                break
        else:
            _model_digest_cache = "không_rõ"
    return _model_digest_cache


def _load_cache():
    global _cache
    if _cache is None:
        if _CACHE_PATH.is_file():
            _cache = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
        else:
            _cache = {}
    return _cache


def _save_cache():
    _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CACHE_PATH.write_text(json.dumps(_cache, ensure_ascii=False, indent=1), encoding="utf-8")


def _cache_key(prompt, options):
    try:
        digest = model_digest()
    except Exception:
        digest = "không_rõ"
    payload = json.dumps({"model_digest": digest, "options": options, "prompt": prompt}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_CALL_COUNT = threading.local()


def calls_in_thread():
    """3B-3: number of calls to call() (including cache hits) in the current thread — so the unified pipeline knows
    the content section used an LLM."""
    return getattr(_CALL_COUNT, "n", 0)


def call(prompt, num_ctx=None, use_cache=True, num_predict=None, cache_salt=None):
    """Calls the LLM, returns raw text. Raises OllamaUnavailable if the server can't be reached. `use_cache=False`:
    SKIPS the cache (both read AND write) -- used to measure real variance between model calls. `num_predict`
    (2C-1): limits the number of OUTPUT tokens (stops the model from repeating indefinitely until it fills the
    context -- seen while running a single-step pipeline); None = NOT added to options, so the cache key of every
    old call stays unchanged. `cache_salt` (2C-2): ONLY changes the cache key (not sent to the model) -- used for an
    independent "second call" that still reproduces on re-run (each call has its own cache slot)."""
    _CALL_COUNT.n = getattr(_CALL_COUNT, "n", 0) + 1
    options = {"temperature": 0.0, "seed": OLLAMA_SEED, "num_ctx": num_ctx or OLLAMA_NUM_CTX,
               "top_k": 1, "top_p": 1.0, "repeat_penalty": 1.0}
    if num_predict is not None:
        options["num_predict"] = num_predict
    key = _cache_key(prompt, options if cache_salt is None else dict(options, _cache_salt=cache_salt)) if use_cache else None
    if use_cache:
        with _CACHE_LOCK:
            cache = _load_cache()
            if key in cache and str(cache[key]).strip():
                return cache[key]
    try:
        response = _client.chat(model=OLLAMA_MODEL, messages=[{"role": "user", "content": prompt}], options=options)
        text = response["message"]["content"]
    except Exception as e:  # the ollama library's ConnectionError, model process crash, timeout, other network error
        raise OllamaUnavailable(str(e)) from e
    if not str(text or "").strip():
        # 2C-4: an EMPTY response = an error (not "nothing to say"), NOT cached -- the next run will call it for real again
        raise OllamaUnavailable("LLM trả về rỗng")
    if use_cache:
        with _CACHE_LOCK:
            cache = _load_cache()
            cache[key] = text
            _save_cache()
    return text


def extract_json(raw_text):
    """Extracts JSON (an object OR an array) from the LLM output -- strips Qwen3's <think>...</think>, strips
    markdown code fences. Raises ValueError if no JSON structure is found (the caller above must handle this
    explicitly, must not treat it as 0 results)."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL)
    cleaned = re.sub(r"```json|```", "", cleaned).strip()
    match = re.search(r"[\[{].*[\]}]", cleaned, re.DOTALL)
    if not match:
        raise ValueError(f"Không thấy cấu trúc JSON trong output LLM: {raw_text!r}")
    return json.loads(match.group(0))


def is_server_reachable():
    try:
        _client.list()
        return True
    except Exception:
        return False
