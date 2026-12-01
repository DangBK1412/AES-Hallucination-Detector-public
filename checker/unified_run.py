# -*- coding: utf-8 -*-
"""3B-3: THE UNIFIED FLOW — one run for one PDF report (rubric optional) -> ONE shared JSON (eval/unified_schema.py).

Step order (every PDF representation comes from RunContext — the PDF is extracted once, even with a rubric):
  1. text_layer        : checks the text layer (compliance_checks_v1.text_layer_status). No text layer -> stops early, writes `errors`.
  2. references        : splits the reference list + citing sentences + cited flags — EXACTLY the /scan chain (app.py):
                         parse_references_from_sections, then ONE in-text analysis (3F: checker/in_text_citations, via
                         one_step_check.in_text_analysis) giving the citing sentences, the cited flags and the `in_text` block.
  3. verify            : verifies each entry (verify_citation like verify_all, use_crossref=online_lookup). Lookup off -> every
                         entry UNVERIFIABLE, 0 network requests.
  4. score             : compute_quality_score per entry + reference_list_summary (S̄ = the mean of S(r), as in /scan).
  5. content           : ONLY with a rubric — the content part via checker/one_step_check.run_check, sharing ctx. No rubric ->
                         no LLM is called.
  6. ai_comment        : 3B-6 — «Nhận xét của AI – tham khảo (thử nghiệm)» (checker/ai_comment): ONLY when external_ai=True AND
                         ai_consent=True (the server received the consent confirmation) AND OPENAI_API_KEY is set; any condition
                         missing -> skipped with a reason, 0 calls. Doesn't receive / doesn't edit citations, overview.
  7. annotate          : 3B-5 — locates each entry / citing sentence in the PDF (filling citations[].pdf_boxes) and, if
                         `annotated_pdf` is given, saves a COPY of the submission with highlights + notes (checker/pdf_annotate);
                         3F round 2: also locates the sentence of each matched in-text citation (in_text.citations[].pdf_boxes,
                         for the result page only — not drawn in the annotated copy, not counted in run.annotation);
                         3B-6: AI-flagged sentences highlighted purple. Entries that can't be located -> skipped, counted in
                         run.annotation; an error doesn't break the job.
Steps 3–4 use checker/one_step_check.citation_results (the same function /check uses) -> the same list is only verified ONCE.

`progress(event)` (optional) receives a dict: {"step", "phase": "start"|"end"|"progress", ...}; the verify step also sends
{"done": 12, "total": 20}; the content step relays run_check's messages ({"message": ...}).
Doesn't edit verifier.py / quality_score.py / compliance_checks_v1.py; /scan, /check, /report behavior unchanged.
"""
from checker import config as _config
import datetime
import os
import time
import uuid

from checker.run_context import RunContext

from checker.ai_comment import LABEL as AI_COMMENT_LABEL  # noqa: E402,F401 -- "Nhận xét của AI – tham khảo (thử nghiệm)"
_NO_AUTHOR_YEAR = {"author": None, "year": None, "candidate_author": None, "candidate_year": None}
# 3B-4: short step names — also the keys of run.seconds (each step's OWN time, not cumulative; a step that didn't run = 0.0)
STEPS = ("text_layer", "extract", "references", "verify", "score", "content", "ai_comment", "annotate")
# 3F round 2: the display policy of the `in_text` block — the result page shows only the citation <-> source links
# (matched / matched_raw), never the flags: on two unseen samples their precision was 0.01 and 0.00 (docs/changes)
IN_TEXT_DISPLAY = "links_only"
_NO_ANNOTATION = {"file": None, "annotations": 0, "refs_annotated": 0, "sentences_annotated": 0, "refs_not_located": 0,
                  "sentences_not_located": 0, "ai_annotated": 0}


def status_names():
    """The verification statuses that really exist in the code — taken from quality_score's existence-score table (which lists
    every status verify_citation returns), not hard-coded here. When 3A-2 adds a new status to that table, status_counts gets it automatically."""
    from quality_score import _STATUS_TO_EXISTENCE_SCORE
    return list(_STATUS_TO_EXISTENCE_SCORE)


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _citation_item(r):
    bm = r.get("best_match")
    return {"id": r.get("id"), "raw": r.get("raw"), "year": r.get("year"), "title": r.get("title"), "doi": r.get("doi"),
            "url": r.get("url"), "status": r.get("status"), "score": r.get("quality_score"),
            "breakdown": r.get("quality_breakdown"), "reason": r.get("explanation"),
            "best_match": ({"title": bm.get("title"), "source": bm.get("source"), "similarity": r.get("similarity")}
                           if bm else None),
            "in_body": r.get("in_body_cited"), "context_sentence": r.get("context_sentence"), "pdf_boxes": [],
            # 3A-2: compares first author / year with the best candidate (verifier.compare_author_year); no lookup -> null
            "author_year_match": dict(r.get("author_year_match") or _NO_AUTHOR_YEAR)}


def _content_from_check(res):
    """run_check's result -> the `content` block: content unchanged, only keys renamed (row -> criterion, result -> evaluation)."""
    return {"rubric_used": True, "status": res.get("status"), "header": res.get("header"), "how": res.get("how"),
            "message": res.get("message") or res.get("llm_error"),
            "qd2020_groups": res.get("stacked_groups"), "qd2020_findings": res.get("findings"),
            "rows": [{"row_id": it["row"].get("row_id"), "criterion": it["row"], "evaluation": it["result"]}
                     for it in res.get("rows") or []]}


def run_unified(pdf_path, rubric_path=None, *, online_lookup: bool, external_ai: bool = False, ctx=None, progress=None,
                annotated_pdf=None, ai_consent: bool = False, job_dir=None) -> dict:
    from citation_inbody_check import reference_list_summary
    from checker import label_store
    from checker import ollama_local as ol
    from checker import one_step_check as osc

    ctx = ctx or RunContext(pdf_path)
    started = _now()
    errors = []

    step_seconds = {s: 0.0 for s in STEPS}
    step_t0 = {}

    def emit(step, phase, **kw):
        if phase == "start":
            step_t0[step] = time.perf_counter()
        elif phase in ("end", "error", "skip") and step in step_t0:
            step_seconds[step] = round(step_seconds[step] + time.perf_counter() - step_t0.pop(step), 3)
        if progress:
            progress(dict(step=step, phase=phase, **kw))

    annotation = dict(_NO_ANNOTATION)
    in_text = [None]                                        # 3F round 1: the `in_text` block, set at step 2

    from checker import ai_comment as aic
    ai_off = (aic.empty(True, "skipped", "bài nộp không đọc được — không gửi đi") if external_ai
              else aic.empty(False, "off", aic.REASON_OFF))

    def finish(overview, citations, content, ai=ai_off):
        from checker.in_text_citations import empty_block
        block = in_text[0] if in_text[0] is not None else empty_block()
        block["display"] = IN_TEXT_DISPLAY                   # 3F round 2: the UI shows links only (no flags)
        return {"run": {"id": uuid.uuid4().hex, "started": started, "finished": _now(), "seconds": dict(step_seconds),
                        "online_lookup": bool(online_lookup), "external_ai": bool(external_ai),
                        "models": {"content": content_model, "ai_comment": ai.get("model")},
                        "code_version": label_store.code_version(),
                        # 1.0.0: the app version (VERSION file) + a hash of the config parts affecting verdicts and scores
                        "app_version": _config.app_version(), "config_hash": _config.config_hash(),
                        "files": {"pdf": os.path.basename(str(pdf_path)),
                                  "rubric": os.path.basename(str(rubric_path)) if rubric_path else None},
                        "annotation": annotation},
                "overview": overview, "citations": citations,
                # 3F round 1: every in-text citation matched to the list (matched / mismatch / missing_in_list) + uncited
                "in_text": block, "content": content,
                "ai_comment": ai, "errors": errors}

    content_model = None
    empty_overview = {"citation_score": None, "in_body_rate": None, "n_refs": 0,
                      "status_counts": {s: 0 for s in status_names()}}
    no_content = {"rubric_used": False, "rows": []}

    content_on_stop = dict(no_content, rubric_used=bool(rubric_path)) if rubric_path else no_content

    def fail(step, message):
        """3B-4d task 1: records the error of ONE step (a user-readable reason) and reports it to the wait page."""
        errors.append({"step": step, "message": message})
        emit(step, "error", message=message)

    # 1. text layer — if the submission can't be read, STOP the whole job, with a specific reason
    emit("text_layer", "start")
    try:
        st = ctx.text_layer()
    except Exception as e:                                  # broken PDF / not a PDF
        fail("text_layer", f"Không mở được tệp bài nộp: tệp PDF bị hỏng hoặc không phải PDF ({_short(e)}).")
        return finish(empty_overview, [], content_on_stop)
    emit("text_layer", "end", ok=bool(st["ok"]))
    if not st["ok"]:
        fail("text_layer", st["message"])
        return finish(empty_overview, [], content_on_stop)

    # 1b. extract PDF -> Markdown -> sections (pdf_to_markdown + parse_sections, once, shared by every later step)
    emit("extract", "start")
    try:
        _ = ctx.sections
    except Exception as e:
        fail("extract", f"Không trích được nội dung bài nộp từ PDF ({_short(e)}).")
        return finish(empty_overview, [], content_on_stop)
    emit("extract", "end")

    # 2. the reference list (the /scan chain: no extra parse_references(md) as in /check)
    citations, overview, refs, results = [], empty_overview, [], None
    emit("references", "start")
    try:
        refs = osc.references(ctx, fallback=False)
        if refs:                                            # 3F round 1: pure text, always on (no rubric, no lookup)
            from checker.in_text_citations import json_block
            in_text[0] = json_block(osc.in_text_analysis(ctx, refs))
            for c in in_text[0]["citations"]:
                c["pdf_boxes"] = []                         # 3F round 2: filled at step 7 (matched / matched_raw only)
                c["support"] = None                         # 3F round 2b: filled after step 4 (matched / matched_raw only)
        emit("references", "end", n=len(refs))
        if not refs:
            errors.append({"step": "references", "message": osc.empty_reference_reason(ctx)})
    except Exception as e:
        fail("references", f"Lỗi khi tách danh mục tài liệu tham khảo ({_short(e)}).")

    # 3. verify each entry (citation_results: an error in ONE entry -> that entry is UNVERIFIABLE with a reason, others keep their results)
    if refs:
        emit("verify", "start", done=0, total=len(refs))
        try:
            _cits, results = osc.citation_results(ctx, refs, use_crossref=online_lookup,
                                                  progress=lambda i, n: emit("verify", "progress", done=i, total=n))
            emit("verify", "end", done=len(results), total=len(refs))
            down = getattr(ctx, "lookup_unavailable", None) or []
            if down:                                       # 3B-5 task 0a: warning about unresponsive sources (top of the result page)
                errors.append({"step": "verify", "message": f"Một số nguồn tra cứu không trả lời: {', '.join(down)}. "
                                                            "Các mục liên quan chưa được kiểm chứng."})
            events = getattr(ctx, "lookup_events", None) or {}
            if events:                                     # 3B-8 batch 3: half-open breaker — records trip / reopen counts
                errors.append({"step": "verify", "message": "Nguồn tra cứu tạm ngắt rồi thử lại: " + "; ".join(
                    f"{k} ngắt {n} lần, mở lại {m} lần" for k, (n, m) in sorted(events.items())) + "."})
            n_failed = sum(1 for r in results if r.get("lookup_failed"))
            if n_failed:
                errors.append({"step": "verify", "message": f"{n_failed}/{len(results)} mục không tra cứu được (lỗi mạng "
                                                            "hoặc dịch vụ) — ghi là «Không kiểm được», chưa kết luận."})
        except Exception as e:
            fail("verify", f"Lỗi khi tra cứu nguồn ({_short(e)}).")

    # 4. score
    if results is not None:
        emit("score", "start")
        try:
            summ = reference_list_summary(results)
            counts = {s: 0 for s in status_names()}
            for r in results:                              # an unknown status (not in the table) is still counted, not lost
                counts[r.get("status")] = counts.get(r.get("status"), 0) + 1
            overview = {"citation_score": summ["avg_quality_score"], "in_body_rate": summ["in_body_rate"],
                        "n_refs": summ["n"], "status_counts": counts}
            citations = [_citation_item(r) for r in results]
            emit("score", "end", citation_score=overview["citation_score"])
        except Exception as e:
            fail("score", f"Lỗi khi chấm điểm trích dẫn ({_short(e)}).")

    # 3F round 2b: how close each matched citing sentence is to the cited source's abstract — DISPLAY ONLY
    # (checker/in_text_support: c(r)'s semantic_match; compared only for a source whose right document was found).
    # Reads the verified entries; changes no verdict, no score. An error here leaves `support` empty, nothing else.
    if in_text[0] is not None and results is not None:
        try:
            from checker import in_text_support
            in_text_support.annotate(in_text[0]["citations"], results)
        except Exception as e:
            for c in in_text[0]["citations"]:
                c["support"] = None
            errors.append({"step": "score", "message": f"Không tính được độ gần nghĩa của câu trích ({_short(e)})."})

    # 5. rubric-based content (only with a rubric) — an unusable rubric does NOT break the citation part
    content = no_content
    if rubric_path:
        emit("content", "start")
        try:
            n0 = ol.calls_in_thread()
            res = osc.run_check(rubric_path, pdf_path, persist=False, use_crossref=online_lookup, ctx=ctx,
                                progress=lambda msg: emit("content", "progress", message=msg))
            if ol.calls_in_thread() > n0:
                content_model = ol.OLLAMA_MODEL
            content = _content_from_check(res)
            if res.get("status") != "done":
                fail("content", f"{res.get('status')}: {content['message']}")
            else:
                emit("content", "end", status=res.get("status"))
        except Exception as e:
            msg = _rubric_reason(e)
            content = {"rubric_used": True, "status": "error", "header": None, "how": None, "message": msg,
                       "qd2020_groups": None, "qd2020_findings": None, "rows": []}
            fail("content", msg)

    # 6. AI comments (3B-6) — its own error-catching block; the AI doesn't receive or edit citations / overview
    ai = aic.empty(False, "off", aic.REASON_OFF)
    emit("ai_comment", "start")
    if not external_ai:
        emit("ai_comment", "end", enabled=False)
    else:
        try:
            ai, warning = aic.run(ctx, pdf_path, consent=ai_consent, work_dir=job_dir,
                                  progress=lambda i, n: emit("ai_comment", "progress", done=i, total=n))
            if warning:
                errors.append({"step": "ai_comment", "message": warning})
            if ai["status"] == "skipped":
                emit("ai_comment", "skip", message=ai["note"])
            else:
                emit("ai_comment", "end", enabled=True, n=len(ai["items"]))
        except Exception as e:
            msg = str(e) if isinstance(e, aic.AICommentError) else f"Lỗi khi tạo nhận xét AI ({_short(e)})."
            ai = dict(aic.empty(True, "error", msg, model=aic.load_config()["model"]),
                      sent_at=datetime.datetime.now().isoformat(timespec="seconds"))
            fail("ai_comment", msg)

    # 7. the annotated PDF (3B-5) — an error here only loses the annotated copy, the score and citation table stay intact.
    #    3B-6: AI-flagged sentences highlighted purple, separate from the citation colors.
    if citations or ai["items"]:
        emit("annotate", "start")
        try:
            from checker import pdf_annotate
            marks, stats = pdf_annotate.locate(pdf_path, citations, in_text=(in_text[0] or {}).get("citations"))
            ai_marks = pdf_annotate.ai_marks(ai["items"])
            annotation.update(stats, ai_annotated=len(ai_marks))
            if annotated_pdf:
                annotation["annotations"] = pdf_annotate.write_annotated(pdf_path, annotated_pdf, marks + ai_marks)
                annotation["file"] = os.path.basename(str(annotated_pdf))
            emit("annotate", "end", **{k: v for k, v in annotation.items() if k != "file"})
        except Exception as e:
            for c in citations + ((in_text[0] or {}).get("citations") or []):
                c["pdf_boxes"] = []
            annotation.update(_NO_ANNOTATION)
            fail("annotate", f"Không tạo được PDF có đánh dấu ({_short(e)}).")
    return finish(overview, citations, content, ai)


def _short(e, n=200):
    s = f"{type(e).__name__}: {e}"
    return s if len(s) <= n else s[:n - 1] + "…"


def _rubric_reason(e):
    """A readable reason when the rubric can't be used: takes rubric_interpret's sentence as is ("không đọc được rubric: Rubric này
    là bản scan …"), dropping the technical prefix."""
    msg = str(e) if isinstance(e, ValueError) and str(e) else _short(e)
    msg = msg.replace("không đọc được rubric: ", "", 1)
    return msg if msg.startswith(("Rubric", "rubric")) else f"Không dùng được rubric: {msg}"
