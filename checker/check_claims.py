# -*- coding: utf-8 -*-
"""2F-2 task 3: the "Statements that may be missing a source (experimental)" section of /check — runs ONLY when the
user has enabled the external AI service. Audits pipeline5 with the openai backend, exactly as the /review pipeline
does (commit 6d9cb66: unsupported_only, check_factual_errors, check_contradictions; self-description sentence filter
OFF), except for design_specification per the measurements (BASELINES item 20/21).
Display: the sentence is highlighted EXACTLY where the model excerpted it (checker/queue_2d1.highlight_and_context, as
since 2D-4), page number, context. Does NOT return the issue type name (claim_type) — measured to match only 2/17
(report 10/10, Q2).
"""
import contextlib
import io
import os
import re
import tempfile

ITEM_LABEL = "câu cần xem lại — có thể thiếu nguồn hoặc bằng chứng"
SECTION_NOTE = ("Mô-đun thử nghiệm. Trên một khóa luận, 88% câu được chỉ ra là thật sự cần nguồn hoặc bằng chứng; trên bài "
                "thiên về mô tả thiết kế hệ thống, tỉ lệ này thấp hơn.")
AUDIT_KW = dict(unsupported_only=True, backend="openai", max_workers=8, check_factual_errors=True, check_contradictions=True,
                self_description_filter=False)


def _norm(t):
    return re.sub(r"\s+", " ", t or "").strip()


def sections_json(pdf_path, out_dir):
    """PDF -> sections JSON file (built exactly as /review does: pdf_to_markdown -> parse_sections -> attach_full_text)."""
    from checker import compliance_checks_v1 as cc
    from pdf_to_md import pdf_to_markdown
    from step01_parse_sections import attach_full_text, parse_sections, sections_to_json
    md = os.path.join(out_dir, "report.md")
    with cc.PYMUPDF_LOCK:
        pdf_to_markdown(str(pdf_path), md)
    with open(md, encoding="utf-8") as f:
        sections = parse_sections(f.read())
    attach_full_text(sections)
    path = os.path.join(out_dir, "report_sections.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(sections_to_json(sections))
    return path


def to_items(claims, pdf_path, locate=None, with_reason=False):
    """claims (audit result) -> [{sentence, page, context_before, context_after, label}] deduplicated by (page,
    highlighted sentence). No claim_type, reason, or model severity. 3B-6: with_reason=True adds claim_type +
    reason_vi (unified pipeline, "AI comment - reference (experimental)" section)."""
    from checker import queue_2d1 as q2
    doc = None
    if locate is None:
        import fitz
        from checker import evidence as ev
        doc = fitz.open(str(pdf_path))
        locate = lambda c: ev.locate_claim(doc, c)  # noqa: E731
    seen, out = set(), []
    try:
        for c in claims:
            if c.get("claim_type") in q2.NO_ACTION:
                continue
            loc = locate(c["claim"])
            if loc:
                hl, before, after = q2.highlight_and_context(loc, c["claim"])
                page = loc.get("page")
            else:
                hl, before, after, page = _norm(c["claim"]), "", "", None
            k = (page, re.sub(r"[^0-9a-zà-ỹ]", "", hl.lower()))
            if k in seen:
                continue
            seen.add(k)
            item = {"sentence": hl, "page": page, "context_before": before, "context_after": after, "label": ITEM_LABEL}
            if with_reason:
                item.update(claim_type=c.get("claim_type") or "", reason_vi=c.get("reason_vi") or c.get("reason") or "",
                            reason=c.get("reason") or "")
            out.append(item)
    finally:
        if doc is not None:
            doc.close()
    out.sort(key=lambda x: (x["page"] is None, x["page"] or 0))
    return out


def unsupported_claims(pdf_path, collect=None, locate=None):
    """-> {'items', 'note', 'n'}. Raises ExternalAIError on API failure (the caller reports it clearly and can retry;
    does not fall back to Ollama)."""
    from checker import external_ai as xa
    from checker import ollama_local as ol
    if collect is None:
        from run_pipeline_5 import run_pipeline5_collect as collect
    if not xa.is_configured():
        raise ol.ExternalAIError(f"Lỗi dịch vụ OpenAI ({xa.OPENAI_MODEL}): chưa cấu hình khóa API OpenAI (OPENAI_API_KEY)")
    with tempfile.TemporaryDirectory(prefix="check_claims_") as td:
        path = sections_json(pdf_path, td)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                res = collect(path, **AUDIT_KW)
        except Exception as e:
            raise ol.ExternalAIError(f"Lỗi dịch vụ OpenAI ({xa.OPENAI_MODEL}) ở phần câu khẳng định: "
                                     f"{type(e).__name__}: {str(e)[:300]}") from e
    items = to_items(res.get("claims") or [], pdf_path, locate=locate)
    return {"items": items, "n": len(items), "note": SECTION_NOTE, "label": ITEM_LABEL}
