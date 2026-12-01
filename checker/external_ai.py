# -*- coding: utf-8 -*-
"""2F-2: the «Use external AI service (OpenAI gpt-4o-mini)» option for /check. DISABLED BY DEFAULT.

- The LLM backend is chosen PER THREAD (thread-local): the thread running a /check job enables `use_backend("openai")`;
  every call to checker.ollama_local.call in that thread (auto rubric interpretation, tagging concepts for content
  questions) then goes to OpenAI instead of Ollama. Other threads (and the default) remain on Ollama -- no request
  goes to OpenAI there.
- Calls OpenAI with temperature 0 + a fixed seed (same convention as Ollama), max_tokens from num_predict (default 4096).
- API errors (rate limit, network down, missing key) -> ExternalAIError (a subclass of OllamaUnavailable so it goes
  through the existing "LLM error -> report clearly, allow retry" path). Does NOT fall back to Ollama automatically.
- Counts real calls per step so the results page can list which step sent data externally.
"""
import contextlib
import threading

OPENAI = "openai"
OLLAMA = "ollama"
OPENAI_MODEL = "gpt-4o-mini"
DISPLAY_NAME = f"OpenAI {OPENAI_MODEL}"
DEFAULT_MAX_TOKENS = 4096

_state = threading.local()


def current_backend():
    return getattr(_state, "backend", OLLAMA)


def current_step():
    return getattr(_state, "step", "")


def set_step(step):
    _state.step = step


def stats():
    """{step: {'calls': number of REAL calls to OpenAI, 'cached': number of cache hits}} for the current thread."""
    return getattr(_state, "stats", {})


def record(kind):
    st = getattr(_state, "stats", None)
    if st is None:
        return
    d = st.setdefault(current_step() or "khác", {"calls": 0, "cached": 0})
    d[kind] += 1


@contextlib.contextmanager
def use_backend(name):
    """Within the `with` block: this thread's LLM calls use `name` ('openai' | 'ollama'); call stats are tracked per step."""
    old = (getattr(_state, "backend", OLLAMA), getattr(_state, "stats", None), getattr(_state, "step", ""))
    _state.backend, _state.stats, _state.step = name, {}, ""
    try:
        yield _state.stats
    finally:
        _state.backend, _state.stats, _state.step = old


def is_configured():
    """Whether OpenAI can be used: the openai SDK is installed and OPENAI_API_KEY is set (llm_cloud loads .env)."""
    try:
        import llm_cloud
        return llm_cloud.openai_is_available()
    except Exception:
        return False


class ExternalAIError(Exception):
    """External AI service error. The subclass relationship to OllamaUnavailable is attached in checker.ollama_local
    (to avoid a circular import)."""


def call_openai(prompt, seed, max_tokens=None):
    """-> text. Raises ExternalAIError (with a clear message) when the key is missing or the API errors; does NOT
    fall back to Ollama."""
    if not is_configured():
        raise _error("chưa cấu hình khóa API OpenAI (OPENAI_API_KEY)")
    try:
        import llm_cloud
        client = llm_cloud._get_client()
        resp = client.chat.completions.create(model=OPENAI_MODEL, temperature=0, seed=seed,
                                              max_tokens=max_tokens or DEFAULT_MAX_TOKENS,
                                              messages=[{"role": "user", "content": prompt}])
        text = resp.choices[0].message.content or ""
    except Exception as e:  # rate limit (429), network down, bad key, server error
        raise _error(f"{type(e).__name__}: {str(e)[:300]}") from e
    if not text.strip():
        raise _error("OpenAI trả về rỗng")
    return text


def _error(msg):
    from checker import ollama_local as ol
    return ol.ExternalAIError(f"Lỗi dịch vụ OpenAI ({OPENAI_MODEL}): {msg}")
