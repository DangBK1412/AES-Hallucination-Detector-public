# -*- coding: utf-8 -*-
"""
The /review page: MERGES TWO SOURCES of issues — the COMPLIANCE lane (deterministic, a few seconds) and the CONTENT lane
(pipeline5, a long background run) — on one page, WITHOUT mixing confidence levels. The web ONLY calls the eval/ modules
(compliance_checks_v1, compliance_report, review_model, feedback_store); the compliance lane uses exactly
compliance_web.start_job (the same run path as /compliance), so it's locked by the web↔script equivalence test.

Operation (the project owner's requirements):
  - the page is usable RIGHT AWAY with the compliance lane while the content lane is still running (each lane loads separately,
    self-updating);
  - the content lane states "đang xử lý, còn khoảng N phút" (computed from real progress; with no progress yet, an initial
    estimate), no endless spinner;
  - results are saved to uploads/<id>_review.json and CAN BE REOPENED via the /review/<id> link (even after a restart);
  - a PDF with no text layer: both lanes stop with a clear message, ABSOLUTELY no "violation" returned;
  - a content-lane error (e.g. missing OPENAI_API_KEY): reported in that lane, the compliance lane stays usable.
The semantic layer (NLI/headings) is NOT present here.
"""
import json
import math
import os
import threading
import time
import traceback
import uuid

import fitz

from flask import Response, flash, jsonify, redirect, render_template, request, url_for

import compliance_web
from pymupdf_lock import pymupdf_session
from checker import compliance_checks_v1 as cc
from checker import compliance_report as cr
from checker import evidence as ev
from checker import feedback_store as fs
from checker import review_model as rm

REVIEWS = {}               # job_id -> content-lane state (in memory); the persistent copy is in uploads/<id>_review.json
_LOCK = threading.Lock()
INITIAL_ETA_MIN = 1        # the initial estimate; MEASURED FOR REAL (eval/review_real_run_P2P.json): a 44-page thesis, 27 chunks, cloud backend = 27 seconds. Local Ollama: 30-60 minutes
_HOOKS = {}                # run_audit(report_id, json_path, log_path), get_audit(report_id) provided by app.py (reusing _run_background_audit)


def _path(upload_folder, job_id):
    return os.path.join(upload_folder, f"{job_id}_review.json")


def _save(upload_folder, job_id):
    with _LOCK:
        data = json.loads(json.dumps(REVIEWS[job_id], ensure_ascii=False, default=str))
    with open(_path(upload_folder, job_id), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def content_state(upload_folder, job_id):
    with _LOCK:
        if job_id in REVIEWS:
            return json.loads(json.dumps(REVIEWS[job_id], ensure_ascii=False, default=str))
    p = _path(upload_folder, job_id)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return None


def eta_text(st, now=None):
    """'đang xử lý, còn khoảng N phút' — from real progress when available; otherwise the initial estimate (stated as an estimate)."""
    now = now or time.time()
    done, total, t0 = st.get("done") or 0, st.get("total") or 0, st.get("started")
    if done and total and t0:
        elapsed = max(0.0, now - t0)
        remain = elapsed * (total - done) / done
        n = max(1, math.ceil(remain / 60))
        return f"Đang xử lý ({done}/{total} đoạn). Còn khoảng {n} phút (ước tính từ tiến độ hiện tại)."
    return (f"Đang xử lý. Còn khoảng {INITIAL_ETA_MIN} phút (ước lượng ban đầu theo lần đo thật: khoảng 1 phút cho luận văn 40-90 trang với backend đám mây; nếu chạy bằng mô hình cục bộ có thể mất 30–60 phút). "
            f"Trang này dùng được ngay với làn tuân thủ trong lúc chờ.")


def _attach_evidence(pdf_path, audit):
    """Attaches the page + paragraph containing the sentence to each claim (pipeline5 doesn't return them). Can't be located -> no 'page' key (the UI says so)."""
    _sess = pymupdf_session(False)
    _sess.__enter__()
    doc = fitz.open(str(pdf_path))
    try:
        for lst in (audit.get("by_severity") or {}).values():
            for c in lst:
                r = ev.locate_claim(doc, c.get("claim", ""))
                if r:
                    c["page"], c["para"], c["locate_method"] = r["page"], [r["before"], r["match"], r["after"]], r["method"]
    finally:
        doc.close()
        _sess.__exit__(None, None, None)


def _run_content(upload_folder, job_id, pdf_path):
    def upd(**kw):
        with _LOCK:
            REVIEWS[job_id].update(kw)

    try:
        st = cc.text_layer_status(pdf_path)
        if not st["ok"]:
            upd(status="no_text_layer", message=st["message"])
            return
        from pdf_to_md import pdf_to_markdown
        from step01_parse_sections import parse_sections, attach_full_text, sections_to_json
        md = os.path.join(upload_folder, f"{job_id}_review.md")
        with cc.PYMUPDF_LOCK:
            pdf_to_markdown(pdf_path, md)
        with open(md, encoding="utf-8") as f:
            text = f.read()
        os.remove(md)
        sections = parse_sections(text)
        attach_full_text(sections)
        json_path = os.path.join(upload_folder, f"{job_id}_review_sections.json")
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(sections_to_json(sections))
        with open(json_path, encoding="utf-8") as f:
            secs = json.load(f)
        upd(sections=[{"title": s.get("title", ""), "page_start": s.get("page_start")} for s in secs], status="running", started=time.time())
        log_path = os.path.join(upload_folder, f"{job_id}_review.log")
        stop = threading.Event()

        def mirror():   # copies the audit's progress into the content-lane state
            while not stop.is_set():
                a = _HOOKS["get_audit"](job_id) or {}
                upd(done=a.get("done", 0), total=a.get("total", 0))
                stop.wait(2)

        threading.Thread(target=mirror, daemon=True).start()
        try:
            _HOOKS["run_audit"](job_id, json_path, log_path)
        finally:
            stop.set()
        a = _HOOKS["get_audit"](job_id) or {}
        if a.get("status") == "done":
            _attach_evidence(pdf_path, a)
            upd(status="done", audit={k: a.get(k) for k in ("by_severity", "excluded", "n_claims", "failed_chunks", "failed_chunk_sections", "elapsed_seconds")},
                done=a.get("total", 0), total=a.get("total", 0))
        else:
            upd(status="error", message=f"Làn nội dung không chạy được: {a.get('error') or 'lỗi không rõ'}. "
                                        f"Làn tuân thủ không bị ảnh hưởng.")
    except Exception:
        upd(status="error", message="Làn nội dung không chạy được (lỗi khi đọc/xử lý PDF). Làn tuân thủ không bị ảnh hưởng.", detail=traceback.format_exc())
    finally:
        _save(upload_folder, job_id)


def register(app, upload_folder, run_audit, get_audit):
    _HOOKS["run_audit"], _HOOKS["get_audit"] = run_audit, get_audit

    @app.route("/review", methods=["GET"])
    def review_index():
        return render_template("review_index.html")

    @app.route("/review/scan", methods=["POST"])
    def review_scan():
        f = request.files.get("file")
        if f is None or f.filename == "" or not f.filename.lower().endswith(".pdf"):
            flash("Hãy chọn một tệp PDF (tệp .md/.txt không có bố cục nên không kiểm tra được).")
            return redirect(url_for("review_index"))
        job_id = uuid.uuid4().hex
        os.makedirs(upload_folder, exist_ok=True)
        pdf_path = os.path.join(upload_folder, f"{job_id}_compliance.pdf")
        f.save(pdf_path)
        compliance_web.start_job(upload_folder, job_id, pdf_path, f.filename)
        with _LOCK:
            REVIEWS[job_id] = {"status": "queued", "filename": f.filename, "done": 0, "total": 0, "started": None, "message": "", "audit": None,
                               "sections": [], "report_key": fs.report_key(pdf_path)}
        threading.Thread(target=_run_content, args=(upload_folder, job_id, pdf_path), daemon=True).start()
        return redirect(url_for("review_view", job_id=job_id))

    def _lanes(job_id):
        comp = compliance_web.load_state(upload_folder, job_id)
        cont = content_state(upload_folder, job_id)
        return comp, cont

    @app.route("/review/<job_id>", methods=["GET"])
    def review_view(job_id):
        comp, cont = _lanes(job_id)
        if comp is None and cont is None:
            flash("Không tìm thấy kết quả này. Hãy kiểm tra lại.")
            return redirect(url_for("review_index"))
        return render_template("review_result.html", job_id=job_id, filename=(comp or cont)["filename"], view_mode=request.args.get("view", "source"),
                               **_lane_context(job_id, comp, cont, request.args.get("view", "source")))

    def _lane_context(job_id, comp, cont, view_mode):
        cview = cr.build_view(comp["findings"], comp["filename"], comp.get("semantic")) if comp and comp.get("status") == "done" else None
        content_v = None
        if cont and cont.get("status") == "done":
            content_v = rm.content_view(cont["audit"])
        loc = rm.location_view(cview, content_v, cont.get("sections", [])) if (view_mode == "location" and cview and content_v) else None
        return {"comp": comp, "cont": cont, "cview": cview, "content_v": content_v, "loc": loc, "badges": rm.BADGES, "mode": "thường",
                "eta": eta_text(cont) if cont and cont.get("status") in ("queued", "running") else None, "review_id": job_id}

    @app.route("/review/<job_id>/lane/<lane>", methods=["GET"])
    def review_lane(job_id, lane):
        comp, cont = _lanes(job_id)
        ctx = _lane_context(job_id, comp, cont, "source")
        tpl = {"compliance": "_review_lane_compliance.html", "content": "_review_lane_content.html"}.get(lane)
        if tpl is None:
            return jsonify({"error": "lane"}), 404
        return render_template(tpl, job_id=job_id, **ctx)

    @app.route("/review/<job_id>/status.json", methods=["GET"])
    def review_status(job_id):
        comp, cont = _lanes(job_id)
        if comp is None and cont is None:
            return jsonify({"status": "unknown"}), 404
        return jsonify({"compliance": (comp or {}).get("status"), "content": (cont or {}).get("status"),
                        "eta": eta_text(cont) if cont and cont.get("status") in ("queued", "running") else None})

    @app.route("/review/<job_id>/pdf", methods=["GET"])
    def review_pdf(job_id):
        p = os.path.join(upload_folder, f"{job_id}_compliance.pdf")
        if not os.path.isfile(p):
            return jsonify({"error": "pdf"}), 404
        with open(p, "rb") as f:
            return Response(f.read(), mimetype="application/pdf", headers={"Content-Disposition": "inline"})

    @app.route("/review/<job_id>/page/<int:n>.png", methods=["GET"])
    def review_page_png(job_id, n):
        p = os.path.join(upload_folder, f"{job_id}_compliance.pdf")
        png = ev.render_page_png(p, n) if os.path.isfile(p) else None
        if png is None:
            return jsonify({"error": "page"}), 404
        return Response(png, mimetype="image/png")
