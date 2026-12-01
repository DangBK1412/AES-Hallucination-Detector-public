"""
criterion_inference.py
------------------------
Infers 1 grading criterion (rubric criterion) MATCHING the essay's topic
-- used when the user does NOT enter --criterion, instead of always using 1
fixed default sentence (only suited to topics like "software engineering
scalability", not to other topics like an AI tutor, a game, IoT...).

How: reads the Abstract (if any -- the authors have summarized the topic,
technologies and goals of their own project) or the FIRST content section
(usually Chapter 1 - Introduction, with a Background/Overview part) if
there's no Abstract -- then asks the LLM to generate 1 concrete criterion sentence for exactly
that topic, instead of a fixed generic criterion.
"""

from step02_feedback_generation import call_llm_ollama, strip_think_tags

FALLBACK_CRITERION = "System design quality -- does the solution address scalability challenges?"
"""Used when nothing can be inferred (no Abstract/content, or Ollama
isn't running, or the LLM returns something abnormal) -- keeps the old default
sentence so the pipeline isn't broken."""

CRITERION_PROMPT = """You are preparing to grade a student's thesis. Based
ONLY on the excerpt below (the thesis abstract, or its introduction /
background section), write ONE specific grading rubric criterion for
evaluating this project's TECHNICAL quality -- the criterion must be
specific to THIS project's own topic and technologies, not generic.

Excerpt:
\"\"\"
{excerpt}
\"\"\"

Return ONLY the criterion as a single sentence, in this exact format:
"<aspect being graded> -- does the solution address <a specific, concrete
challenge relevant to this project>?"
Do not add any explanation, quotes, or markdown -- output only the sentence.
"""


def _find_summary_text(sections: list[dict], max_chars: int = 1200) -> str:
    """Prefers the 'abstract' section -- if absent, falls back to the FIRST content
    section (usually Chapter 1, with a Background/Overview part describing
    the project)."""
    abstract = next((s for s in sections if s.get("section_type") == "abstract"), None)
    if abstract:
        text = abstract.get("full_text") or abstract.get("text") or ""
        if text.strip():
            return text[:max_chars]

    first_content = next((s for s in sections if s.get("section_type") == "content"), None)
    if first_content:
        text = first_content.get("full_text") or first_content.get("text") or ""
        return text[:max_chars]

    return ""


def infer_grading_criterion(sections: list[dict], llm_call_fn=None) -> str:
    """Returns 1 grading criterion inferred from the essay's own Abstract/Background.
    Best-effort -- NEVER raises, since this is an auxiliary
    feature and the pipeline must still run even when criterion inference fails
    (a network error, Ollama not running, the LLM returning junk...) -> falls back to
    FALLBACK_CRITERION."""
    if llm_call_fn is None:
        llm_call_fn = call_llm_ollama

    excerpt = _find_summary_text(sections)
    if not excerpt.strip():
        return FALLBACK_CRITERION

    try:
        prompt = CRITERION_PROMPT.format(excerpt=excerpt)
        raw = llm_call_fn(prompt)
        criterion = strip_think_tags(raw).strip().strip('"')
        if not criterion or len(criterion) > 500:
            return FALLBACK_CRITERION
        return criterion
    except Exception:
        return FALLBACK_CRITERION


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("Usage: python criterion_inference.py <sections.json>")
        sys.exit(1)

    with open(sys.argv[1], encoding="utf-8") as f:
        sections = json.load(f)

    print(infer_grading_criterion(sections))
