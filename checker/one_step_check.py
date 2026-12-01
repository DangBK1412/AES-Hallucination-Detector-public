# -*- coding: utf-8 -*-
"""
2C-1 stage — RUNS the single-step pipeline: the rubric interpretation (checker/rubric_interpret.py) + the PDF report
-> results BY RUBRIC ROW. No Flask (the web layer is check_web.py).

- A "checked against a QD 2020 group" row: if at least one such row exists, QD 2020 is STACKED onto the run
  (run_all with the QD 2020 rubric), then the counts of pass / fail / cannot-be-checked (+ not-applicable) clauses
  within the row's groups are summarized, along with a list of issues (clauses that "fail"). A row with the
  "in-text citation" group: adds the CITE-DUTY-01 result and the TWO citation-score numbers (list quality; the
  rate of entries cited in the body -- citation_inbody_check.py, always shown together).
- A "cannot be checked" row: the reason; "needs an oral defense"/"needs source code" -> the "Suggestion for the
  committee" section (VERBATIM from the rubric).
- A "content" row (2C-2): each sub-question -> checks the PRESENCE OF EVIDENCE per its "search spec"
  (checker/content_evidence.py): "has evidence" / "not found" / "cannot be checked" -- NO LLM/NLI, NO quality
  evaluation, shown in the "unverified" area.
2C-2, task 2: ONLY stacks the QD 2020 GROUPS that the rubric actually links to (a temporary sub-rubric, whose
per-function params are merged from the full QD 2020 so that clause results within the group stay unchanged) --
no row referencing a group means QD 2020 isn't run at all.
Does not score by the rubric's levels.
"""
import copy
import json
import os
import tempfile

from checker import compliance_checks_v1 as cc
from checker import content_evidence as ce
from checker import rubric_interpret as ri

COUNCIL_REASONS = ("cần vấn đáp", "cần mã nguồn")
OUT_OF_SCOPE_REASON = "ngoài phạm vi file báo cáo"
STATUSES = ("đạt", "không đạt", "không kiểm được", "không áp dụng")
# 1.2.0: clauses shown for reference only — not counted as pass / fail, not listed as «not met». CITE-DUTY-01 rests on
# the in-text matcher, whose flags were almost never right on unseen data (in_text.display = "links_only"); the
# reason sentence is in the UI dictionary (nd.tham_khao_ly_do.links_only), the finding stays in the JSON.
REFERENCE_ONLY = {"CITE-DUTY-01": "links_only"}
# 2F-1 task 3: online lookup disabled -> NO network requests are sent; the following parts cannot be checked (not scored)
OFFLINE_UNCHECKED = ("đã tắt tra cứu trực tuyến — không kiểm được: nguồn có tồn tại thật không (CrossRef/arXiv/Google "
                     "Scholar), nội dung trích có khớp nguồn không, link DOI/URL còn hoạt động không; các phần này không "
                     "tính vào điểm chất lượng")


def linked_groups(interp):
    """QD 2020 groups the rubric ACTUALLY links to (in config order)."""
    gs = set()
    for r in interp["rows"]:
        if r["kind"] == ri.KIND_GROUP:
            gs.update(r["groups"])
    return ri._order_groups(gs)


def needs(interp):
    rows = interp["rows"]
    need_qd = bool(linked_groups(interp))
    need_cite = any(r["kind"] == ri.KIND_GROUP and "trich_dan" in r["groups"] for r in rows)
    return need_qd, need_cite


def needs_content(interp):
    return any(r["kind"] == ri.KIND_CONTENT and r.get("questions") for r in interp["rows"])


def build_subset_rubric(groups):
    """-> a QĐ 2020 rubric dict containing ONLY clauses belonging to `groups`. Each function's params =
    params_for(the FULL QD 2020, function) -- merged from EVERY clause of that function (e.g. check_abbreviations:
    acronym_threshold from ABBR-LIST-01, min_uses from ABBR-USAGE-01); otherwise a clause within the group could get
    blocked for "missing a param" when the clause declaring that param lies outside the group."""
    from checker import rubric_loader as rl
    full = json.loads(ri.QD2020_RUBRIC_PATH.read_text(encoding="utf-8"))
    ids = set()
    for g in groups:
        ids.update(ri.load_config()["group_ids"][g])
    sub = {k: v for k, v in full.items() if k not in ("criteria", "content_hash")}
    sub["name"] = f"{full.get('name', 'QĐ 2020')} — chỉ các nhóm: {', '.join(groups)}"
    sub["criteria"] = []
    for c in full["criteria"]:
        if c["id"] not in ids:
            continue
        c = copy.deepcopy(c)
        if c.get("kind") == "tất định":
            c["check"]["params"] = rl.params_for(full, c["check"]["function"])
        sub["criteria"].append(c)
    return sub


def qd2020_findings(pdf_path, groups, entries=None):
    """Stacks QD 2020 -- ONLY the linked groups (a temporary sub-rubric, loaded via rubric_loader like any other rubric).
    1.2.0: `entries` = the source checker's reference list (raw texts) -> the reference-list clauses count those
    entries (compliance_checks_v1.shared_reference_entries), the same as the source part of the result page."""
    sub = build_subset_rubric(groups)
    fd, path = tempfile.mkstemp(suffix=".json", prefix="qd2020_subset_")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(sub, f, ensure_ascii=False)
        with cc.shared_reference_entries(entries or []):
            return cc.run_all(str(pdf_path), rubric_path=path)
    finally:
        os.remove(path)


def source_entries(ctx):
    """1.2.0: the raw texts of the source checker's entries (the same list as run_unified's, fallback=False)."""
    return [r.get("raw") or "" for r in references(ctx, fallback=False)]


def references(ctx, fallback=True):
    """3B-3: the report's reference list (memoized in ctx). fallback=True: like the old /check —
    parse_references_from_sections(...) or parse_references(md); fallback=False: EXACTLY like /scan (app.py) —
    only parse_references_from_sections (this function falls back to parse_references on its own when there's no
    References section)."""
    from citation_extractor import parse_references, parse_references_from_sections, repair_link_hyphens

    def _f():
        # 3A-1b: citation branch's repair mode (rejoins entries split across a page break, n.d. years, titles) +
        # restores DOI/URL hyphens "-" lost from fitz's text layer. /compliance calls parse_references() without
        # repair -> unchanged.
        refs = parse_references_from_sections(ctx.sections, repair=True)
        refs = (refs or parse_references(ctx.md_text, repair=True)) if fallback else refs
        return repair_link_hyphens(refs, ctx.pdf_text()) if refs else refs
    return ctx.memo(("references", bool(fallback)), _f)


def _unverifiable_after_error(citation, exc):
    """3B-4d task 1: the result for an entry where the lookup step raised an error mid-way — UNVERIFIABLE with a
    reason (no conclusion drawn)."""
    r = dict(citation)
    r.update(best_match=None, similarity=0.0, semantic_score=None, link_ok=None, checked_url=None, link_note=None,
             status="UNVERIFIABLE", lookup_failed=True,
             author_year_match={"author": None, "year": None, "candidate_author": None, "candidate_year": None},
             explanation=f"Không tra cứu được mục này do lỗi giữa chừng ({type(exc).__name__}: {str(exc)[:120]}) — "
                         "chưa kết luận; chạy lại khi có mạng.")
    return r


def _unverifiable_unreachable(citation, down):
    """3B-5 task 0a: every lookup source has become "unavailable" within the job -> the remaining entries are NOT
    looked up, recorded as UNVERIFIABLE."""
    from verifier import LOOKUP_UNREACHABLE_REASON
    r = dict(citation)
    r.update(best_match=None, similarity=0.0, semantic_score=None, link_ok=None, checked_url=None, link_note=None,
             status="UNVERIFIABLE", lookup_failed=True,
             author_year_match={"author": None, "year": None, "candidate_author": None, "candidate_year": None},
             explanation=f"Không kiểm được: {LOOKUP_UNREACHABLE_REASON} ({', '.join(down)} không trả lời) — chưa kết "
                         "luận; chạy lại khi có mạng.")
    return r


NO_REFERENCE_SECTION = "không tìm thấy mục tài liệu tham khảo"
NO_REFERENCE_ENTRIES = "không tách được mục nào trong danh mục tài liệu tham khảo"


def empty_reference_reason(ctx):
    """3A-1b Task 0b: the reason the reference list is empty — no References section at all, or one exists but no
    entries could be split out of it."""
    from citation_extractor import reference_section_found
    return NO_REFERENCE_ENTRIES if reference_section_found(ctx.sections) else NO_REFERENCE_SECTION


def citation_results(ctx, refs, use_crossref=True, progress=None):
    """3B-3: the /scan pipeline for one reference list: the in-text citation sentence (3F: in_text_analysis) ->
    verifies EACH entry (exactly like verify_all: one TextSimilarityChecker for the whole list) -> quality_score
    (+ breakdown) -> annotate_in_body.
    -> (citations, results). Memoized in ctx by (use_crossref, reference-list content) -> /check and the unified
    pipeline share ONE verification pass when the reference list is the same. `progress(done, total)` is called
    after each entry."""
    import copy as _copy
    from citation_inbody_check import annotate_in_body
    from quality_score import compute_quality_score
    from text_similarity import TextSimilarityChecker
    from verifier import lookup_health_scope, verify_citation

    def _f():
        full_text = ctx.md_text
        citations = _copy.deepcopy(refs)
        # 3F round 1: the citing sentence and the cited flag come from ONE in-text analysis (the same mapping)
        analysis = in_text_analysis(ctx, refs)
        for c, sentence in zip(citations, analysis["sentence_of"]):
            c["context_sentence"] = sentence
        checker = TextSimilarityChecker() if citations else None
        results = []
        # 3B-5 task 0a: one LookupHealth for the whole reference list — a source that errors 3 times in a row stops
        # being called; once every search source is unavailable -> the remaining entries are immediately recorded
        # as "cannot be checked", without looking them up.
        with lookup_health_scope() as health:
            for i, c in enumerate(citations, 1):
                if use_crossref and health.all_search_down():
                    results.append(_unverifiable_unreachable(c, health.down_list()))
                else:
                    try:
                        results.append(verify_citation(c, checker, use_crossref=use_crossref))
                    except Exception as e:                 # 3B-4d: an error in ONE entry -> only that entry becomes UNVERIFIABLE, others are kept
                        results.append(_unverifiable_after_error(c, e))
                if progress:
                    progress(i, len(citations))
            # 3A-7 (v2) fix 4: ONE final pass over the entries left «Không kiểm được» because a lookup source failed (arXiv
            # overloaded, a network error): every tripped source gets one more trial, then those entries are looked up
            # again; if the source still fails it trips at once and the rest stay «Không kiểm được», as before. Only sources that
            # answered earlier in the job get that trial (verifier.LookupHealth.allow_final_trial).
            from verifier import LOOKUP_FINAL_RETRY
            retry = [k for k, r in enumerate(results) if r.get("status") == "UNVERIFIABLE" and r.get("lookup_failed")]
            trial = set(health.allow_final_trial()) if (use_crossref and LOOKUP_FINAL_RETRY and retry) else set()
            # an entry is retried only if a source it lacked gets the trial (no record of which -> retried)
            retry = [k for k in retry if trial and (trial & set(results[k].get("lookup_failed_sources") or trial))]
            if retry:
                for k in retry:
                    if health.all_search_down():
                        break
                    try:
                        r = verify_citation(citations[k], checker, use_crossref=use_crossref)
                    except Exception as e:             # noqa: BLE001 — same handling as the first pass
                        r = _unverifiable_after_error(citations[k], e)
                    r["final_retry"] = True
                    results[k] = r
        ctx.lookup_unavailable = health.down_list()
        ctx.lookup_events = health.events()          # 3B-8 round 3: {source: (number of outages, number of recoveries)}
        for c, r in zip(citations, results):
            qs = compute_quality_score(c, r)
            r["quality_score"], r["quality_breakdown"] = qs["score"], qs["breakdown"]
        annotate_in_body(citations, results, full_text, analysis=analysis)
        return citations, results
    return ctx.memo(("citation_results", bool(use_crossref), _refs_sig(refs)), _f)


def _refs_sig(refs):
    import hashlib as _hashlib
    return _hashlib.sha256("\n".join(str(r.get("raw")) for r in refs).encode("utf-8")).hexdigest()[:12]


def in_text_analysis(ctx, refs):
    """3F round 1: every in-text citation of the report matched to `refs` (checker/in_text_citations.analyze on ctx.md_text),
    memoized in ctx by the reference-list content. Pure text: no lookup, no LLM."""
    from checker.in_text_citations import analyze
    return ctx.memo(("in_text", _refs_sig(refs)), lambda: analyze(ctx.md_text, refs))


def citation_numbers(pdf_path, use_crossref=True, ctx=None):
    """The TWO citation-score numbers, using the EXACT /scan (app.py) path: PDF -> Markdown -> reference list ->
    lookup -> quality_score -> marks entries cited in the body (CITE-DUTY-01's own detector). 3B-2: the Markdown
    and sections come from `ctx` (checker/run_context.RunContext — extracts the PDF once per run); if not passed, a
    separate context is created. 3B-3: the core logic is factored into references() + citation_results() (shared
    with the unified pipeline); the output is unchanged."""
    from citation_inbody_check import reference_list_summary
    from checker.run_context import RunContext
    ctx = ctx or RunContext(pdf_path)
    refs = references(ctx, fallback=True)
    if not refs:
        return {"error": empty_reference_reason(ctx),
                "avg_quality_score": None, "in_body_rate": None, "n": 0, "n_in_body": 0, "use_crossref": use_crossref}
    _citations, results = citation_results(ctx, refs, use_crossref=use_crossref)
    out = reference_list_summary(results)
    out.update(error=None, use_crossref=use_crossref, offline_unchecked=None if use_crossref else OFFLINE_UNCHECKED)
    return out


def _short(msg, n=260):
    msg = " ".join(str(msg or "").split())
    return msg if len(msg) <= n else msg[:n - 1] + "…"


def evaluate_row(row, findings, citations, doc_index=None):
    """-> the result for 1 row (doesn't modify `row`)."""
    cfg = ri.load_config()
    if row["kind"] == ri.KIND_GROUP:
        if findings is None:
            return {"type": "group", "error": "chưa chạy QĐ 2020"}
        per_group = []
        all_ids = set()
        for g in row["groups"]:
            ids = set(cfg["group_ids"][g])
            all_ids |= ids
            fs = [f for f in findings if f.get("clause_id") in ids and f.get("clause_id") not in REFERENCE_ONLY]
            per_group.append({"group": g, "name": cfg["group_names"][g],
                              "counts": {s: sum(1 for f in fs if f.get("status") == s) for s in STATUSES}})
        fs = [f for f in findings if f.get("clause_id") in all_ids and f.get("clause_id") not in REFERENCE_ONLY]
        ref_only = [f for f in findings if f.get("clause_id") in all_ids and f.get("clause_id") in REFERENCE_ONLY]
        res = {"type": "group", "counts": {s: sum(1 for f in fs if f.get("status") == s) for s in STATUSES},
               "per_group": per_group,
               "issues": [{"clause_id": f["clause_id"], "sub": f.get("sub"), "message": _short(f.get("message"))}
                          for f in fs if f.get("status") == "không đạt"],
               "unchecked": [{"clause_id": f["clause_id"], "sub": f.get("sub"), "message": _short(f.get("message"), 160)}
                             for f in fs if f.get("status") == "không kiểm được"],
               # 1.2.0: for reference only (the computed status kept, never counted)
               "reference_only": [{"clause_id": f["clause_id"], "sub": f.get("sub"), "status": f.get("status"),
                                   "reason": REFERENCE_ONLY[f["clause_id"]], "message": _short(f.get("message"))}
                                  for f in ref_only]}
        if "trich_dan" in row["groups"]:
            res["cite_duty"] = [{"sub": f.get("sub"), "status": f.get("status"), "message": _short(f.get("message"))}
                                for f in findings if f.get("clause_id") == "CITE-DUTY-01"]
            res["citation_numbers"] = citations
        return res
    if row["kind"] == ri.KIND_UNSUPPORTED:
        return {"type": "unsupported", "reason": row.get("reason"), "reason_detail": row.get("reason_detail"),
                "council": row.get("reason") in COUNCIL_REASONS,
                "out_of_scope": row.get("reason") == OUT_OF_SCOPE_REASON}
    qs = list(row.get("questions") or [])
    specs = [ce.upgrade_spec(q, sp) for q, sp in zip(qs, row.get("question_search") or [])]   # 2C-5: old search spec -> concept
    while len(specs) < len(qs):
        specs.append(ce.make_search_spec(qs[len(specs)]))
    if doc_index is None:
        return {"type": "content", "unverified": True, "note": ce.UNVERIFIED_NOTE, "error": "chưa dựng chỉ mục báo cáo",
                "questions": [], "counts": {}}
    res = ce.evaluate_questions(qs, specs, doc_index)
    return {"type": "content", "unverified": True, "note": ce.UNVERIFIED_NOTE, "questions": res,
            "counts": {v: sum(1 for x in res if x["result"] == v) for v in ce.RESULTS}}


def header_text(interp):
    if interp.get("based_on_review"):
        b = interp["based_on_review"]
        t = f"Rubric đã được duyệt (phiên bản {b['version']}, phiên {b['job_id'][:8]}, mã băm {b['rubric_hash']})"
    else:
        t = "Rubric do máy tự hiểu, chưa có người duyệt"
    if interp.get("edits"):
        t += f" — có {len(interp['edits'])} sửa trên trang kết quả"
    return t


def evaluate_all(interp, findings, citations, doc_index=None):
    return [{"row": r, "result": evaluate_row(r, findings, citations, doc_index)} for r in interp["rows"]]


def run_check(rubric_path, report_pdf, job_id="", reviewer="", ignore_reviewed=False, persist=True,
              use_crossref=True, progress=None, ctx=None):
    """The full single-step pipeline. -> result dict (status 'done' | 'no_text_layer'). 3B-2: every representation
    of the report comes from `ctx` (RunContext, each thing computed once; per-step timing is in ctx.seconds) — the
    PDF-reading order is unchanged."""
    from checker.run_context import RunContext
    ctx = ctx or RunContext(report_pdf)
    def step(msg):
        if progress:
            progress(msg)
    step("Hiểu rubric")
    try:
        interp, how = ri.get_or_build(rubric_path, job_id=job_id, reviewer=reviewer, ignore_reviewed=ignore_reviewed,
                                      persist=persist)
    except ri.LLMIncomplete as e:
        # 2C-4 task 2: LLM/Ollama error -> NO result looking normal at all, NO interpretation is saved
        return {"status": "llm_error", "llm_error": e.args[0], "interpretation": None}
    step("Kiểm tra lớp chữ của báo cáo")
    st = ctx.text_layer()
    if not st["ok"]:
        return {"status": "no_text_layer", "message": st["message"], "interpretation": interp, "how": how}
    need_qd, need_cite = needs(interp)
    groups = linked_groups(interp)
    findings = citations = doc_index = None
    if need_qd:
        step(f"Chạy các phép kiểm QĐ 2020 — chỉ các nhóm được liên kết: {', '.join(groups)}")
        findings = ctx.memo(("qd2020", tuple(groups)), lambda: qd2020_findings(report_pdf, groups, source_entries(ctx)))
    if need_cite:
        step("Tính điểm trích dẫn (chất lượng danh mục, tỉ lệ được trích trong thân bài)")
        citations = ctx.memo(("citations", bool(use_crossref)), lambda: citation_numbers(report_pdf, use_crossref=use_crossref, ctx=ctx))
    if needs_content(interp):
        step("Tìm bằng chứng cho câu hỏi nội dung (chưa kiểm chứng)")
        doc_index = ctx.doc_index()
    return {"status": "done", "interpretation": interp, "how": how, "header": header_text(interp),
            "stacked_qd2020": need_qd, "stacked_groups": groups, "findings": findings, "citations": citations,
            "rows": evaluate_all(interp, findings, citations, doc_index)}


def rerun_row(result, new_interp, row_id, report_pdf, use_crossref=True, ctx=None):
    """After 1 edit: ONLY recomputes row `row_id` (QD 2020/the citation score only run if that row needs them and
    they weren't run last time). -> a new result (a shallow copy, new rows)."""
    row = next(r for r in new_interp["rows"] if r["row_id"] == row_id)
    findings, citations = result.get("findings"), result.get("citations")
    groups = list(result.get("stacked_groups") or [])
    if row["kind"] == ri.KIND_GROUP and (findings is None or not set(row["groups"]) <= set(groups)):
        # a group not yet stacked -> run ONLY those additional groups, merging into the old result (groups already present aren't re-run)
        extra = [g for g in row["groups"] if g not in groups]
        from checker.run_context import RunContext
        ctx = ctx or RunContext(report_pdf)
        new_f = qd2020_findings(report_pdf, extra, source_entries(ctx))
        extra_ids = {i for g in extra for i in ri.load_config()["group_ids"][g]}
        findings = list(findings or []) + [f for f in new_f if f.get("clause_id") in extra_ids]
        groups = ri._order_groups(set(groups) | set(extra))
    from checker.run_context import RunContext
    ctx = ctx or RunContext(report_pdf)
    if row["kind"] == ri.KIND_GROUP and "trich_dan" in row["groups"] and citations is None:
        citations = citation_numbers(report_pdf, use_crossref=use_crossref, ctx=ctx)
    doc_index = ctx.doc_index() if row["kind"] == ri.KIND_CONTENT and row.get("questions") else None
    rows = []
    for item in result["rows"]:
        if item["row"]["row_id"] == row_id:
            rows.append({"row": row, "result": evaluate_row(row, findings, citations, doc_index)})
        else:
            rows.append({"row": next(r for r in new_interp["rows"] if r["row_id"] == item["row"]["row_id"]),
                         "result": item["result"]})
    return dict(result, interpretation=new_interp, header=header_text(new_interp), findings=findings,
                citations=citations, stacked_qd2020=result.get("stacked_qd2020") or findings is not None,
                stacked_groups=groups, rows=rows)
