"""Splits parsed document sections into ~400-word claim-extraction chunks --
moved verbatim out of run_pipeline_5.py (pure file-split, no logic changes)."""


def _load_claim_chunks(sections: list[dict], max_words_per_chunk: int = 400) -> list[dict]:
    """Splits each content section into chunks of ~400 words (BIGGER than the 150-word
    chunks used in Stage 4 of the AES pipeline -- extraction needs more context
    so the model sees 1 complete line of argument, not just 1 isolated sentence).

    ONLY takes LEAF sections (with no child sections). A parent section (e.g.
    "CHAPTER 1. INTRODUCTION") has a full_text that ALSO CONTAINS all the content of
    its child sections ("1.1 Background", "1.2 Objectives"...) -- auditing both
    parent and children would catch the same claim twice (e.g. the claim "there is an urgent
    need..." appearing from both [CHAPTER 1] and [1.1 Background]). A parent is
    recognized = the NEXT content section has a deeper "level". Trade-off: if a parent
    section has its own paragraph NOT inside any child section, it's missed -- rare
    and usually short, accepted in exchange for non-duplicated results."""
    content = [s for s in sections if s.get("section_type") == "content"]
    chunks = []
    for i, s in enumerate(content):
        is_parent = (i + 1 < len(content)) and (
            content[i + 1].get("level", 0) > s.get("level", 0)
        )
        if is_parent:
            continue
        text = s.get("full_text") or s.get("text") or ""
        if not text.strip():
            continue
        # Issue 1: KEEPS line breaks -- groups by LINE up to a budget of ~
        # max_words_per_chunk. The old way ("text.split()" then " ".join) wiped every
        # \n, so the "table-heavy chunk" detection in _design_spec_exclusion()
        # was always = 0 (only 1 line left). Grouping by line keeps the table structure (| ... |).
        buf, wc = [], 0
        for ln in text.split("\n"):
            w = len(ln.split())
            if wc + w > max_words_per_chunk and buf:
                chunks.append({"text": "\n".join(buf), "section_title": s["title"]})
                buf, wc = [], 0
            buf.append(ln)
            wc += w
        if buf:
            chunks.append({"text": "\n".join(buf), "section_title": s["title"]})
    return chunks
