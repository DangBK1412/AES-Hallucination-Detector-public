# -*- coding: utf-8 -*-
"""
app.py - Web App Demo
----------------------
UI that lets an instructor:
  1. Upload a PDF (or .txt) of a student's essay.
  2. The system extracts the text and parses out citations.
  3. Each citation is cross-checked against CrossRef/arXiv/Google Scholar.
  4. The report is shown, with RED highlighting on citations that look
     fabricated (hallucinated).

3B-7: a PDF upload is archived under output/ as a dated Markdown file (pymupdf4llm conversion) and a parsed sections
JSON (step01_parse_sections) ONLY when CITATION_LAB=1 and CITATION_SCAN_ARCHIVE=1; otherwise nothing is kept.
Citation API lookups (CrossRef/arXiv/Google Scholar) are cached in
citation_search_cache.json by verifier.py and reused automatically whenever
the same title is looked up again, across every scan.

Run: python app.py   (defaults to http://127.0.0.1:5000)
"""

import datetime
import json
import os
import re
import tempfile
import threading
import time
import uuid

from flask import Flask, Response, abort, render_template, request, redirect, url_for, flash, jsonify
from werkzeug.utils import secure_filename

from citation_extractor import parse_references, parse_references_from_sections, repair_link_hyphens
from checker.in_text_citations import analyze as analyze_in_text
from checker.run_context import RunContext
from pdf_highlight import extract_words_per_page, locate_text_bboxes, boilerplate_pages_from_sections
from pdf_to_md import pdf_to_markdown
from quality_score import compute_quality_score
from citation_inbody_check import annotate_in_body, reference_list_summary
from verifier import verify_all

from feedback_claim_map import map_claims_to_feedback
from step01_parse_sections import parse_sections, attach_full_text, sections_to_json
from step04_evidence_retrieval import load_chunks
from run_pipeline_3 import run_pipeline_collect, ollama_is_reachable
from run_pipeline_5 import run_pipeline5_collect, build_lecturer_summary_data

ALLOWED_EXTENSIONS = {"pdf", "txt"}
REPORT_EXTENSIONS = {"md", "txt", "pdf"}
# Bugfix 2026-11-06: CITATION_UPLOAD_DIR env var (set only by tests, points to a temp dir) so tests don't write to the
# real uploads/. Not set -> uploads/ as before (product behavior unchanged).
from checker import config as _config   # noqa: E402 -- 1.0.0: 3-layer config (config/default.json < local < environment)
UPLOAD_FOLDER = _config.get("app.upload_dir") or os.path.join(os.path.dirname(__file__), "uploads")
OUTPUT_FOLDER = os.path.join(os.path.dirname(__file__), "output")
LOG_FOLDER = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)
os.makedirs(LOG_FOLDER, exist_ok=True)

DEFAULT_CRITERION = "System design quality -- does the solution address scalability challenges?"

app = Flask(__name__)
# 2F-2 task 0a: session key read from APP_SECRET_KEY; if absent -> generated randomly at startup (sessions/flash messages lost on restart)
app.secret_key = _config.secret("APP_SECRET_KEY")
if not app.secret_key:
    import secrets as _secrets
    app.secret_key = _secrets.token_hex(32)
    print("WARNING: APP_SECRET_KEY not set — using a random session key; sessions and flash messages will be lost on restart.")
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = _config.get("app.max_upload_mb") * 1024 * 1024  # default 20MB

# 2F-1 task 1: USER MODE (default) / DEVELOPMENT MODE (CITATION_LAB=1). In user mode only the "submit rubric + report"
# flow remains (/check, /rubric = the advanced mode /check uses, /static); the old experimental/measurement pages
# return 404 (NO route is deleted — re-enable with CITATION_LAB=1). Read the env var on EVERY request so tests can
# toggle it. 3B-4: the user-facing flow is the UNIFIED UI (unified_web.py: /, /run, /r/<job>). /check/* redirects to
# / in user mode (still usable under CITATION_LAB=1 like the other LAB pages); /rubric unchanged; the old /scan page
# is at GET /scan.
LAB_ONLY_PREFIXES = ("/review", "/verify2e", "/report", "/compliance", "/scan")


def lab_mode():
    return _config.get("app.lab_mode")   # CITATION_LAB env var, read on EVERY call


# 3B-7 task 4: /scan only saves the Markdown + split sections to output/ when CITATION_LAB=1 AND this var = 1 (not saved by default).
SCAN_ARCHIVE_ENV = "CITATION_SCAN_ARCHIVE"


def scan_archive_enabled():
    return lab_mode() and _config.get("app.scan_archive")   # CITATION_SCAN_ARCHIVE


@app.context_processor
def _inject_lab_mode():
    return {"lab_mode": lab_mode()}


@app.before_request
def _user_mode_gate():
    if lab_mode():
        return None
    if request.path == "/check" or request.path.startswith("/check/"):
        return redirect(url_for("unified_index"))
    if request.path.startswith(LAB_ONLY_PREFIXES):
        abort(404)
    return None

# ---------------------------------------------------------------------------
# Whole-document audit (run_pipeline_5.py, --unsupported-only mode) runs in the BACKGROUND
# ---------------------------------------------------------------------------
# Each time /report/scan runs, besides the synchronous AES pipeline (4-ish
# claims from 1 section), it also spawns a BACKGROUND thread that audits the
# WHOLE document (many more claims, grouped by missing-evidence type) --
# because this audit is slow (~30-60 min, one LLM call per chunk), it can't
# run inside a single web request. Progress + results are stored in
# AUDIT_JOBS[report_id]; the client polls via /report/<id>/audit.
#
# NOTE: an in-memory dict -> only works for a single-process Flask dev server.
# If deployed with multiple workers (gunicorn -w N) this needs to move to
# Redis/DB.
AUDIT_JOBS = {}
_AUDIT_LOCK = threading.Lock()


def _run_background_audit(report_id: str, json_path: str, log_path: str) -> None:
    """Runs run_pipeline5_collect(unsupported_only=True) in a background
    thread, updating progress in AUDIT_JOBS[report_id]. Writes the
    result/error to the same log file as the scan (log_path) when done."""
    def _progress(done, total):
        with _AUDIT_LOCK:
            AUDIT_JOBS[report_id]["done"] = done
            AUDIT_JOBS[report_id]["total"] = total

    _t0 = time.perf_counter()
    try:
        # backend='openai' (gpt-4o-mini) + 8 parallel workers -- brings the
        # whole-document audit from ~30-60 min (local Ollama, sequential)
        # down to ~1-3 min. If OPENAI_API_KEY is not set,
        # run_pipeline5_collect raises -> fails fast below instead of
        # hanging.
        # check_factual_errors + check_contradictions are ALWAYS ON (not
        # only when the user picks "lecturer mode") -- so the UI can toggle
        # Student/Lecturer instantly FROM DATA ALREADY FETCHED, without
        # calling the server again (same mechanism as the existing EN/VI
        # toggle). Costs ~+10-20s and ~+$0.01 per audit.
        result = run_pipeline5_collect(
            json_path, unsupported_only=True, progress_cb=_progress,
            backend="openai", max_workers=8,
            check_factual_errors=True, check_contradictions=True,
        )
        # Groups claims by SEVERITY (high/medium/low) -> within each level, grouped
        # by claim_type. Plus an "excluded" level (system specs removed by the
        # pre-filter) + severity_counts. Each item keeps both EN and VI -- the UI has an
        # EN/VI button that only switches the displayed field, with NO extra translation model call.
        by_severity = {"high": [], "medium": [], "low": []}
        for c in result["claims"]:
            by_severity.setdefault(c["severity"], []).append({
                "claim": c["claim"],
                "claim_vi": c.get("claim_vi", c["claim"]),
                "reason": c["reason"],
                "reason_vi": c.get("reason_vi", c["reason"]),
                "section_title": c["section_title"],
                "claim_type": c["claim_type"],
                "suggested_action": c["suggested_action"],
                "confidence": c["confidence"],
                "confidence_note": c.get("confidence_note", ""),
                "review_flag": bool(c.get("review_flag")),
                "review_reason": c.get("review_reason", ""),
                # 2D-4 (only when self_description_filter is on): de-prioritize mode -- 'low' sentences are still shown, sorted last
                "priority": c.get("priority"),
                "priority_rule": c.get("priority_rule"),
                "priority_label": c.get("priority_label"),
            })
        excluded = [{
            "claim": e["claim"],
            "claim_vi": e.get("claim_vi", e["claim"]),
            "section_title": e["section_title"],
            "exclude_reason": e["exclude_reason"],
        } for e in result.get("excluded", [])]
        # The summary for the INSTRUCTOR (tier 1/2/3, distribution by chapter) --
        # computed from the SAME result, with no extra LLM call. See
        # run_pipeline_5.build_lecturer_summary_data() (shared with the CLI
        # --mode lecturer) and lecturer_mode_docs.md.
        lecturer = build_lecturer_summary_data(result)
        with _AUDIT_LOCK:
            AUDIT_JOBS[report_id].update(
                status="done",
                by_severity=by_severity,
                excluded=excluded,
                lecturer=lecturer,
                severity_counts=result.get("severity_counts", {}),
                n_candidates=result.get("n_candidates", 0),
                n_claims=len(result["claims"]),
                n_review_flagged=result.get("n_review_flagged", 0),
                funnel=result.get("funnel", {}),
                per_section_trace=result.get("per_section_trace", []),
                sections_no_chunk=result.get("sections_no_chunk", []),
                elapsed_seconds=round(time.perf_counter() - _t0, 2),
                # Gap-7 #2: the number of failed chunks (rate limit/timeout/...) where
                # _process_one() (pipeline5/collect.py) swallowed the exception and
                # returned items=[] -- the audit is still "done" but may be MISSING claims.
                # The UI must show this clearly when > 0, not treat it as a complete
                # audit -- see report_result.html.
                failed_chunks=result.get("failed_chunks", 0),
                failed_chunk_sections=result.get("failed_chunk_sections", []),
            )
        sc = result.get("severity_counts", {})
        fn = result.get("funnel", {})

        # Every claim the AI found in the background audit -- this is the "AI's citation
        # output" for the AES part that _append_log() above (aggregate figures only)
        # never recorded; now every claim is logged in full by severity level.
        severity_log_lines = []
        for level in ("high", "medium", "low"):
            items = by_severity.get(level, [])
            if not items:
                continue
            severity_log_lines.append(f"--- Severity: {level} ({len(items)}) ---")
            for it in items:
                flag = "  [REVIEW: " + it["review_reason"] + "]" if it["review_flag"] else ""
                severity_log_lines.append(
                    f"  - [{it['claim_type']}] {it['claim']}"
                    f"  (section: {it['section_title']!r}, action: {it['suggested_action']}, "
                    f"confidence: {it['confidence']}){flag}"
                )
                severity_log_lines.append(f"      reason: {it['reason']}")
        if excluded:
            severity_log_lines.append(f"--- Excluded (design-spec, not a claim) ({len(excluded)}) ---")
            for e in excluded:
                severity_log_lines.append(f"  - {e['claim']}  (section: {e['section_title']!r}, reason: {e['exclude_reason']})")

        _append_log(log_path, [
            "",
            "=== Whole-document audit (background) -- DONE ===",
            f"Chunks processed: {result['n_chunks']}",
            f"Funnel: raw {fn.get('raw_claims', 0)} -> dedupe -{fn.get('dedupe_dropped', 0)} "
            f"-> candidates {fn.get('candidates', 0)} -> excluded {fn.get('excluded', 0)} "
            f"/ kept {fn.get('kept', 0)}",
            f"Candidate claims: {result.get('n_candidates', 0)}  ->  "
            f"high {sc.get('high', 0)} / medium {sc.get('medium', 0)} / "
            f"low {sc.get('low', 0)} / excluded {sc.get('excluded', 0)}",
            f"Flagged for review (contradiction): {result.get('n_review_flagged', 0)}",
            f"factual_error: {result.get('n_factual_errors', 0)}  "
            f"contradicted_by_evidence: {result.get('n_contradictions', 0)}",
            f"Failed chunks (silently dropped claims): {result.get('failed_chunks', 0)}"
            + (f" -- sections: {', '.join(result.get('failed_chunk_sections', []))}"
               if result.get("failed_chunks", 0) else ""),
            "",
            *severity_log_lines,
            "",
            f"Audit runtime: {round(time.perf_counter() - _t0, 2)}s",
        ])
    except Exception as e:
        import traceback
        with _AUDIT_LOCK:
            AUDIT_JOBS[report_id].update(status="error", error=str(e))
        _append_log(log_path, ["", "=== Whole-document audit (background) -- ERROR ===", traceback.format_exc()])


def _append_log(log_path: str, lines: list) -> None:
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("\n".join(str(x) for x in lines) + "\n")
    except Exception as e:
        print(f"[warn] Could not write log {log_path}: {e}")


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _dated_stem(original_filename: str) -> str:
    """'2026-08-20_my_thesis' from today's date + the uploaded filename
    (without extension), used to name every artifact archived under output/
    for a given upload."""
    date_str = datetime.date.today().isoformat()
    stem = secure_filename(os.path.splitext(original_filename)[0]) or "report"
    return f"{date_str}_{stem}"


_QS_CRITERIA = ("existence", "completeness", "format", "semantic")


def _read_quality_score_overrides(form) -> dict:
    """Reads quality-score weight/on-off overrides from the /scan form (the same
    form as the file upload, like how 'criterion'/'section' are read in the
    AES report route -- see report_scan()). A field not sent/invalid -> that field is
    SKIPPED (keeping the default in quality_score_config.
    json), NO wild guessing/NO crashing /scan just because of 1 bad input."""
    overrides = {}
    for name in _QS_CRITERIA:
        crit = {}
        # an HTML checkbox is ONLY sent when TICKED -- its absence means UNTICKED
        # (that criterion off), not "nothing sent".
        crit["enabled"] = form.get(f"qs_{name}_enabled") is not None
        weight_raw = form.get(f"qs_{name}_weight")
        if weight_raw:
            try:
                crit["weight"] = max(0.0, min(1.0, float(weight_raw)))
            except ValueError:
                pass  # not a number -- skipped, the default weight is used
        if crit:
            overrides[name] = crit
    return overrides


@app.route("/scan", methods=["GET"])   # 3B-4: the old /scan page (LAB) — "/" is now the unified UI (unified_web.py)
def index():
    return render_template("index.html")


@app.route("/scan", methods=["POST"])
def scan():
    if "file" not in request.files:
        flash("Please choose a file to upload.")
        return redirect(url_for("index"))

    file = request.files["file"]
    if file.filename == "" or not allowed_file(file.filename):
        flash("Only .pdf or .txt files are supported.")
        return redirect(url_for("index"))

    _start_time = time.perf_counter()
    stage_times = {}
    ext = file.filename.rsplit(".", 1)[1].lower()
    saved_name = f"{uuid.uuid4().hex}.{ext}"
    saved_path = os.path.join(app.config["UPLOAD_FOLDER"], saved_name)
    file.save(saved_path)

    # Logs the whole output of this scan -- 1 file per run, the same convention
    # as report_scan() (AES) -- records EXACTLY WHAT IS SHOWN in the UI (result.html),
    # not just aggregate figures, so it can be reviewed after the web page is closed.
    _now = datetime.datetime.now()
    scan_id = uuid.uuid4().hex
    log_path = os.path.join(LOG_FOLDER, f"{_now.strftime('%Y-%m-%d_%H%M%S')}_{scan_id}_scan.log")
    _append_log(log_path, [
        "=== Citation verification scan log ===",
        f"Created: {_now.isoformat(timespec='seconds')}",
        f"Uploaded file: {file.filename}",
    ])

    _t = time.perf_counter()
    archived_md_path = None
    sections = None
    link_text = None
    try:
        if ext == "pdf":
            # 3B-7 task 4: only SAVES the Markdown version + split sections into output/ when explicitly enabled (SCAN_ARCHIVE_ENV=1,
            # only effective under CITATION_LAB — /scan is a LAB page). By default PDF -> Markdown goes to a temp file, deleted right away.
            archive = scan_archive_enabled()
            if archive:
                stem = _dated_stem(file.filename)
                archived_md_path = os.path.join(OUTPUT_FOLDER, f"{stem}.md")
            else:
                fd, archived_md_path = tempfile.mkstemp(suffix=".md", prefix="scan_")
                os.close(fd)
            try:
                pdf_to_markdown(saved_path, archived_md_path)
                with open(archived_md_path, encoding="utf-8") as f:
                    full_text = f.read()
            finally:
                if not archive and os.path.exists(archived_md_path):
                    os.remove(archived_md_path)

            sections = parse_sections(full_text)
            attach_full_text(sections)
            # 3A-1b task 2: the fitz text layer (keeps the line-end "-") to restore DOIs/URLs whose "-" pdf_to_markdown dropped
            link_text = RunContext(saved_path).pdf_text()
            if archive:
                sections_json_path = os.path.join(OUTPUT_FOLDER, f"{stem}_sections.json")
                with open(sections_json_path, "w", encoding="utf-8") as f:
                    f.write(sections_to_json(sections))
        else:
            with open(saved_path, "r", encoding="utf-8", errors="ignore") as f:
                full_text = f.read()
    finally:
        os.remove(saved_path)
    stage_times["pdf_conversion_and_parsing"] = round(time.perf_counter() - _t, 2)

    # PDF uploads already get parsed into `sections` above (to archive
    # them) -- reuse that instead of re-scanning the raw markdown a second
    # time for the References header. .txt uploads have no parsed sections,
    # so fall back to scanning the raw text directly.
    _t = time.perf_counter()
    # 3A-1b: the citation branch's repair mode (joining page-broken entries, n.d. years, titles); /compliance unchanged
    citations = (parse_references_from_sections(sections, repair=True) if sections is not None
                 else parse_references(full_text, repair=True))
    repair_link_hyphens(citations, link_text)
    stage_times["citation_extraction"] = round(time.perf_counter() - _t, 2)
    if not citations:
        _append_log(log_path, ["", "=== ERROR ===", "No 'References' section found / no citations parsed."])
        flash("No 'References' section was found, or no citations could be parsed out of it. Try one of the sample files.")
        return redirect(url_for("index"))

    # FIX bug P: previously NOTHING set "context_sentence" ->
    # verify_citation() always fell back to using the title as a fake
    # "citing sentence" (see verifier.py). Traces the REAL sentence in the ESSAY BODY (using
    # full_text -- the full text BEFORE the References cut, always available here whether
    # PDF or .txt) containing each citation's marker, set before
    # calling verify_all(). None if not found -- the title is NOT used as an implicit
    # substitute (verifier.py was fixed to handle this case correctly).
    # 3F round 1: the citing sentence and the cited flag come from ONE in-text analysis (checker/in_text_citations)
    in_text = analyze_in_text(full_text, citations)
    for c, sentence in zip(citations, in_text["sentence_of"]):
        c["context_sentence"] = sentence

    # verify_all() -> search_crossref()/search_arxiv()/search_google_scholar()
    # already cache every API lookup into citation_search_cache.json (see
    # verifier.py) and reuse a hit instead of re-querying, for every scan
    # (PDF or .txt) -- no separate per-scan cache file needed.
    # Task 7 (round "2A-2b"): the "disable_crossref" checkbox on the upload form -- absent (unticked) = use CrossRef
    # as before (the default, old behavior unchanged); ticked = turn off all CrossRef/arXiv/Google Scholar lookups,
    # the "existence" component becomes "not checkable" (see verifier.py:verify_citation).
    use_crossref = request.form.get("disable_crossref") is None
    _t = time.perf_counter()
    results = verify_all(citations, use_crossref=use_crossref)
    stage_times["api_verification"] = round(time.perf_counter() - _t, 2)

    # The AGGREGATE citation quality score -- ADDED next to the existing VERIFIED/... labels,
    # NOT replacing them, NOT used to re-sort `results` below
    # (the order stays exactly the essay's original citation order). Reads
    # the weight/on-off overrides from the upload form itself (Option 1 as decided
    # -- no separate settings page in v1).
    qs_overrides = _read_quality_score_overrides(request.form)
    for citation, result in zip(citations, results):
        qs = compute_quality_score(citation, result, overrides=qs_overrides)
        result["quality_score"] = qs["score"]
        result["quality_breakdown"] = qs["breakdown"]

    # Task 6 (round "2A-2b"): keeps "presentation quality" (quality_score, existing) SEPARATE from "is it cited in the
    # body" (using EXACTLY CITE-DUTY-01's recognizer, checker/compliance_checks_v1.py) -- NOT merged into 1
    # formula, only a display field added side by side (see citation_inbody_check.py).
    annotate_in_body(citations, results, full_text, analysis=in_text)
    reflist_summary = reference_list_summary(results)

    summary = {
        "total": len(results),
        "verified": sum(1 for r in results if r["status"] == "VERIFIED"),
        "suspicious": sum(1 for r in results if r["status"] == "SUSPICIOUS"),
        "needs_verification": sum(1 for r in results if r["status"] == "NEEDS_VERIFICATION"),
        "hallucinated": sum(1 for r in results if r["status"] == "HALLUCINATED"),
        "not_found": sum(1 for r in results if r["status"] == "NOT_FOUND"),          # 3A-2
        "unverifiable": sum(1 for r in results if r["status"] == "UNVERIFIABLE"),    # 3A-2 task 1
    }

    stage_labels = [
        ("pdf_conversion_and_parsing", "PDF -> Markdown conversion & parsing"),
        ("citation_extraction", "Citation Extraction (regex)"),
        ("api_verification", "API Verification (CrossRef/arXiv/Google Scholar)"),
    ]
    stage_breakdown = [{"label": label, "seconds": stage_times[key]} for key, label in stage_labels if key in stage_times]
    elapsed_seconds = round(time.perf_counter() - _start_time, 2)

    # Logs EACH citation EXACTLY AS in the UI (result.html) -- not just aggregate
    # figures -- so the whole output of this scan can be reviewed after
    # the page is closed (the same spirit as the AES log in report_scan()/below).
    log_lines = ["", "=== Summary ===",
                 f"Total: {summary['total']}  verified: {summary['verified']}  "
                 f"suspicious: {summary['suspicious']}  needs_verification: {summary['needs_verification']}  "
                 f"hallucinated: {summary['hallucinated']}  not_found: {summary['not_found']}  "
                 f"unverifiable: {summary['unverifiable']}",
                 "", "=== Citations ==="]
    for r in results:
        log_lines.append(f"\n--- {r.get('id')} · Year: {r.get('year') or '-'} · "
                          f"Similarity: {round((r.get('similarity') or 0) * 100, 1)}% · Status: {r.get('status')} ---")
        log_lines.append(f"Raw: {r.get('raw')}")
        log_lines.append(f"Explanation: {r.get('explanation')}")
        best_match = r.get("best_match")
        if best_match:
            log_lines.append(f"Closest candidate ({best_match.get('source')}): \"{best_match.get('title')}\""
                              + (f" - {best_match.get('url')}" if best_match.get("url") else ""))
        if r.get("checked_url"):
            log_lines.append(f"Link check {r['checked_url']}: {'reachable' if r.get('link_ok') else 'unreachable'}")
        qs = r.get("quality_score")
        if qs is not None:
            breakdown = r.get("quality_breakdown") or {}
            crit_str = ", ".join(
                f"{name}={'off' if not c.get('enabled') else (round(c['value'] * 100) if c.get('value') is not None else 'n/a')}"
                for name, c in breakdown.items()
            )
            log_lines.append(f"Quality score: {qs}/100 ({crit_str})"
                             + ("" if r.get("in_body_cited") else f" -- {r.get('in_body_label')}"))
    log_lines += ["", "=== Stage timings ===", *[f"  {s['label']}: {s['seconds']}s" for s in stage_breakdown],
                  f"  Total: {elapsed_seconds}s"]
    _append_log(log_path, log_lines)

    return render_template(
        "result.html",
        filename=file.filename,
        results=results,
        summary=summary,
        reflist_summary=reflist_summary,
        elapsed_seconds=elapsed_seconds,
        stage_breakdown=stage_breakdown,
    )


# ---------------------------------------------------------------------------
# AES report grading pipeline (run_pipeline_3.py) with Turnitin-style
# highlighting of the essay chunks that back each flagged/unsupported claim,
# plus a PDF export of the same highlighted report.
# ---------------------------------------------------------------------------

def _chunk_key(chunk: dict) -> tuple:
    return (chunk.get("section_title"), chunk.get("text"))


STATUS_RANK = {"ok": 0, "unsupported": 1, "intrinsic": 2}


def _claim_status(mc: dict | None) -> str:
    """Maps a claim's MiniCheck result to a UI status tier. "intrinsic"
    (MiniCheck found on-topic essay content that the claim contradicts --
    see classify_hallucination_type() in run_pipeline_3.py) ranks above the
    generic "unsupported" (extrinsic: no matching content at all to check
    the claim against), since a direct contradiction is a stronger, more
    actionable signal than "essay simply doesn't say".

    [NEW ARCHITECTURE -- Phase 1] There used to be a 3rd "flagged" tier
    (claims with a low BM25 score/negation but NOT YET assessed by MiniCheck,
    since flagged_claims was only a subset) -- removed, because MiniCheck now runs
    on ALL valid_claims (see _run_stage4_to_6() in run_pipeline_3.py),
    so mc is only None for claims excluded as subjective (never
    assessed by design, not "not assessed yet")."""
    if mc is not None and not mc["supported"]:
        return "intrinsic" if mc.get("hallucination_type") == "intrinsic" else "unsupported"
    return "ok"


_MD_HEADING_RE = re.compile(r"^#{1,6}\s*", re.MULTILINE)
_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)|(?<!_)_([^_\n]+)_(?!_)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_HTML_COMMENT_RE = re.compile(r"<!--.*?-->")
_MD_HTML_TAG_RE = re.compile(r"</?(?:mark|b|i|em|strong)>")
_MD_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", re.MULTILINE)


def _clean_markdown_for_display(text: str) -> str:
    """Removes leftover Markdown/HTML syntax characters from the PDF->Markdown step
    (**, _, #, |, <mark>, the <!-- Trang N --> comment...) before showing it in the
    UI -- ONLY used for display, not in the extraction/matching steps
    (citation_extractor.py, BM25 retrieval...) since those steps need the raw
    markdown to match the right position/section."""
    text = _MD_HTML_COMMENT_RE.sub("", text)
    text = _MD_BR_RE.sub(" ", text)
    text = _MD_HTML_TAG_RE.sub("", text)
    text = _MD_TABLE_SEP_RE.sub("", text)
    text = _MD_HEADING_RE.sub("", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _MD_BOLD_RE.sub(lambda m: m.group(1) or m.group(2), text)
    text = _MD_ITALIC_RE.sub(lambda m: m.group(1) or m.group(2), text)
    text = text.replace("|", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _build_highlighted_chunks(chunks: list[dict], retrieval: list[dict], minicheck: list[dict] | None) -> list[dict]:
    """Match each retrieval result's top chunk back to its position in the
    same chunk list used for evidence retrieval (load_chunks() is
    deterministic, so text+section_title is a reliable join key), and mark
    that chunk as flagged/unsupported/intrinsic so the essay can be
    rendered with highlighted spans -- the same idea as Turnitin's
    similarity highlighting, but here the "suspicious" spans are ones the
    evidence-retrieval / hallucination-check stages could not confidently
    ground in the essay (or that directly contradict it)."""
    minicheck_by_claim = {m["claim"]: m for m in (minicheck or [])}

    highlighted = [
        {
            "index": i,
            "text": _clean_markdown_for_display(c["text"]),
            "section_title": _clean_markdown_for_display(c["section_title"]),
            "status": "ok",
            "claims": [],
        }
        for i, c in enumerate(chunks)
    ]
    key_to_index = {_chunk_key(c): i for i, c in enumerate(chunks)}

    for r in retrieval:
        top = r["top_chunk"]
        idx = key_to_index.get(_chunk_key(top))
        if idx is None:
            continue
        entry = highlighted[idx]
        mc = minicheck_by_claim.get(r["claim"])
        status = _claim_status(mc)
        # Escalate only -- never downgrade an existing mark on the same chunk.
        if STATUS_RANK[status] > STATUS_RANK[entry["status"]]:
            entry["status"] = status
        default_reason = {
            "intrinsic": "contradicts essay content",
            "unsupported": "unverifiable -- no matching content in essay",
        }.get(status, "")
        entry["claims"].append({
            "claim": r["claim"],
            "reason": r["reason"] or default_reason,
            "score": top["score"],
            "minicheck": mc,  # None if MiniCheck hasn't been/isn't run for this claim
        })

    # Turnitin-style source numbering: each flagged chunk (status != "ok")
    # is numbered 1, 2, 3... in decreasing order of severity
    # (intrinsic > unsupported), like how Turnitin numbers its
    # "Primary Sources" by decreasing % contribution. This number syncs the
    # highlights in the essay (essay-pane / PDF overlay) with the claim list in
    # the sidebar -- see report_result.html.
    flagged_entries = [e for e in highlighted if e["status"] != "ok"]
    flagged_entries.sort(
        key=lambda e: (-STATUS_RANK[e["status"]], min((c["score"] for c in e["claims"]), default=0))
    )
    for number, entry in enumerate(flagged_entries, start=1):
        entry["number"] = number
    for entry in highlighted:
        entry.setdefault("number", None)

    return highlighted


@app.route("/report", methods=["GET"])
def report_index():
    return render_template("report_index.html", default_criterion=DEFAULT_CRITERION)


@app.route("/report/scan", methods=["POST"])
def report_scan():
    if "file" not in request.files:
        flash("Please choose a report file (.md or .txt) to upload.")
        return redirect(url_for("report_index"))

    file = request.files["file"]
    if file.filename == "" or "." not in file.filename or \
            file.filename.rsplit(".", 1)[1].lower() not in REPORT_EXTENSIONS:
        flash("Only .pdf, .md, or .txt files are supported by the grading pipeline.")
        return redirect(url_for("report_index"))

    # NO LONGER falls back to DEFAULT_CRITERION here -- left truly empty when
    # the user enters nothing, so run_pipeline_collect() (run_pipeline_3.py)
    # triggers auto-inferring the criterion from the essay's own Abstract/Background
    # (criterion_inference.py), instead of always falling back to the generic default
    # "scalability" sentence unrelated to each specific topic.
    criterion = (request.form.get("criterion") or "").strip()
    section_keyword = (request.form.get("section") or "").strip()

    _start_time = time.perf_counter()
    web_stage_times = {}  # stages timed here in app.py, on top of pipeline's own result["stage_times"] -- merged for display in report_result.html / CLI-style breakdown
    report_id = uuid.uuid4().hex
    ext = file.filename.rsplit(".", 1)[1].lower()

    # --- Log file for this scan (1 file per run) ---
    _now = datetime.datetime.now()
    log_path = os.path.join(LOG_FOLDER, f"{_now.strftime('%Y-%m-%d_%H%M%S')}_{report_id}.log")
    raw_bytes = file.read()
    file.stream.seek(0)
    created_files = [log_path]
    _append_log(log_path, [
        "=== Report scan log ===",
        f"Created: {_now.isoformat(timespec='seconds')}",
        f"Report id: {report_id}",
        f"Uploaded file: {file.filename}  (size: {len(raw_bytes)} bytes, ext: {ext})",
        f"Criterion (input): {criterion!r}" + ("  [empty -> se auto-infer]" if not criterion else ""),
        f"Section keyword (input): {section_keyword!r}",
    ])

    # HARD-BLOCK here if Ollama can't be reached -- do NOT carry on with the AES pipeline
    # using mock_generate_feedback/mock_llm_call (run_pipeline_3.py) and
    # show FAKE results as if real to the web user. Previously: use_ollama=False
    # still ran the whole pipeline, only noting "mock (Ollama unavailable)" in small print
    # in report_result.html's subheading -- easily mistaken for a real grading result.
    # Decision: hard-block (no report created at all), rather than just showing a warning
    # banner and still letting the fake report be viewed -- see the recorded trade-off discussion.
    ollama_reachable = ollama_is_reachable()
    if not ollama_reachable:
        _append_log(log_path, [
            "", "=== ERROR (pre-pipeline) ===",
            "Ollama LLM backend unreachable -- STOPPED before running the AES "
            "pipeline (no report created from mock data).",
        ])
        flash("LLM backend (Ollama) hiện không khả dụng nên không thể chấm điểm lúc "
              "này. Vui lòng khởi động Ollama (`ollama serve`) rồi thử tải file lên lại.")
        return redirect(url_for("report_index"))

    try:
        _t = time.perf_counter()
        has_source_pdf = False
        if ext == "pdf":
            # Keeps the original PDF file (not deleted as in /scan) to show it again
            # on the web via PDF.js -- see report_result.html. Converted to
            # Markdown to feed into the grading pipeline as usual.
            source_pdf_path = os.path.join(UPLOAD_FOLDER, f"{report_id}_source.pdf")
            file.save(source_pdf_path)
            created_files.append(source_pdf_path)
            has_source_pdf = True

            tmp_md_path = os.path.join(UPLOAD_FOLDER, f"{report_id}.md")
            pdf_to_markdown(source_pdf_path, tmp_md_path)
            with open(tmp_md_path, encoding="utf-8") as f:
                md_text = f.read()
            os.remove(tmp_md_path)
        else:
            md_text = file.stream.read().decode("utf-8", errors="ignore")
        web_stage_times["pdf_conversion"] = round(time.perf_counter() - _t, 2)

        _t = time.perf_counter()
        sections = parse_sections(md_text)
        attach_full_text(sections)
        json_path = os.path.join(UPLOAD_FOLDER, f"{report_id}_sections.json")
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(sections_to_json(sections))
        created_files.append(json_path)
    except Exception as e:
        import traceback
        _append_log(log_path, ["", "=== ERROR (pre-pipeline) ===", traceback.format_exc()])
        flash(f"Could not process the uploaded file: {e}")
        return redirect(url_for("report_index"))
    web_stage_times["section_parsing"] = round(time.perf_counter() - _t, 2)

    try:
        # Passes the ollama_reachable already known from the pre-flight check above
        # instead of letting run_pipeline_collect() check ollama_is_reachable()
        # a 2nd time independently -- removing the TOCTOU gap between the 2 checks (if
        # Ollama drops off the network at that moment, the function raises RuntimeError here instead
        # of silently falling into mock_generate_feedback/mock_llm_call).
        result = run_pipeline_collect(json_path, criterion, section_keyword,
                                       ollama_reachable=ollama_reachable)
    except (ValueError, RuntimeError) as e:
        _append_log(log_path, ["", "=== ERROR (run_pipeline_collect) ===", str(e)])
        flash(str(e))
        return redirect(url_for("report_index"))

    _t = time.perf_counter()
    chunks = load_chunks(json_path)
    highlighted_chunks = _build_highlighted_chunks(chunks, result["retrieval"], result["minicheck"])
    web_stage_times["highlight_chunks"] = round(time.perf_counter() - _t, 2)

    # Highlight overlay at the exact position on the original PDF (not the reflowed text)
    # -- bboxes only computed for chunks REALLY flagged (status != "ok", the
    # minority), avoiding scanning the whole PDF for every chunk (needlessly
    # slow, see pdf_highlight.py).
    _t = time.perf_counter()
    pdf_highlight_boxes = []
    if has_source_pdf:
        try:
            pdf_pages = extract_words_per_page(source_pdf_path)
            # Excludes boilerplate pages (List of Tables/Figures, Table
            # of Contents...) from the fuzzy-match scope -- these pages often
            # repeat a real content section's title verbatim (e.g. "Table
            # 2.1. Why RAG was chosen for this project" repeating exactly the
            # title of section "2.5.2 Why RAG was chosen for this project"), easily catching
            # the wrong position even though BM25 chose the right content section from the start.
            excluded_pages = boilerplate_pages_from_sections(sections)
            search_pages = [p for p in pdf_pages if p["page"] not in excluded_pages]
            for chunk in highlighted_chunks:
                if chunk["status"] == "ok":
                    continue
                for box in locate_text_bboxes(search_pages, chunk["text"]):
                    pdf_highlight_boxes.append({**box, "status": chunk["status"], "number": chunk["number"]})
        except Exception as e:
            print(f"[warn] Could not compute PDF overlay highlight positions: {e}")
    web_stage_times["pdf_overlay_positions"] = round(time.perf_counter() - _t, 2)

    minicheck_by_claim = {m["claim"]: m for m in (result["minicheck"] or [])}
    for r in result["retrieval"]:
        r["status"] = _claim_status(minicheck_by_claim.get(r["claim"]))

    # Reassigns the source numbers (Turnitin-style) computed in
    # _build_highlighted_chunks(), then sorts the sidebar claims by
    # decreasing severity -- like Turnitin listing "Primary
    # Sources" by decreasing % contribution instead of order of appearance.
    claim_number_by_text = {
        c["claim"]: chunk["number"]
        for chunk in highlighted_chunks
        for c in chunk["claims"]
        if chunk["number"] is not None
    }
    for r in result["retrieval"]:
        r["number"] = claim_number_by_text.get(r["claim"])
    result["retrieval"].sort(key=lambda r: r["number"] if r["number"] is not None else 10**6)

    total_claims = len(result["claims"])
    flagged_n = sum(1 for c in highlighted_chunks if c["status"] == "flagged")
    unsupported_n = sum(1 for c in highlighted_chunks if c["status"] == "unsupported")
    intrinsic_n = sum(1 for c in highlighted_chunks if c["status"] == "intrinsic")
    summary = {
        "total_claims": total_claims,
        "flagged": flagged_n,
        "unsupported": unsupported_n,
        "intrinsic": intrinsic_n,
    }

    target_section_display = {
        **result["target_section"],
        "title": _clean_markdown_for_display(result["target_section"]["title"]),
    }

    # Merges the timings measured in app.py (upload/convert PDF, parse sections, highlight,
    # overlay bbox) with the timings measured in the pipeline (result["stage_times"], see
    # run_pipeline_3.py) -- 1 single breakdown table shown in the UI, in the real
    # execution order.
    stage_labels = [
        ("pdf_conversion", "PDF -> Markdown conversion"),
        ("section_parsing", "Essay Parsing"),
        ("ollama_check", "Ollama reachability check"),
        ("criterion_inference", "Criterion auto-inference (Abstract/Background)"),
        ("knowledge_base_grounding", "Knowledge Base grounding (MongoDB+FAISS)"),
        ("feedback_generation", "Feedback Generation (LLM)"),
        ("claim_extraction", "Claim Extraction (LLM)"),
        ("evidence_retrieval", "Evidence Retrieval (BM25)"),
        ("minicheck", "Hallucination Detection (MiniCheck)"),
        ("z3_logic_checker", "Logic Checker (Z3)"),
        ("highlight_chunks", "Build highlighted essay chunks"),
        ("pdf_overlay_positions", "PDF overlay highlight positions"),
    ]
    all_stage_times = {**web_stage_times, **result["stage_times"]}
    stage_breakdown = [
        {"label": label, "seconds": all_stage_times[key]}
        for key, label in stage_labels
        if key in all_stage_times
    ]

    elapsed_seconds = round(time.perf_counter() - _start_time, 2)
    context = {
        "report_id": report_id,
        "filename": file.filename,
        "has_source_pdf": has_source_pdf,
        "criterion": result["criterion"],  # the criterion ACTUALLY used (possibly auto-inferred, differing from the local `criterion` if the user left it empty)
        "criterion_auto_inferred": result.get("criterion_auto_inferred", False),
        "target_section": target_section_display,
        "use_ollama": result["use_ollama"],
        "feedback": result["feedback"],
        "claims": result["claims"],
        "retrieval": result["retrieval"],
        "minicheck": result["minicheck"],
        "minicheck_available": result["minicheck_available"],
        "minicheck_error": result["minicheck_error"],
        "facts": result["facts"],
        "z3_checks": result["z3_checks"],
        # (The 0-10 score and D1/D2/D3 were REMOVED from the UI and context on 2026-09-25 -- see eval/changes/2026-09-25_remove-score-from-ui.md;
        #  the pipeline still computes result["score"] but does NOT send it to the web.)
        "feedback_map": map_claims_to_feedback(result["feedback"], result["minicheck"]),  # feedback sentence -> claims + MiniCheck labels (feedback_claim_map.py)
        "highlighted_chunks": highlighted_chunks,
        "summary": summary,
        "pdf_highlight_boxes": pdf_highlight_boxes,
        "elapsed_seconds": elapsed_seconds,
        "stage_breakdown": stage_breakdown,
    }

    report_json_path = os.path.join(UPLOAD_FOLDER, f"{report_id}_report.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(context, f, ensure_ascii=False)
    created_files.append(report_json_path)

    # --- Log the scan summary (synchronous AES) + start the background full-text audit ---
    with _AUDIT_LOCK:
        AUDIT_JOBS[report_id] = {"status": "running", "done": 0, "total": 0}
    threading.Thread(
        target=_run_background_audit, args=(report_id, json_path, log_path), daemon=True
    ).start()

    # Logs ALL the AI-generated content + how it was graded -- not just aggregate
    # figures -- so exactly what was shown in the UI (feedback,
    # claims with MiniCheck verdicts, the D1/D2/D3 score breakdown, Z3 facts) can be reviewed
    # after the page is closed. The same spirit as the citation-checker log in scan().
    minicheck_by_claim_log = {m["claim"]: m for m in (result["minicheck"] or [])}
    claim_log_lines = []
    for r in result["retrieval"]:
        mc = minicheck_by_claim_log.get(r["claim"])
        verdict = (
            "supported" if mc and mc["supported"]
            else ("intrinsic -- contradicts essay" if mc and mc.get("hallucination_type") == "intrinsic"
                  else ("extrinsic -- no matching content" if mc else "excluded (subjective/unformalizable)"))
        )
        claim_log_lines.append(f"  - [{verdict}] {r['claim']}"
                                + (f"  (evidence: {r['top_chunk']['section_title']!r}, score={r['top_chunk']['score']})"
                                   if r.get("top_chunk") else ""))

    _append_log(log_path, [
        "",
        "=== Files created this run ===",
        *[f"  {p}" for p in created_files],
        "",
        "=== AES pipeline output (synchronous) ===",
        f"Target section: {result['target_section']['title']!r} (page {result['target_section'].get('page_start')})",
        f"Criterion used: {result['criterion']!r}" + ("  [auto-inferred]" if result.get("criterion_auto_inferred") else ""),
        f"Ollama used: {result['use_ollama']}",
        "",
        "--- Feedback (LLM-generated) ---",
        result["feedback"],
        "",
        f"--- Claims extracted ({len(result['claims'])}) ---",
        *claim_log_lines,
        "",
        "",
        f"--- Z3 facts --- {result['facts']}",
        *[f"  [{c['verdict']}] {c['criterion']} (observed: {c['observed_value']})" for c in result["z3_checks"]],
        "",
        f"Claims extracted: {summary['total_claims']}  |  unsupported: {summary['unsupported']}  "
        f"intrinsic (contradicts essay): {summary['intrinsic']}",
        "Stage timings:",
        *[f"  {s['label']}: {s['seconds']}s" for s in stage_breakdown],
        f"Total (AES, synchronous): {elapsed_seconds}s",
        "",
        "Whole-document audit: started in background thread (poll /report/%s/audit)." % report_id,
    ])

    return render_template("report_result.html", **context)


@app.route("/report/<report_id>/audit", methods=["GET"])
def report_audit_status(report_id):
    """Returns the progress / result of the full-text audit (run_pipeline_5,
    --unsupported-only mode) running in the background -- report_result.html polls this endpoint
    every few seconds, showing progress and then rendering the result when status=done."""
    with _AUDIT_LOCK:
        job = AUDIT_JOBS.get(report_id)
        if job is None:
            return jsonify({"status": "unknown"}), 404
        return jsonify(dict(job))


@app.route("/report/<report_id>/source-pdf", methods=["GET"])
def report_source_pdf(report_id):
    """Returns exactly the uploaded original PDF file (if any) -- for PDF.js to render it again
    on the web, unlike /report/<id>/pdf (which creates 1 NEW PDF file from the
    highlighted HTML, see the report_pdf route below)."""
    source_pdf_path = os.path.join(UPLOAD_FOLDER, f"{report_id}_source.pdf")
    if not os.path.isfile(source_pdf_path):
        flash("Original PDF not found for this report (it may have been a .md/.txt upload, or the session expired).")
        return redirect(url_for("report_index"))
    with open(source_pdf_path, "rb") as f:
        pdf_bytes = f.read()
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": "inline"},
    )


@app.route("/report/<report_id>/pdf", methods=["GET"])
def report_pdf(report_id):
    context_path = os.path.join(UPLOAD_FOLDER, f"{report_id}_report.json")
    if not os.path.isfile(context_path):
        flash("This report could not be found (the session may have expired). Please scan again.")
        return redirect(url_for("report_index"))

    with open(context_path, encoding="utf-8") as f:
        context = json.load(f)

    from io import BytesIO
    from xhtml2pdf import pisa

    html_str = render_template("report_pdf.html", **context)
    buffer = BytesIO()
    pisa.CreatePDF(src=html_str, dest=buffer, encoding="utf-8")
    buffer.seek(0)

    safe_name = os.path.splitext(context.get("filename", "report"))[0]
    return Response(
        buffer.read(),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_scan_report.pdf"'},
    )


import compliance_web  # noqa: E402 -- the /compliance page (calls the eval/compliance_* modules, no copied logic)
compliance_web.register(app, UPLOAD_FOLDER)

import rubric_web  # noqa: E402 -- the /rubric page (round 33 "2A-2"): upload a rubric PDF, read it, detect the stream, LLM extracts criteria, a human reviews
rubric_web.register(app, UPLOAD_FOLDER)

import check_web  # noqa: E402 -- the /check page (2C-1): the one-step flow, the machine interprets the rubric + runs right away; /rubric is the advanced mode
check_web.register(app, UPLOAD_FOLDER)

import unified_web  # noqa: E402 -- 3B-4: the unified UI (/, /run, /r/<job>) — PDF required, rubric optional
unified_web.register(app, UPLOAD_FOLDER)

import review_web  # noqa: E402 -- the /review page: merges the compliance lane (eval/) + the content lane (the pipeline5 audit reusing _run_background_audit)


def _review_run_audit(report_id, json_path, log_path):
    with _AUDIT_LOCK:
        AUDIT_JOBS[report_id] = {"status": "running", "done": 0, "total": 0}
    _run_background_audit(report_id, json_path, log_path)


def _review_get_audit(report_id):
    with _AUDIT_LOCK:
        return dict(AUDIT_JOBS.get(report_id) or {})


review_web.register(app, UPLOAD_FOLDER, _review_run_audit, _review_get_audit)


if __name__ == "__main__":
    # 2F-1 task 2: debug is OFF by default, listening only on 127.0.0.1. Debug is only on when CITATION_LAB=1 AND FLASK_DEBUG=1;
    # change the listen address with APP_HOST (e.g. APP_HOST=0.0.0.0 so other machines on the network can connect — at your own risk).
    for _line in _config.summary():   # 1.0.0: config summary — secret keys only shown as có/không (yes/no)
        print(_line, flush=True)
    app.run(debug=lab_mode() and _config.get("app.flask_debug"), host=_config.get("app.host"), port=_config.get("app.port"))
