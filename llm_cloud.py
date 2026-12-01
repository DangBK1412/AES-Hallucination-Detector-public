"""
llm_cloud.py -- Calls OpenAI models via the API (the official openai SDK) as an
ALTERNATIVE to local Ollama for slow/repeated steps.

Currently only used for the full-text AUDIT step (run_pipeline_5.py,
--unsupported-only mode) when called from app.py -- 1 LLM call per chunk; running
through local Ollama (qwen3:4b on a small GPU) takes ~30-60 minutes for 1 full
document. A cloud model is much faster AND allows calling several chunks in parallel
(see run_pipeline5_collect(max_workers=...)) -> a few minutes.

NEEDS:
  - pip install openai
  - The OPENAI_API_KEY environment variable (add it to .env at the project root)

TRADE-OFFS vs local Ollama:
  - Costs per token (this task has short output, gpt-4o-mini is cheap --
    usually a few cents to a few tens of cents for 1 full document).
  - Needs internet.
  - Sends essay excerpts verbatim to a third-party API -- consider
    privacy (only used for the audit step, not for the other steps).
"""

import os

try:
    # Loads .env at the project root (OPENAI_API_KEY...) -- like verifier.py.
    # Does NOT overwrite variables already set in the shell/system.
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from checker import config as _config   # 1.0.0: 3-layer config
_DEFAULT_MODEL = _config.get("ai_comment.model")
_client = None

# --- Tracking the usage returned by OpenAI (Part 2 of the cost-optimization request:
# OpenAI's AUTOMATIC prompt caching when the prompt prefix is identical & long enough
# ~>=1024 tokens). NOT controllable from code -- only for OBSERVING the actual hit rate
# across runs (usage.prompt_tokens_details.cached_tokens, if
# the API returns that field).
_usage_totals = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}


def get_openai_usage_summary() -> dict:
    """A copy of {'calls','prompt_tokens','completion_tokens','cached_tokens'}
    accumulated since the latest reset_openai_usage_summary() (or since
    this module was imported)."""
    return dict(_usage_totals)


def reset_openai_usage_summary() -> None:
    _usage_totals.update(calls=0, prompt_tokens=0, completion_tokens=0, cached_tokens=0)


def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI
        # Zero-arg: reads OPENAI_API_KEY from the environment itself. No hard-coded key.
        _client = OpenAI()
    return _client


def openai_is_available() -> bool:
    """True if the OpenAI API can be called (the SDK is present + OPENAI_API_KEY is set)."""
    try:
        import openai  # noqa: F401
    except ImportError:
        return False
    return bool(_config.secret("OPENAI_API_KEY"))


def call_llm_openai(prompt: str, model: str = _DEFAULT_MODEL, max_tokens: int = 1024) -> str:
    """Calls OpenAI once (1 user message), returns the text. Its signature matches
    step02/step03's call_llm_ollama(), so it can directly replace
    `llm_call_fn`.

    max_tokens=1024: the audit task returns 1 JSON array of short objects
    (claim/category/reason), rarely exceeding it. No streaming (short output).
    The openai SDK retries 429/5xx itself (max_retries=2 by default)."""
    client = _get_client()
    resp = client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    u = resp.usage
    if u is not None:
        _usage_totals["calls"] += 1
        _usage_totals["prompt_tokens"] += u.prompt_tokens or 0
        _usage_totals["completion_tokens"] += u.completion_tokens or 0
        details = getattr(u, "prompt_tokens_details", None)
        _usage_totals["cached_tokens"] += (getattr(details, "cached_tokens", 0) or 0) if details else 0
    return resp.choices[0].message.content or ""
