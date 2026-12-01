"""
Feedback Generation module: THIS RUNS BEFORE step_claim_extraction_ollama.py.

Pipeline order:
    1. essay content (from parse_sections.py JSON) + rubric criterion
         │
         ▼
    2. generate_feedback()   <-- THIS FILE
         │  (LLM writes natural-language feedback for one rubric criterion)
         ▼
    3. decompose_claims()    <-- step_claim_extraction_ollama.py
         │  (split feedback into atomic, checkable claims)
         ▼
    4. retrieve_evidence()   <-- step_evidence_retrieval.py
    5. MiniCheck / Z3        <-- step_minicheck.py / step_z3.py

Uses the SAME local Ollama setup as step_claim_extraction_ollama.py.
"""

import json

import ollama

from checker import config as _config   # 1.0.0: 3-layer config

OLLAMA_MODEL = _config.get("ollama.model")
_client = ollama.Client(host=_config.get("ollama.host"))


FEEDBACK_PROMPT = """You are grading a student's software engineering thesis
against one rubric criterion. Write feedback ONLY about this criterion,
based ONLY on the essay excerpt provided -- do not invent details that are
not present in the excerpt.

Rubric criterion: {criterion}
{grounding_block}
Essay excerpt:
\"\"\"
{essay_excerpt}
\"\"\"

Write 2-4 sentences of feedback, structured as:
1. One sentence acknowledging what the excerpt DOES address for this
   criterion -- cite a concrete technology, section, or detail from it.
2. One to two sentences identifying the SINGLE most significant gap for
   this criterion -- not an exhaustive list of everything missing. Pick
   the one gap that matters most and explain briefly why.
3. One sentence with a concrete, actionable suggestion.

Be specific: mention concrete technologies, sections, or details from the
excerpt. Do NOT enumerate multiple missing topics in one sentence (e.g.
"does not cover X, Y, or Z") -- name at most ONE gap. Avoid vague filler
phrases.
"""

GROUNDING_BLOCK_TEMPLATE = """
Reference context (from real-world web search, for YOUR background
knowledge about this topic only -- use it to judge whether the essay's
technical claims are reasonable/accurate, do NOT copy it into the feedback
and do NOT treat it as part of the essay itself):
{snippets}
"""


_ESTIMATED_TOKENS_PER_WORD = 1.5
"""A CONSERVATIVE (over-)estimate of tokens per word -- calibrated from real data: 1 chapter
of 6456 words measured exactly 8527 prompt tokens (template+criterion+excerpt)
via Ollama's error message, a ratio of ~1.32 tokens/word. 1.5 is used (instead of 1.32)
as a safety margin for content heavy with Vietnamese diacritics/technical terms
(which tokenize less efficiently than plain English)."""

_RESERVED_FOR_TEMPLATE_AND_OUTPUT = 700
"""The token budget reserved for FEEDBACK_PROMPT (fixed text), the criterion,
grounding_block (variable length), AND the feedback the LLM will generate (~150-400
tokens observed in practice) -- NOT for essay_excerpt."""


def _truncate_excerpt_for_context_budget(essay_excerpt: str, num_ctx: int) -> str:
    """Handles token OVERFLOW at the LLM-call layer -- REPLACING letting Ollama return
    a 400 "exceeds the available context size" error (a bug found when
    trialling whole-essay grading on a real thesis, whose longest observed chapter
    needed 8527 tokens). Truncates essay_excerpt to the budget remaining
    after subtracting the template/output share, WITH A CLEAR WARNING via
    print(), instead of crashing. Applies whatever num_ctx is chosen --
    no number has to "carry" the crash-prevention role anymore (a requirement from the
    D1/D2 diagnosis report 2026-09-22, 4th feedback round, item 4)."""
    words = essay_excerpt.split()
    budget_tokens = num_ctx - _RESERVED_FOR_TEMPLATE_AND_OUTPUT
    budget_words = max(0, int(budget_tokens / _ESTIMATED_TOKENS_PER_WORD))
    if len(words) <= budget_words:
        return essay_excerpt
    print(
        f"[warn] essay_excerpt ({len(words)} words) is estimated to EXCEED the token budget of "
        f"num_ctx={num_ctx} (at most ~{budget_words} words is safe) -- TRUNCATED to the first {budget_words} "
        f"words to avoid Ollama returning error 400. The feedback will miss content at the end of "
        f"this passage/chapter -- if this happens often, raise num_ctx or split the chapter "
        f"before grading."
    )
    return " ".join(words[:budget_words])


def build_grounding_block(knowledge_base=None, essay_excerpt: str = "", top_k: int = 3) -> str:
    """Retrieves at most `top_k` semantically related passages from the knowledge_base
    (knowledge_base.py) so the LLM has extra real-world grounding on the topic instead of
    relying only on what it was trained on -- see the chat discussion. Returns
    "" (nothing) if there's no knowledge_base or nothing related was found
    -- the prompt automatically falls back to the exact UNGROUNDED version, no error."""
    if knowledge_base is None or not essay_excerpt:
        return ""
    try:
        results = knowledge_base.retrieve(essay_excerpt, top_k=top_k)
    except Exception:
        return ""
    if not results:
        return ""
    snippets = "\n".join(f"- {r['title']}: {r['snippet']}" for r in results)
    return GROUNDING_BLOCK_TEMPLATE.format(snippets=snippets)


from ollama_config import OLLAMA_NUM_CTX, OLLAMA_SEED
# OLLAMA_NUM_CTX/OLLAMA_SEED moved to ollama_config.py (2026-09-22) -- merged
# from 2 independent definitions (step02 + step03) into 1 single place, avoiding
# inconsistent config between 2 LLM calls of the same pipeline. See ollama_config.py for
# the values' history/reasons.


def call_llm_ollama(prompt: str, temperature: float = 0.0) -> str:
    """FIX (non-determinism investigation): previously temperature=0.3 (not
    0) -- feedback text was measured as DIFFERENT in 5/5 runs on the SAME
    essay + the SAME criterion, making claim extraction/SC1/SC2/SC3/the total
    score fluctuate heavily (0.75-4.0 on report_01, 0.43-4.2 on report_05 --
    see the investigation report). Switched to temperature=0 + a fixed seed (the precedent
    in academic AES-with-LLM research to ensure reproducibility) --
    confirmed IN PRACTICE (not just in theory) with 3 consecutive calls with the same
    prompt/model/options: the output is IDENTICAL character by character. See the
    5+5 full-pipeline rerun verification results in this fix's report.

    Trade-off: temperature=0 may make the prose stiffer/more formulaic --
    assessed qualitatively in the fix report, see aes_current_state.md."""
    response = _client.chat(
        model=OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={"temperature": temperature, "seed": OLLAMA_SEED, "num_ctx": OLLAMA_NUM_CTX},
    )
    return response["message"]["content"]


def strip_think_tags(text: str) -> str:
    """Qwen3-instruct may emit a <think>...</think> reasoning block before
    the actual answer -- strip it so downstream code only sees the feedback."""
    import re
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def generate_feedback(criterion: str, essay_excerpt: str, llm_call_fn=None, knowledge_base=None) -> str:
    """Generate feedback text for ONE rubric criterion, grounded in ONE
    essay excerpt. Call this once per (criterion, section) pair -- don't
    feed the entire essay at once, or feedback becomes vague and harder to
    verify downstream.

    `knowledge_base` (optional, a knowledge_base.KnowledgeBase instance):
    when given, injects real-world web-search context into the prompt (see
    build_grounding_block) so the LLM's judgement isn't limited to what it
    memorized during training. Omit it to get the exact previous behavior."""
    if llm_call_fn is None:
        llm_call_fn = call_llm_ollama

    essay_excerpt = _truncate_excerpt_for_context_budget(essay_excerpt, OLLAMA_NUM_CTX)
    grounding_block = build_grounding_block(knowledge_base, essay_excerpt)
    prompt = FEEDBACK_PROMPT.format(criterion=criterion, essay_excerpt=essay_excerpt, grounding_block=grounding_block)
    raw = llm_call_fn(prompt)
    return strip_think_tags(raw)


def mock_generate_feedback(criterion: str, essay_excerpt: str, llm_call_fn=None, knowledge_base=None) -> str:
    """Mock for testing without Ollama running. `knowledge_base` accepted
    but ignored, so callers can pass it uniformly regardless of which of
    the two functions ends up used."""
    return (
        "The essay is well organized and easy to follow. The system uses Apache "
        "Kafka to handle concurrent users, and MongoDB as the primary database "
        "in the MERN stack architecture. However, the argument in the conclusion "
        "is not entirely convincing. The essay also mentions using Docker to "
        "containerize each microservice."
    )


if __name__ == "__main__":
    # Example: take 1 real section from the split JSON file (the Essay Parsing module)
    with open("sample_thesis_sections.json", encoding="utf-8") as f:
        sections = json.load(f)

    target_section = next(s for s in sections if "concurrent" in s["title"].lower())
    essay_excerpt = target_section["full_text"] or target_section["text"]

    criterion = "System design quality -- does the solution address scalability challenges?"

    try:
        _client.list()
        use_ollama = True
    except Exception:
        use_ollama = False

    fn = generate_feedback if use_ollama else mock_generate_feedback
    print(f"Using {'local Ollama' if use_ollama else 'MOCK (Ollama not reachable)'}\n")

    feedback = fn(criterion, essay_excerpt)
    print("Generated feedback:\n")
    print(feedback)

    # Next step: feed this `feedback` into decompose_claims() in
    # step_claim_extraction_ollama.py to split it into atomic claims.
    print("\n--- This feedback is ready to feed into decompose_claims() in the next step ---")