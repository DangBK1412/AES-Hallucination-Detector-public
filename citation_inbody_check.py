# -*- coding: utf-8 -*-
"""
The share of reference entries CITED in the body (round "2A-2b", task 6) -- using EXACTLY CITE-DUTY-01's citation
recognizer (checker/compliance_checks_v1.py: APA_CITATION_PATTERN, _IEEE_MARK, LEGAL_DOC_PATTERN, _citation_keys(),
_entry_key()) applied to /scan's markdown text (unlike /compliance, which works on fitz spans, but with the SAME
recognition rules -- the citation-matching logic isn't rewritten, no new citation styles added).

REASON (found in Task 7, the previous round): a reference entry NEVER cited anywhere in the essay (exactly matching
CITE-DUTY-01's verdict "0 trích dẫn trong thân bài") could still get a quality_score of 90+/100, since
completeness/format/existence know nothing about whether it's cited. Task 6: does NOT change the quality_score formula
(it still answers "how well is it presented"), but ADDS a SECOND, separate number ("is it cited in the essay"), and NEVER
shows the quality number alone -- always with the second number.

3F round 1: the recognizer and the matching now live in checker/in_text_citations.py, shared with the citing sentence,
the `in_text` block of the unified JSON and CITE-DUTY-01's cross-check (one mapping instead of two).
"""

NOT_CITED_LABEL = "không được trích trong bài"


def body_without_references(md_text):
    """The markdown text with the reference-list sections removed (step01_parse_sections' section_type "references", the same
    split parse_references_from_sections uses to get the list; including child sections like «English» / «Vietnamese»).
    Cut by LINE: removes from the reference section's heading line up to the next heading; every other line (including the
    part before the first heading) is kept. No reference heading recognized -> returns the text unchanged."""
    from step01_parse_sections import HEADING_PATTERN, clean_title, parse_sections
    sections = parse_sections(md_text)
    if not any(s.section_type == "references" for s in sections):
        return md_text
    lines = md_text.split("\n")
    # the same heading-recognition rule as parse_sections -> the k-th heading corresponds to sections[k]
    heads = [i for i, line in enumerate(lines)
             if (m := HEADING_PATTERN.match(line.strip())) and clean_title(m.group(2).strip("* ").strip())]
    if len(heads) != len(sections):            # can't happen (same rule); just in case: no guessing, the text is kept unchanged
        return md_text
    drop = set()
    for k, s in enumerate(sections):
        if s.section_type == "references":
            drop.update(range(heads[k], heads[k + 1] if k + 1 < len(heads) else len(lines)))
    return "\n".join(line for i, line in enumerate(lines) if i not in drop)


def in_body_citation_flags(citations, body_text, analysis=None):
    """citations: a list of dicts with 'raw' (the raw reference-entry text, from citation_extractor.py), optionally 'id' /
    'year'. body_text: the full body text (markdown, possibly including the reference list -- the same convention as
    find_context_sentence() used earlier in app.py, not cut separately).
    -> a list[bool] the same length as citations; True = at least one in-text citation is MATCHED to the entry.
    2026-11-06 bug fix: only scans the BODY — the reference-list sections are removed, like CITE-DUTY-01.
    3F round 1: the recognizer and the matching are checker/in_text_citations (shared with the citing sentence, the
    `in_text` block and CITE-DUTY-01): accent-folded surnames, year letters kept, ranges [3-5] count 3, 4 and 5, and a
    number [n] goes to the entry PRINTED n (list position only when the list has no printed numbers). `analysis` = an
    in_text_citations.analyze() result already computed for this text and list (else computed here)."""
    if analysis is None:
        from checker.in_text_citations import analyze
        analysis = analyze(body_text or "", citations)
    return list(analysis["cited"])


def annotate_in_body(citations, results, body_text, analysis=None):
    """Attaches to EACH `result` (the dict returned by verify_citation(), EDITED IN PLACE): `in_body_cited` (bool) and, when
    False, `in_body_label` = NOT_CITED_LABEL (round "2A-2b", task 6). Does NOT change the existing quality_score/breakdown --
    only adds 2 fields shown side by side, exactly per "separate the two numbers", not merged into 1 formula."""
    flags = in_body_citation_flags(citations, body_text, analysis)
    for r, cited in zip(results, flags):
        r["in_body_cited"] = cited
        r["in_body_label"] = None if cited else NOT_CITED_LABEL
    return results


def reference_list_summary(results):
    """-> {'avg_quality_score', 'in_body_rate', 'n', 'n_in_body'} -- 2 NUMBERS SIDE BY SIDE for the whole list (round
    "2A-2b", task 6). `avg_quality_score` = the mean of the computed quality_scores (None skipped). `in_body_rate` = the share
    of entries with `in_body_cited=True`. NO function in this module returns avg_quality_score WITHOUT in_body_rate --
    the caller (app.py/template) must ALWAYS show both, never the quality number alone."""
    scores = [r["quality_score"] for r in results if r.get("quality_score") is not None]
    flags = [r.get("in_body_cited") for r in results if r.get("in_body_cited") is not None]
    return {"avg_quality_score": round(sum(scores) / len(scores)) if scores else None,
            "in_body_rate": round(sum(flags) / len(flags), 3) if flags else None,
            "n": len(results), "n_in_body": sum(1 for f in flags if f)}
