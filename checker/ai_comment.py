# -*- coding: utf-8 -*-
"""3B-6: the "AI comment - reference (experimental)" step of the unified pipeline (checker/unified_run.run_unified, step ai_comment).

Runs ONLY when the user has enabled "Use external AI service" AND the server has received consent confirmation. When
that is the case, the full text of the content sections (within the limits of the "ai_comment" section of
config/default.json) is sent to OpenAI gpt-4o-mini to look for sentences that may be missing a citation.

Reused (2F-2):
  - the existing pipeline5 audit: run_pipeline5_collect with UNSUPPORTED_ONLY_PROMPT, with the same check_claims.AUDIT_KW
    config (as in /review);
  - check_claims.to_items: locates the sentence in the PDF (evidence.locate_claim), highlights exactly the excerpted
    part, context, deduplication;
  - external_ai.is_configured / OPENAI_MODEL.
Does NOT use the Ollama backend. OpenAI calls go through a dedicated _chat(): per-request timeout, a TOTAL time budget,
token counting.

Privacy:
  - use_cache=False: no reading / writing of .audit_cache;
  - the JSON section file that is sent lives in a temp directory INSIDE the job directory (work_dir) and is deleted as
    soon as the step finishes;
  - request / response content is never logged: only call count, tokens, timing, error name (logger
    "citation_checker.ai_comment");
  - pipeline5's stdout (which may print errors with section titles) is suppressed while it runs.
AI never touches citations[] / overview: this step does not receive them.
"""
import contextlib
import dataclasses
import datetime
import hashlib
import io
import json
import logging
import os
import tempfile
import threading
import time

LABEL = "Nhận xét của AI – tham khảo (thử nghiệm)"
DISCLAIMER = "AI có thể sai; không dùng để kết luận thay người chấm"
REASON_OFF = "chưa bật «Dùng dịch vụ AI bên ngoài»"
REASON_NO_CONSENT = "chưa xác nhận đồng ý"
REASON_NO_KEY = "chưa cấu hình khóa dịch vụ AI"
# 3B-7: the issue type (claim_type) is NOT shown on the page or in PDF notes (2F-2 measurement: only 2/17 matched);
# still kept in the JSON for later measurement.
log = logging.getLogger("citation_checker.ai_comment")
# 3B-7: REPLAY recorded AI responses (lets the demo run offline, no key needed). The file only contains the SHA-256
# hash of each request and the model's response — no key, no request content. A request not in the file -> that
# chunk fails (no network call).
AI_REPLAY_ENV = "CITATION_AI_REPLAY"


def prompt_key(prompt):
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def load_replay(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["responses"]


class AICommentError(Exception):
    """AI comment step failed (OpenAI error, timeout) — run_unified records errors[step=ai_comment], the rest is kept."""


def load_config():
    """Limits for the AI comment step — the "ai_comment" section of the config (checker.config)."""
    from checker import config as _cfg
    return {k: v for k, v in _cfg.get("ai_comment").items() if not k.startswith("_")}


def empty(enabled, status, note, model=None):
    return {"label": LABEL, "enabled": bool(enabled), "model": model, "items": [], "note": note, "status": status,
            "sent_at": None, "usage": None}


def limit_sections(sections, max_chars, chunk_words):
    """Limit the sections sent by CHARACTER COUNT of the content chunks (using pipeline5's own chunking, in document
    order). -> (sections sent, truncated?, chars sent, total chars). Under the limit -> send the sections unchanged,
    as /review does. Over the limit -> send only the first leaf sections (the last one truncated exactly at a chunk
    boundary); parent sections are dropped so their full text (including later child sections) is not sent along
    with them."""
    from pipeline5.chunking import _load_claim_chunks
    chunks = _load_claim_chunks(sections, max_words_per_chunk=chunk_words)
    total = sum(len(c["text"]) for c in chunks)
    if total <= max_chars:
        return sections, False, total, total
    kept, used = [], 0
    for c in chunks:
        if used + len(c["text"]) > max_chars:
            if not kept:                                   # the first chunk is already longer than the limit -> truncate it
                kept.append(dict(c, text=c["text"][:max_chars]))
                used = max_chars
            break
        kept.append(c)
        used += len(c["text"])
    out = []
    for c in kept:
        if out and out[-1]["title"] == c["section_title"]:
            out[-1]["text"] = out[-1]["full_text"] = out[-1]["text"] + "\n" + c["text"]
        else:
            out.append({"title": c["section_title"], "level": 1, "section_type": "content", "text": c["text"],
                        "full_text": c["text"]})
    return out, True, used, total


def _chat(prompt, timeout, model):
    """ONE OpenAI request (like llm_cloud.call_llm_openai: 1 user message, max_tokens 1024) with a timeout.
    -> (text, prompt_tokens, completion_tokens)."""
    import llm_cloud
    client = llm_cloud._get_client().with_options(timeout=timeout, max_retries=1)
    resp = client.chat.completions.create(model=model, max_tokens=1024, messages=[{"role": "user", "content": prompt}])
    u = resp.usage
    return (resp.choices[0].message.content or "", (u.prompt_tokens or 0) if u else 0,
            (u.completion_tokens or 0) if u else 0)


def _boxes_for(items, pdf_path):
    from checker.pdf_annotate import SENT_WINDOW, _boxes
    from pdf_highlight import extract_words_per_page, locate_text_bboxes
    pages = extract_words_per_page(str(pdf_path))
    for it in items:
        found = []
        if it.get("page") and 1 <= it["page"] <= len(pages):
            found = locate_text_bboxes([pages[it["page"] - 1]], it["sentence"], window_words=SENT_WINDOW,
                                       trim_to_length=True)
        it["pdf_boxes"] = _boxes(found, "ai")


def run(ctx, pdf_path, *, consent, work_dir=None, progress=None, collect=None, cfg=None):
    """-> (ai_comment block, warning or None). Raises AICommentError when OpenAI errors / times out / every chunk fails."""
    from checker import check_claims as cl
    from checker import external_ai as xa
    if not consent:
        return empty(True, "skipped", REASON_NO_CONSENT), None
    from checker import config as _cfg
    replay_path = _cfg.get("lookup.ai_replay_file")   # environment variable CITATION_AI_REPLAY (layer 3)
    table = load_replay(replay_path) if replay_path else None
    if table is None and not xa.is_configured():
        return empty(True, "skipped", REASON_NO_KEY), None
    cfg = cfg or load_config()
    model = cfg["model"]
    if collect is None:
        from run_pipeline_5 import run_pipeline5_collect as collect
    sections = [dataclasses.asdict(s) if dataclasses.is_dataclass(s) else dict(s) for s in ctx.sections]
    send, truncated, sent_chars, total_chars = limit_sections(sections, cfg["max_chars"], cfg["chunk_words"])

    t0 = time.monotonic()
    deadline = t0 + cfg["total_timeout_s"]
    lock = threading.Lock()
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    state = {"timed_out": False, "error_names": []}

    def llm(prompt):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            state["timed_out"] = True
            raise TimeoutError("hết thời gian tổng của bước nhận xét AI")
        try:
            if table is not None:
                rec = table.get(prompt_key(prompt))
                if rec is None:
                    raise KeyError("không có phản hồi đã ghi cho yêu cầu này (tệp phát lại AI)")
                text, pt, ct = rec["text"], rec.get("prompt_tokens", 0), rec.get("completion_tokens", 0)
            else:
                text, pt, ct = _chat(prompt, min(cfg["request_timeout_s"], remaining), model)
        except Exception as e:
            with lock:
                state["error_names"].append(type(e).__name__)
                if "Timeout" in type(e).__name__ and time.monotonic() >= deadline:
                    state["timed_out"] = True
            raise
        with lock:
            usage["calls"] += 1
            usage["prompt_tokens"] += pt
            usage["completion_tokens"] += ct
        return text

    sent_at = datetime.datetime.now().isoformat(timespec="seconds")
    kw = dict(cl.AUDIT_KW, max_workers=cfg["max_workers"], use_cache=False)
    if work_dir:
        os.makedirs(work_dir, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="ai_tmp_", dir=work_dir or None) as td:
            path = os.path.join(td, "sections.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(send, f, ensure_ascii=False)
            with contextlib.redirect_stdout(io.StringIO()):
                res = collect(path, chunk_words=cfg["chunk_words"], progress_cb=progress, llm_call_fn=llm, **kw)
    except Exception as e:
        _log(usage, t0, f"{type(e).__name__}")
        raise AICommentError(f"Lỗi dịch vụ OpenAI ({model}): {type(e).__name__}: {str(e)[:200]}") from e
    seconds = round(time.monotonic() - t0, 1)
    n_chunks, failed = res.get("n_chunks", 0), res.get("failed_chunks", 0)
    names = sorted(set(state["error_names"]))
    if state["timed_out"]:
        _log(usage, t0, "timeout")
        raise AICommentError(f"Nhận xét AI quá thời gian ({cfg['total_timeout_s']} giây); {failed}/{n_chunks} khối chưa "
                             "phân tích được.")
    if n_chunks and failed >= n_chunks:
        _log(usage, t0, ",".join(names) or "lỗi")
        raise AICommentError(f"Lỗi dịch vụ OpenAI ({model}): mọi khối đều lỗi ({', '.join(names) or 'không rõ'}).")

    import fitz
    from checker import evidence as ev
    from pymupdf_lock import PYMUPDF_LOCK
    with PYMUPDF_LOCK:
        doc = fitz.open(str(pdf_path))
        try:
            items = cl.to_items(res.get("claims") or [], pdf_path, locate=lambda c: ev.locate_claim(doc, c),
                                with_reason=True)
        finally:
            doc.close()
    _boxes_for(items, pdf_path)
    items = [{"sentence": it["sentence"], "page": it["page"], "claim_type": it["claim_type"],
              "reason_vi": it["reason_vi"], "reason": it.get("reason") or "",   # reason: English version (EN UI)
              "pdf_boxes": it["pdf_boxes"], "context_before": it["context_before"], "context_after": it["context_after"]}
             for it in items]
    # 3B-7: stable order by position in the PDF (chunks run in parallel so the returned order varies between runs)
    items.sort(key=lambda it: (it["page"] is None, it["page"] or 0,
                               it["pdf_boxes"][0]["bbox"][1] if it["pdf_boxes"] else float("inf"),
                               it["pdf_boxes"][0]["bbox"][0] if it["pdf_boxes"] else 0.0, it["sentence"]))
    notes = [cl.SECTION_NOTE]                              # DISCLAIMER is shown on its own line on the results page
    if truncated:
        notes.insert(0, f"Bài dài hơn giới hạn {cfg['max_chars']} ký tự: chỉ phân tích {sent_chars}/{total_chars} ký tự "
                        "nội dung đầu tiên (theo thứ tự trong bài).")
    warning = (f"Nhận xét AI: {failed}/{n_chunks} khối không phân tích được ({', '.join(names) or 'không rõ'}); kết quả "
               "chỉ gồm các khối còn lại.") if failed else None
    _log(usage, t0, None)
    return {"label": LABEL, "enabled": True, "model": model, "items": items, "note": " ".join(notes), "status": "done",
            "sent_at": sent_at, "replayed": table is not None, "usage": dict(usage, seconds=seconds, chunks=n_chunks, failed_chunks=failed,
                                              truncated=truncated, sent_chars=sent_chars, total_chars=total_chars)}, warning


def _log(usage, t0, error):
    """Metrics only: call count, tokens, timing, error name. NO request / response content."""
    log.info("ai_comment: %d calls, %d prompt tokens, %d completion tokens, %.1f s, error=%s", usage["calls"],
             usage["prompt_tokens"], usage["completion_tokens"], time.monotonic() - t0, error or "none")
