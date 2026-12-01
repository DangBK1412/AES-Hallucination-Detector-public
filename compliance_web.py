# -*- coding: utf-8 -*-
"""
The /compliance page: formatting compliance check (Faculty of IT). The web ONLY CALLS the eval/ modules
(checker.compliance_checks_v1.run_all, text_layer_status; checker.compliance_report.build_view/render_markdown) -- NO copied
check logic. test_compliance_web.py asserts the web path and the eval script give IDENTICAL results finding by finding.

Runs in the background following /report's audit pattern (thread + JOBS table + polling /compliance/<id>/status). One job at a
time (PyMuPDF isn't thread-safe); later jobs queue (status 'queued').

A PDF with no text layer / unreadable: a clear message, then STOP (status no_text_layer / error), ABSOLUTELY no findings returned
(no "violation" is ever reported when the essay can't be read).
"""
import datetime
import json
import os
import threading
import traceback
import uuid

from flask import Response, flash, jsonify, redirect, render_template, request, url_for

from checker import compliance_checks_v1 as cc
from checker import compliance_report as cr
from checker import doc_type as dt
from checker import doc_type_detect as ddt
from checker import feedback_store as fs
from checker import stream_profile_loader as spl

JOBS = {}
_LOCK = threading.Lock()       # bao ve JOBS
_RUN_LOCK = cc.PYMUPDF_LOCK   # one job at a time AND not concurrently with other PyMuPDF access (a shared lock, see cc.PYMUPDF_LOCK)


def _state_path(upload_folder, job_id):
    return os.path.join(upload_folder, f"{job_id}_compliance.json")


def _save(upload_folder, job_id):
    with _LOCK:
        data = dict(JOBS[job_id])
    with open(_state_path(upload_folder, job_id), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _load(upload_folder, job_id):
    with _LOCK:
        if job_id in JOBS:
            return dict(JOBS[job_id])
    p = _state_path(upload_folder, job_id)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return None


def _resolve_stream(pdf_path, chosen_stream):
    """Chooses the stream (round 33b, task 2): an essay in the dataset (matching corpus_doc_type.json by PDF hash) ALWAYS uses its
    eval_stream, whatever the user chose on the upload page. A new essay: uses the user's choice, defaulting to QĐ 2020 if
    nothing is chosen. The doc_type detector's result is ONLY a suggestion — it never switches the stream by itself.
    CALLED INSIDE _RUN_LOCK (uses fitz via ddt.detect()) -- not called on the request-handling thread (see cc.PYMUPDF_LOCK)."""
    h = fs.report_key(pdf_path)
    corpus_entry = dt.lookup(h)
    override = None
    if corpus_entry:
        stream_name = corpus_entry["eval_stream"]
        stream_source = f"eval_stream trong corpus_doc_type.json (bài trong bộ dữ liệu: {corpus_entry['name']})"
        # round 33 "2A-2", task 0: STATE CLEARLY when the dataset's eval_stream OVERRIDES the form choice -- no silent override.
        if chosen_stream and chosen_stream in spl.NAME_TO_FILE and chosen_stream != stream_name:
            override = (f"Bạn chọn luồng {chosen_stream!r}, nhưng bài này đã được xếp luồng {stream_name!r} "
                        f"trong bộ dữ liệu (nguồn: eval_stream trong corpus_doc_type.json, bài {corpus_entry['name']!r}).")
    elif chosen_stream and chosen_stream in spl.NAME_TO_FILE:
        stream_name = chosen_stream
        stream_source = "người dùng chọn trên trang tải lên"
    else:
        stream_name = dt.STREAM_THESIS
        stream_source = "mặc định (không chọn luồng trên trang tải lên)"
    rubric_path = spl.rubric_path_for_stream(stream_name)
    try:
        guess = ddt.detect(pdf_path)["doc_type_guess"]
    except Exception:
        guess = None
    return {"stream": stream_name, "stream_source": stream_source, "rubric_path": rubric_path, "doc_type_guess": guess,
            "stream_override_notice": override}


def _run_job(upload_folder, job_id, pdf_path, chosen_stream):
    def update(**kw):
        with _LOCK:
            JOBS[job_id].update(kw)

    with _RUN_LOCK:
        try:
            sel = _resolve_stream(pdf_path, chosen_stream)
            update(stream=sel["stream"], stream_source=sel["stream_source"], doc_type_guess=sel["doc_type_guess"],
                  stream_override_notice=sel["stream_override_notice"])
            update(status="running", step="Kiểm tra lớp chữ của PDF", done=0)
            st = cc.text_layer_status(pdf_path)
            if not st["ok"]:
                update(status="no_text_layer", message=st["message"], findings=None)
                return
            from checker import semantic_headings as sh
            from checker import rubric_loader as rl
            rubric, errs = rl.load_rubric(sel["rubric_path"])
            if errs:
                raise ValueError(f"rubric không hợp lệ ({sel['rubric_path']}): {errs}")
            findings, ex = cc.run_all_extras(pdf_path, progress=lambda i, n, name: update(done=i, total=n, step=name),
                                             extras={"semantic": sh.check_headings}, rubric_path=sel["rubric_path"])
            update(status="done", findings=findings, semantic=ex["semantic"], done=len(cc.ALL_CHECKS),
                  finished=datetime.datetime.now().isoformat(timespec="seconds"),
                  rubric_name=rubric["name"], rubric_hash=rubric["content_hash"])
        except Exception:
            update(status="error", findings=None,
                   message="Không đọc được tệp PDF này (tệp hỏng hoặc bị khóa). Đây KHÔNG phải kết luận rằng bài vi phạm quy định.",
                   detail=traceback.format_exc())
        finally:
            _save(upload_folder, job_id)


def start_job(upload_folder, job_id, pdf_path, filename, chosen_stream=None):
    """Creates a compliance job and runs it in the background (shared by /compliance and /review's compliance lane — the same run
    path, the same eval/). `chosen_stream` (round 33b, task 2): the stream name the user chose on the upload page (None = /review,
    which has no picker yet, uses the default/eval_stream for a dataset essay — see _resolve_stream). The stream choice (touching
    fitz via doc_type_detect) is deferred to _run_job (running inside PYMUPDF_LOCK), NOT done on the request-handling thread."""
    with _LOCK:
        JOBS[job_id] = {"status": "queued", "filename": filename, "done": 0, "total": len(cc.ALL_CHECKS), "step": "Đang xếp hàng",
                        "message": "", "findings": None, "stream": None, "stream_source": None, "doc_type_guess": None,
                        "stream_override_notice": None}
    threading.Thread(target=_run_job, args=(upload_folder, job_id, pdf_path, chosen_stream), daemon=True).start()


def load_state(upload_folder, job_id):
    return _load(upload_folder, job_id)


def _stream_info(s):
    """Builds the stream/rubric/source display dict for the result page (round 33b, task 2) -- DISPLAY ONLY, no change to grading."""
    guess = s.get("doc_type_guess")
    stream = s.get("stream")
    mismatch = None
    if guess and guess != ddt.UNCLEAR:
        if guess == ddt.THESIS and stream == dt.STREAM_COURSE:
            mismatch = "Bộ nhận dạng gợi ý đây là bài TỐT NGHIỆP, khác luồng đang chọn (báo cáo/đồ án môn học)."
        elif guess == ddt.COURSE_REPORT and stream == dt.STREAM_THESIS:
            mismatch = "Bộ nhận dạng gợi ý đây là BÁO CÁO MÔN HỌC, khác luồng đang chọn (khóa luận/đồ án tốt nghiệp)."
    return {"stream": stream, "stream_source": s.get("stream_source"), "rubric_name": s.get("rubric_name"),
            "rubric_hash": s.get("rubric_hash"), "doc_type_guess": guess, "doc_type_mismatch": mismatch,
            "stream_override_notice": s.get("stream_override_notice")}


def register(app, upload_folder):
    @app.route("/compliance", methods=["GET"])
    def compliance_index():
        return render_template("compliance_index.html")

    @app.route("/compliance/scan", methods=["POST"])
    def compliance_scan():
        f = request.files.get("file")
        if f is None or f.filename == "":
            flash("Hãy chọn một tệp PDF.")
            return redirect(url_for("compliance_index"))
        if not f.filename.lower().endswith(".pdf"):
            flash("Chỉ kiểm tra được tệp PDF (tệp .md/.txt không có bố cục nên không kiểm tra được).")
            return redirect(url_for("compliance_index"))
        job_id = uuid.uuid4().hex
        pdf_path = os.path.join(upload_folder, f"{job_id}_compliance.pdf")
        os.makedirs(upload_folder, exist_ok=True)
        f.save(pdf_path)
        chosen_stream = request.form.get("stream") or None
        start_job(upload_folder, job_id, pdf_path, f.filename, chosen_stream=chosen_stream)
        return redirect(url_for("compliance_view", job_id=job_id))

    @app.route("/compliance/<job_id>/status", methods=["GET"])
    def compliance_status(job_id):
        s = _load(upload_folder, job_id)
        if s is None:
            return jsonify({"status": "unknown"}), 404
        return jsonify({k: s.get(k) for k in ("status", "done", "total", "step", "message")})

    @app.route("/compliance/<job_id>/result.json", methods=["GET"])
    def compliance_result_json(job_id):
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "done":
            return jsonify({"status": (s or {}).get("status", "unknown")}), 404
        return jsonify({"filename": s["filename"], "findings": s["findings"]})

    @app.route("/compliance/<job_id>", methods=["GET"])
    def compliance_view(job_id):
        s = _load(upload_folder, job_id)
        if s is None:
            flash("Không tìm thấy kết quả này (phiên có thể đã hết hạn). Hãy kiểm tra lại.")
            return redirect(url_for("compliance_index"))
        if s["status"] in ("queued", "running"):
            return render_template("compliance_progress.html", job_id=job_id, filename=s["filename"], stopped=None)
        if s["status"] != "done":
            return render_template("compliance_progress.html", job_id=job_id, filename=s["filename"], stopped=s)
        view = cr.build_view(s["findings"], s["filename"], s.get("semantic"), stream_info=_stream_info(s))
        return render_template("compliance_result.html", view=view, filename=s["filename"], job_id=job_id, export=False)

    @app.route("/compliance/<job_id>/export.<fmt>", methods=["GET"])
    def compliance_export(job_id, fmt):
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "done" or fmt not in ("md", "html"):
            flash("Không có kết quả để xuất.")
            return redirect(url_for("compliance_index"))
        view = cr.build_view(s["findings"], s["filename"], stream_info=_stream_info(s))
        base = os.path.splitext(s["filename"])[0]
        if fmt == "md":
            return Response(cr.render_markdown(view), mimetype="text/markdown; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{base}_tuan_thu.md"'})
        html = render_template("compliance_result.html", view=view, filename=s["filename"], job_id=job_id, export=True)
        return Response(html, mimetype="text/html; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{base}_tuan_thu.html"'})
