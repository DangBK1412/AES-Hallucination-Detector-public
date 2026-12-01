# -*- coding: utf-8 -*-
"""
The /check page -- phase 2C-1, the ONE-STEP FLOW: upload a rubric (PDF/XLSX/DOCX) + a report (PDF), click "Kiểm tra" and get
results per rubric row. The machine interprets the rubric itself (checker/rubric_interpret.py), with NO mandatory prior review;
the user corrects the interpretation right on the result page if the machine got it wrong (each correction = 1 new
interpretation version, logged append-only, round-trip checked, only that row rerun). The /rubric screen stays as the
"advanced mode". The web ONLY calls the eval/ modules (rubric_interpret, one_step_check) -- no copied logic.
"""
import datetime
import json
import os
import re
import threading
import traceback
import uuid

from flask import flash, jsonify, redirect, render_template, request, send_from_directory, url_for

from checker import one_step_check as osc
from checker import rubric_criterion_rewrite as rcr
from checker import rubric_interpret as ri

RUBRIC_EXTENSIONS = (".pdf", ".xlsx", ".docx")
JOBS = {}
_LOCK = threading.Lock()
_RUN_LOCK = threading.Lock()   # 1 run at a time (LLM + PyMuPDF), later jobs queue


def _concepts_for_ui():
    """2C-5: the concept dictionary (id, name) for the search spec's concept picker."""
    from checker import content_evidence as ce
    return [{"id": c["id"], "name": c["name"]} for c in ce.load_concepts()["concepts"]]


def _state_path(upload_folder, job_id):
    return os.path.join(upload_folder, f"{job_id}_check.json")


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


def _update(upload_folder, job_id, **kw):
    with _LOCK:
        if job_id not in JOBS:
            p = _state_path(upload_folder, job_id)
            JOBS[job_id] = json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}
        JOBS[job_id].update(kw)
    _save(upload_folder, job_id)


def _run(upload_folder, job_id):
    s = _load(upload_folder, job_id)
    with _RUN_LOCK:
        try:
            _update(upload_folder, job_id, status="running", step="Bắt đầu")
            res = osc.run_check(s["rubric_path"], s["report_path"], job_id=job_id, reviewer=s.get("reviewer", ""),
                                use_crossref=s.get("use_crossref", True),
                                progress=lambda m: _update(upload_folder, job_id, step=m))
            _update(upload_folder, job_id, status=res["status"], result=res,
                    finished=datetime.datetime.now().isoformat(timespec="seconds"))
        except Exception:
            _update(upload_folder, job_id, status="error", message="Lỗi khi kiểm tra.", detail=traceback.format_exc())


def register(app, upload_folder):
    @app.route("/check", methods=["GET"])
    def check_index():
        return render_template("check_index.html")

    @app.route("/check/template", methods=["GET"])
    def check_template():
        """The table rubric template (2C-3 task 4) -- built with eval/build_rubric_template.py."""
        return send_from_directory(os.path.join(app.root_path, "static"), "rubric_template.xlsx", as_attachment=True,
                                   download_name="mau_rubric.xlsx")

    @app.route("/check/run", methods=["POST"])
    def check_run():
        fr, fp = request.files.get("rubric"), request.files.get("report")
        rext = os.path.splitext(fr.filename or "")[1].lower() if fr else ""
        pext = os.path.splitext(fp.filename or "")[1].lower() if fp else ""
        if not fr or rext not in RUBRIC_EXTENSIONS:
            flash("Hãy chọn tệp rubric PDF, XLSX hoặc DOCX.")
            return redirect(url_for("check_index"))
        if not fp or pext != ".pdf":
            flash("Hãy chọn tệp báo cáo PDF.")
            return redirect(url_for("check_index"))
        job_id = uuid.uuid4().hex
        os.makedirs(upload_folder, exist_ok=True)
        rubric_path = os.path.join(upload_folder, f"{job_id}_checkrubric{rext}")
        report_path = os.path.join(upload_folder, f"{job_id}_checkreport.pdf")
        fr.save(rubric_path)
        fp.save(report_path)
        with _LOCK:
            JOBS[job_id] = {"status": "queued", "step": "Đang xếp hàng", "rubric_name": fr.filename,
                            "report_name": fp.filename, "rubric_path": rubric_path, "report_path": report_path,
                            "reviewer": request.form.get("reviewer", "").strip(),
                            "use_crossref": request.form.get("disable_crossref") is None}
        _save(upload_folder, job_id)
        threading.Thread(target=_run, args=(upload_folder, job_id), daemon=True).start()
        return redirect(url_for("check_view", job_id=job_id))

    @app.route("/check/<job_id>/retry", methods=["POST"])
    def check_retry(job_id):
        """2C-4 task 2: reruns after an LLM/Ollama error (finished parts from the cache; errors aren't cached, so they're called again)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "llm_error":
            flash("Lần kiểm tra này không ở trạng thái lỗi LLM — không cần chạy lại.")
            return redirect(url_for("check_view", job_id=job_id))
        _update(upload_folder, job_id, status="queued", step="Chạy lại sau lỗi LLM/Ollama", result=None)
        threading.Thread(target=_run, args=(upload_folder, job_id), daemon=True).start()
        return redirect(url_for("check_view", job_id=job_id))

    @app.route("/check/<job_id>/status", methods=["GET"])
    def check_status(job_id):
        s = _load(upload_folder, job_id)
        if s is None:
            return jsonify({"status": "unknown"}), 404
        return jsonify({"status": s.get("status"), "step": s.get("step")})

    @app.route("/check/<job_id>", methods=["GET"])
    def check_view(job_id):
        s = _load(upload_folder, job_id)
        if s is None:
            flash("Không tìm thấy lần kiểm tra này.")
            return redirect(url_for("check_index"))
        cfg = ri.load_config()
        res = s.get("result")
        free_text = bool(res and res.get("interpretation")) and ri.rubric_format(res["interpretation"]) == ri.FORMAT_FREE
        return render_template("check_result.html", job_id=job_id, s=s, res=res,
                               free_text_label=ri.FREE_TEXT_LABEL if free_text else None,
                               group_names=cfg["group_names"], group_keys=cfg["group_keys"], kinds=ri.KINDS,
                               concepts=_concepts_for_ui(),
                               reasons=rcr.REASONS, KIND_GROUP=ri.KIND_GROUP, KIND_CONTENT=ri.KIND_CONTENT,
                               KIND_UNSUPPORTED=ri.KIND_UNSUPPORTED, UNSURE=ri.UNSURE)

    @app.route("/check/<job_id>/edit", methods=["POST"])
    def check_edit(job_id):
        """Corrects the interpretation of 1 row: change the type / group / reason / drop 1 question -> a NEW interpretation
        VERSION (append-only log + round-trip check) -> ONLY that row is rerun."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "done":
            flash("Lần kiểm tra này chưa xong — chưa sửa được.")
            return redirect(url_for("check_index"))
        row_id, op = request.form.get("row_id", ""), request.form.get("op", "")
        reviewer = request.form.get("reviewer", s.get("reviewer", "")).strip()
        try:
            if op == "groups":
                value, kw = request.form.getlist("groups"), {}
            elif op == "drop_question":
                value, kw = None, {"index": int(request.form.get("index", "-1"))}
            elif op == "reason":
                value, kw = request.form.get("reason"), {"detail": request.form.get("reason_detail", "")}
            elif op == "search":
                def _split(name):
                    return [x.strip() for x in re.split(r"[,\n;]", request.form.get(name, "")) if x.strip()]
                req = {k: request.form.get(f"require_{k}") is not None for k in ("table", "figure", "citation")}
                if request.form.get("concept_form"):   # 2C-5: chosen concepts + (optional) self-added keywords
                    value = {"concepts": request.form.getlist("concepts"), "extra_heading": _split("extra_heading"),
                             "extra_body": _split("extra_body"), "require": req}
                else:                                   # the old 2C-2 form: typed keywords -> a self-added concept
                    value = {"heading_keywords": _split("heading_keywords"), "body_keywords": _split("body_keywords"),
                             "require": req}
                kw = {"index": int(request.form.get("index", "-1"))}
            else:
                value, kw = request.form.get("value"), {}
            res = s["result"]
            new_interp = ri.apply_edit(res["interpretation"], row_id, op, value, **kw)
            new_interp = ri.save_new_version(new_interp, job_id, reviewer, action="interp_edit",
                                             detail={"row_id": row_id, "op": op, "value": value, **kw})
            with _RUN_LOCK:
                new_res = osc.rerun_row(res, new_interp, row_id, s["report_path"], use_crossref=s.get("use_crossref", True))
            _update(upload_folder, job_id, result=new_res)
            flash(f"Đã lưu cách hiểu phiên bản {new_interp['version']} và chạy lại hàng {row_id}.")
        except ri.RoundTripError as e:
            flash(f"⚠ KIỂM KHỨ HỒI THẤT BẠI — KHÔNG lưu sửa đổi: {e.args[0][:5]}")
        except (ValueError, KeyError, StopIteration) as e:
            flash(f"Sửa không hợp lệ, không lưu: {e}")
        idx = next((i for i, it in enumerate((s.get("result") or {}).get("rows", [])) if it["row"]["row_id"] == row_id), 0)
        return redirect(url_for("check_view", job_id=job_id) + f"#row-{idx}")
